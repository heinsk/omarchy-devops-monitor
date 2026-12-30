"""history_store.py: the Kubernetes history is bounded, private, atomic and never trusted on read."""
import json, os, shutil, stat, subprocess, sys, tempfile
from pathlib import Path
from support import *

tmp = Path(tempfile.mkdtemp(prefix="devops-monitor-history-"))
home = tmp / "home"; home.mkdir()
xdg = tmp / "xdg"
SD = xdg / "io.github.heinsk.devops-monitor"
HF = SD / "history.json"
os.environ["HOME"] = str(home)
os.environ["XDG_STATE_HOME"] = str(xdg)
import history_store as H

SLOT = H.SLOT_SECONDS
T0 = 1_800_000_000 // SLOT * SLOT          # start of a slot, so slot arithmetic is exact


def cluster(name="prod", status="healthy", restarts=None, issues=(), namespaces=()):
    c = {"name": name, "status": status, "issues": list(issues),
         "namespaces": [{"name": n, "severity": s} for n, s in namespaces]}
    if restarts is not None:
        c["restarts"] = restarts
    return c


def rec(clusters, now):
    return H.record_and_view(clusters, now)


def fresh():
    shutil.rmtree(xdg, ignore_errors=True)


def disk():
    return json.loads(HF.read_text())


# ── First reading ────────────────────────────────────────────────────────────
fresh()
v = rec([cluster()], T0)["prod"]
check("first reading: 48 blocks, only the newest has data", v["strip"] == "N" * 47 + "H" and len(v["restarts"]) == 48, v["strip"])
check("first reading: one slot seen, not reset", v["seen"] == 1 and v["reset"] is False)
check("folder is 0700 and file is 0600", stat.S_IMODE(SD.stat().st_mode) == 0o700 and stat.S_IMODE(HF.stat().st_mode) == 0o600)
check("no temporary file is left behind", sorted(p.name for p in SD.iterdir()) == ["history.json", "history.lock"], str(list(SD.iterdir())))

# ── Severity of a block ──────────────────────────────────────────────────────
fresh()
for label, c, want in (("healthy", cluster(), "H"), ("warning", cluster(status="warning"), "W"),
                       ("offline is failed", cluster(status="offline"), "F"),
                       ("a failed issue makes it failed", cluster(status="warning", issues=[{"severity": "failed"}]), "F"),
                       ("a warning issue stays warning", cluster(status="warning", issues=[{"severity": "warning"}]), "W")):
    fresh(); check("severity: " + label, rec([c], T0)["prod"]["strip"][-1] == want)
fresh(); v = rec([cluster(status="unknown")], T0)["prod"]
check("a cluster with no usable state is not recorded", v["strip"] == "N" * 48 and v["seen"] == 0, v["strip"])

# the worst state seen inside one slot wins, and never improves within it
fresh()
rec([cluster()], T0); rec([cluster(status="warning")], T0 + 60); v = rec([cluster()], T0 + 120)["prod"]
check("worst state within a slot wins", v["strip"][-1] == "W")

