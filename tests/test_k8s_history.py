"""Kubernetes script with --history: what is recorded, what the panel gets, and that it never breaks the rest."""
import json, os, shutil, sys
from pathlib import Path
from support import *

fake = Fake(); D = fake.dir
STATE = Path(D) / "state"
HF = STATE / "io.github.heinsk.devops-monitor" / "history.json"


def run(*a, state=None):
    env = {"XDG_STATE_HOME": str(state if state is not None else STATE)}
    return run_script("kubernetes", a, fake=fake, tools=("kubectl",), env=env)


def fail(res, text):
    open(D + "/fail_" + res, "w").write(text)


def clear_failures():
    for r in ("nodes", "pods", "deployments"):
        fake.remove("fail_" + r)


# ── Off by default ───────────────────────────────────────────────────────────
rc, j, _, err = run()
c = j["clusters"][0]
check("without --history there is no history in the payload", "history" not in c, str(list(c)))
check("without --history nothing is written", not STATE.exists())

# ── On ───────────────────────────────────────────────────────────────────────
rc, j, _, err = run("--history")
c = j["clusters"][0]; h = c["history"]
check("with --history each cluster carries its history", rc == 0 and set(h) == {"strip", "restarts", "restartsMax", "namespaces", "seen", "reset"}, str(list(h)))
check("the newest block holds this reading (failed issues => failed)", h["strip"] == "N" * 47 + "F" and h["seen"] == 1, h["strip"])
check("the cluster reports its total restarts", c["restarts"] == 27, str(c.get("restarts")))
check("namespace strips are 24 blocks and match the namespaces listed", all(len(h["namespaces"][n["name"]]) == 24 for n in c["namespaces"]), str(h["namespaces"].keys()))
nsev = {n["name"]: n["severity"] for n in c["namespaces"]}
check("each namespace's newest block follows its severity", all(h["namespaces"][n][-1] == {"healthy": "H", "warning": "W", "failed": "F"}[sev] for n, sev in nsev.items()), str(nsev))
check("the history file was written", HF.exists())
text = HF.read_text()
check("no pod name, reason or error text reached the file", not any(w in text for w in ("crash-1", "CrashLoop", "oom-1", "ImagePull", "Evicted")), text[:300])
check("the rest of the payload is the same as without history", {k: v for k, v in c.items() if k != "history"} == run()[1]["clusters"][0])

# ── Offline cluster: recorded as failed, no restart total ────────────────────
shutil.rmtree(STATE)
for r in ("nodes", "pods", "deployments"):
    fail(r, 'E1010 16:15:46.704532  153689 memcache.go:265] "Unhandled Error" err="couldn\'t get current server API group list: Get \\"https://0.0.0.0:41131/api?timeout=32s\\": dial tcp 0.0.0.0:41131: connect: connection refused"\n')
rc, j, _, _ = run("--history")
c = j["clusters"][0]
check("an unreachable cluster is a failed block", c["status"] == "offline" and c["history"]["strip"][-1] == "F", str(c["history"]["strip"][-3:]))
check("an unreachable cluster reports no restart total", "restarts" not in c)
clear_failures()

# a pod list that failed must not poison the restart baseline
shutil.rmtree(STATE)
run("--history")                                  # baseline recorded
fail("pods", "error: the server is currently unable to handle the request\n")
rc, j, _, _ = run("--history"); c = j["clusters"][0]
check("a failed pod query leaves the total out", "restarts" not in c and c["status"] == "warning", str(c.get("restarts")))
check("...and records no fake restarts", c["history"]["restartsMax"] == 0)
clear_failures()

# ── Mock mode: demo history, nothing written ─────────────────────────────────
shutil.rmtree(STATE, ignore_errors=True)
rc, j, _, _ = run("--mock", "--history")
names = {c["name"]: c for c in j["clusters"]}
check("mock + --history shows the demo history", "history" in names["production"] and names["production"]["history"]["strip"][-1] == "W", str(names["production"].get("history", {}).get("strip")))
check("mock mode writes nothing", not STATE.exists())
rc, j, _, _ = run("--mock")
check("mock without --history has no history", all("history" not in c for c in j["clusters"]))

# ── A broken state folder never breaks the payload ───────────────────────────
blocked = Path(D) / "blocked"; blocked.write_text("a file, not a folder")
rc, j, _, err = run("--history", state=blocked)
c = j["clusters"][0]
check("an unusable state folder gives a short message", rc == 0 and c["history"].get("error"), str(c.get("history")))
check("...and the cluster data is intact", c["pods"]["total"] == 15 and len(c["issues"]) > 0)
rc, j, _, _ = run("--history", state="relative/path")
check("a relative XDG_STATE_HOME is not used for the history", rc == 0 and not Path("relative/path").exists() and "history" in j["clusters"][0])

# ── The history is the first thing dropped when the output is too big ────────
sys.path.insert(0, str(SCRIPTS))
import kubernetes as K
payload = {"provider": "kubernetes", "status": "healthy", "clusters": [
    {"name": "a", "namespaces": [], "issues": [], "history": {"strip": "H" * 48, "pad": "x" * (K.MAX_OUTPUT_BYTES)}}]}
out = K._fit(payload)
check("an oversized history is dropped, the cluster is kept", out is not None and "history" not in json.loads(out)["clusters"][0] and json.loads(out)["clusters"][0]["name"] == "a")

fake.cleanup()
finish()