# ── Time: gaps, order, retention ─────────────────────────────────────────────
fresh()
rec([cluster()], T0); rec([cluster(status="warning")], T0 + 3 * SLOT); v = rec([cluster(status="offline")], T0 + 4 * SLOT)["prod"]
check("blocks run oldest to newest, gaps are 'no data'", v["strip"] == "N" * 43 + "HNNWF", v["strip"])
v = rec([cluster()], T0 + 47 * SLOT)["prod"]
check("a reading 47 slots later still sees the first one", v["strip"][0] == "H" and v["strip"][-1] == "H", v["strip"])
v = rec([cluster()], T0 + 48 * SLOT)["prod"]
check("a reading 48 slots later has dropped it (24 h kept)", v["strip"] == "NNWF" + "N" * 42 + "HH", v["strip"])
check("old slots are gone from the file too", all(int(k) > T0 // SLOT for k in disk()["clusters"]["prod"]["b"]))
v = rec([cluster()], T0 + 200 * SLOT)["prod"]
check("a very old history leaves only the new reading", v["strip"] == "N" * 47 + "H" and v["seen"] == 1, v["strip"])

# ── Restarts ─────────────────────────────────────────────────────────────────
fresh()
v = rec([cluster(restarts=10)], T0)["prod"]
check("restarts: the first reading has no baseline (counts 0)", v["restartsMax"] == 0)
v = rec([cluster(restarts=14)], T0 + 60)["prod"]
check("restarts: growth since the last reading is counted", v["restarts"][-1] == 4, str(v["restarts"][-4:]))
v = rec([cluster(restarts=15)], T0 + 120)["prod"]
check("restarts: growth adds up inside a slot", v["restarts"][-1] == 5)
v = rec([cluster(restarts=3)], T0 + 180)["prod"]
check("restarts: a counter that went down (pods deleted) counts zero", v["restarts"][-1] == 5)
v = rec([cluster(restarts=9)], T0 + 240)["prod"]
check("restarts: ...and counting continues from the new value", v["restarts"][-1] == 11)
v = rec([cluster(restarts=500)], T0 + 240 + H.RESTART_GAP + 60)["prod"]
check("restarts: an old reading is no baseline (shell was closed)", v["restarts"][-1] == 11 or v["restartsMax"] == 11, str(v["restarts"][-3:]))
v = rec([cluster()], T0 + 5 * SLOT)["prod"]
check("restarts: a reading without a counter changes nothing", v["restarts"][-1] == 0 and v["strip"][-1] == "H")
for label, value in (("a string", "9"), ("a boolean", True), ("negative", -4), ("huge", 10 ** 15)):
    fresh(); rec([cluster(restarts=1)], T0); v = rec([cluster(restarts=value)], T0 + 60)["prod"]
    check("restarts: %s is ignored" % label, v["restartsMax"] == 0, str(v["restarts"][-2:]))

# ── Namespaces: one block per hour ───────────────────────────────────────────
fresh()
rec([cluster(namespaces=[("shop", "healthy"), ("pay", "healthy")])], T0)
rec([cluster(namespaces=[("shop", "warning"), ("pay", "healthy")])], T0 + SLOT)
v = rec([cluster(namespaces=[("shop", "healthy"), ("pay", "failed")])], T0 + 3 * SLOT)["prod"]
nsv = v["namespaces"]
check("namespace strips have 24 hourly blocks", all(len(x) == 24 for x in nsv.values()) and set(nsv) == {"shop", "pay"}, str(nsv))
# slots T0 and T0+1 are one hour, T0+2 and T0+3 the next one
check("an hour shows the worst of its two slots", nsv["shop"][-2:] == "WH" and nsv["pay"][-2:] == "HF", "%s %s" % (nsv["shop"][-3:], nsv["pay"][-3:]))
check("hours without data are 'no data'", nsv["shop"][:22] == "N" * 22, nsv["shop"])
nsv = rec([cluster(namespaces=[("newone", "healthy")])], T0 + 3 * SLOT)["prod"]["namespaces"]
check("a namespace first seen now is 'no data' before that", nsv["newone"] == "N" * 23 + "H", nsv["newone"])
# blocks follow the clock: half an hour later nothing is regrouped, a new hour only appends
a1 = rec([cluster(namespaces=[("shop", "healthy")])], T0 + 4 * SLOT)["prod"]["namespaces"]["shop"]
a2 = rec([cluster(namespaces=[("shop", "healthy")])], T0 + 5 * SLOT)["prod"]["namespaces"]["shop"]
a3 = rec([cluster(namespaces=[("shop", "healthy")])], T0 + 6 * SLOT)["prod"]["namespaces"]["shop"]
check("within one hour the strip does not change", a1 == a2, "%s %s" % (a1[-4:], a2[-4:]))
check("a new hour only shifts the strip by one block", a3[:-1] == a1[1:], "%s %s" % (a1[-4:], a3[-4:]))
check("invalid namespace names are not stored", "Bad Name" not in json.dumps(disk()) and
      "Bad Name" not in rec([cluster(namespaces=[("Bad Name", "failed"), ("../x", "failed")])], T0 + 4 * SLOT)["prod"]["namespaces"])

# ── Writes: only when something changed, or every 5 minutes ──────────────────
fresh()
rec([cluster()], T0)
m1 = HF.stat().st_mtime_ns; w1 = disk()["w"]
rec([cluster()], T0 + 60)
check("an unchanged reading does not rewrite the file", HF.stat().st_mtime_ns == m1 and disk()["w"] == w1)
rec([cluster(status="warning")], T0 + 120)
check("a change is written right away", disk()["w"] == T0 + 120)
rec([cluster(status="warning")], T0 + 150)
check("...and the next identical reading is not", disk()["w"] == T0 + 120)
rec([cluster(status="warning")], T0 + 120 + H.HEARTBEAT)
check("an unchanged file is refreshed every 5 minutes", disk()["w"] == T0 + 120 + H.HEARTBEAT)

# ── Nothing from the cluster is stored ───────────────────────────────────────
fresh()
rec([cluster(status="warning", restarts=5, namespaces=[("payments", "failed")],
             issues=[{"severity": "failed", "name": "payments-api-7d9f8b-x2k4q", "reason": "CrashLoopBackOff",
                      "annotation": "secret-token-123"}])], T0)
text = HF.read_text()
check("pod names, reasons and annotations are never written", not any(w in text for w in ("payments-api", "CrashLoop", "secret-token")), text)
check("only counts, severity and namespace names are kept", set(disk()) == {"v", "w", "resetAt", "clusters"} and set(disk()["clusters"]["prod"]) == {"last", "lastAt", "b"})

# ── Hostile files: never trusted, never fatal ────────────────────────────────
good = {"v": 1, "w": T0, "resetAt": None, "clusters": {"prod": {"last": 1, "lastAt": T0, "b": {str(T0 // SLOT): {"s": 2, "r": 3, "n": {"web": 2}}}}}}
for label, content in (("not json", "{nope"), ("a list", "[1,2]"), ("binary", "\x00\x01\x02"), ("huge", json.dumps({"pad": "x" * (H.MAX_BYTES + 10)})),
                       ("another version", json.dumps(dict(good, v=2))), ("no version", json.dumps({"clusters": {}}))):
    fresh(); SD.mkdir(parents=True, mode=0o700); HF.write_text(content)
    v = rec([cluster()], T0)["prod"]
    check("a %s file: the panel gets a view, flagged as reset" % label, v["strip"][-1] == "H" and v["reset"] is True and "error" not in v, str(v)[:120])
    check("a %s file is replaced by a valid one" % label, disk()["v"] == 1 and disk()["resetAt"] == T0)
fresh(); SD.mkdir(parents=True, mode=0o700); HF.write_text(json.dumps(good))
v = rec([cluster()], T0)["prod"]
check("a good file is kept (not reset)", v["strip"][-1] == "F" and v["reset"] is False and v["namespaces"] == {}, str(v))
v = rec([cluster(namespaces=[("web", "healthy")])], T0)["prod"]
check("...and its namespaces are read back", v["namespaces"]["web"][-1] == "F", str(v["namespaces"]))
v = rec([cluster()], T0 + H.RESET_NOTICE + 10)["prod"]
check("the 'history was reset' notice expires", v["reset"] is False)

# malformed content inside an otherwise valid file is dropped item by item
evil = {"v": 1, "w": T0, "resetAt": None, "clusters": {
    "prod": {"last": True, "lastAt": "x", "b": {
        str(T0 // SLOT): {"s": 1, "r": 2, "n": {"ok": 1, "Bad Name": 2, "x" * 80: 1, "web": 9, "db": True, "": 1}},
        str(T0 // SLOT - 1): {"s": 7, "r": 0, "n": {}},                  # severity out of range
        str(T0 // SLOT - 2): {"s": 0, "r": -5, "n": {}},                 # negative restarts
        str(T0 // SLOT - 3): {"s": True, "r": 0, "n": {}},               # boolean severity
        str(T0 // SLOT + 5): {"s": 2, "r": 0, "n": {}},                 # in the future
        str(T0 // SLOT - 500): {"s": 2, "r": 0, "n": {}},               # outside 24 h
        "abc": {"s": 2, "r": 0, "n": {}}, "1.5": {"s": 2, "r": 0, "n": {}}},
    },
    "bad\x00name": {"last": 1, "lastAt": T0, "b": {}}, 42: 1}}
fresh(); SD.mkdir(parents=True, mode=0o700); HF.write_text(json.dumps(evil))
v = rec([cluster(namespaces=[("ok", "healthy"), ("web", "healthy"), ("db", "healthy")])], T0)["prod"]
check("only the one well-formed slot survives", v["seen"] == 1 and v["strip"] == "N" * 47 + "W", v["strip"])
check("only valid namespace entries survive", v["namespaces"]["ok"][-1] == "W" and v["namespaces"]["web"][-1] == "H" and v["namespaces"]["db"][-1] == "H", str(v["namespaces"]))
check("a hostile cluster name is dropped", "bad" not in HF.read_text())
check("invalid namespace names from the file are not carried over", "Bad Name" not in HF.read_text() and "x" * 80 not in HF.read_text(), HF.read_text()[:200])

# ── Links and ownership ──────────────────────────────────────────────────────
fresh(); SD.mkdir(parents=True, mode=0o700)
real = tmp / "real.json"; real.write_text(json.dumps(good)); HF.symlink_to(real)
before = real.read_text(); v = rec([cluster()], T0)["prod"]
check("a symlinked history file is never written through", real.read_text() == before)
check("...nor read: what it points to is not used", v["strip"][-1] == "H" and v["reset"] is True, str(v)[:120])
HF.unlink()
shutil.rmtree(SD); (tmp / "elsewhere").mkdir(exist_ok=True); SD.symlink_to(tmp / "elsewhere")
v = rec([cluster()], T0)["prod"]
check("a symlinked state folder is refused with a short message", v == {"error": H.MSG_UNAVAILABLE}, str(v))
check("...and nothing is written through it", not list((tmp / "elsewhere").iterdir()))
SD.unlink()
fresh(); SD.mkdir(parents=True, mode=0o755); rec([cluster()], T0)
check("a folder that was too open is tightened", stat.S_IMODE(SD.stat().st_mode) == 0o700)
fresh(); SD.mkdir(parents=True, mode=0o700); SD.chmod(0o500)
v = rec([cluster()], T0)["prod"]
check("an unwritable folder gives a message, not a crash", (os.geteuid() == 0) or v.get("error") in (H.MSG_NOT_SAVED, H.MSG_UNAVAILABLE), str(v))
SD.chmod(0o700)

# ── Size cap ─────────────────────────────────────────────────────────────────
fresh()
big = [cluster("ctx-%02d" % i, "warning", restarts=0, namespaces=[("namespace-number-%03d" % n, "warning") for n in range(60)]) for i in range(25)]
for step in range(60):
    for c in big:
        c["restarts"] = step
    views = rec(big, T0 + step * SLOT)
check("the file never passes its cap", HF.stat().st_size <= H.MAX_BYTES, str(HF.stat().st_size))
check("at most 20 clusters are remembered", len(disk()["clusters"]) <= H.MAX_CLUSTERS, str(len(disk()["clusters"])))
check("at most 30 namespaces per slot", all(len(b["n"]) <= H.MAX_NAMESPACES for e in disk()["clusters"].values() for b in e["b"].values()))
check("every cluster still gets a view", len(views) == 25)

# ── Clear ────────────────────────────────────────────────────────────────────
fresh(); rec([cluster()], T0)
check("clear removes the history", subprocess.run([sys.executable, str(SCRIPTS / "history_store.py"), "clear"], env=dict(os.environ)).returncode == 0 and not HF.exists())
check("clear with nothing recorded is not an error", subprocess.run([sys.executable, str(SCRIPTS / "history_store.py"), "clear"], env=dict(os.environ)).returncode == 0)
fresh()
check("clear does not create the state folder", subprocess.run([sys.executable, str(SCRIPTS / "history_store.py"), "clear"], env=dict(os.environ)).returncode == 0 and not SD.exists())
check("a wrong command is a usage error", subprocess.run([sys.executable, str(SCRIPTS / "history_store.py"), "wipe"], env=dict(os.environ), capture_output=True).returncode == 2)
rec([cluster()], T0); v = rec([cluster()], T0 + 60)["prod"]
check("after clearing, recording starts again cleanly", v["seen"] == 1 and v["reset"] is False)

# ── Several writers at once ──────────────────────────────────────────────────
fresh()
code = ("import sys,json; sys.path.insert(0, %r); import history_store as H; "
        "H.record_and_view([{'name': 'c%%s' %% sys.argv[1], 'status': 'warning', 'issues': [], 'namespaces': []}], %d)") % (str(SCRIPTS), T0)
procs = [subprocess.Popen([sys.executable, "-c", code, str(i)], env=dict(os.environ)) for i in range(16)]
check("16 concurrent writers all succeed", all(p.wait() == 0 for p in procs))
check("...and the file is complete and valid", sorted(disk()["clusters"]) == sorted("c%d" % i for i in range(16)), str(sorted(disk()["clusters"])))

shutil.rmtree(tmp, ignore_errors=True)
finish()
