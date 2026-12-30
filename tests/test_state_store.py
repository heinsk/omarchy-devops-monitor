"""state_store.py: the silence and card-order state is private, atomic, bounded, and never trusted on read."""
import json, os, shutil, stat, subprocess, sys, tempfile, time
from pathlib import Path
from support import *

tmp = Path(tempfile.mkdtemp(prefix="devops-monitor-state-"))
home = tmp / "home"; home.mkdir()
xdg = tmp / "xdg"
SD = xdg / "io.github.heinsk.devops-monitor"
ENV = {"HOME": str(home), "PATH": "/usr/bin:/bin", "XDG_STATE_HOME": str(xdg)}


def tool(*args, env=None):
    p = subprocess.run([sys.executable, str(SCRIPTS / "state_store.py"), *args], capture_output=True, text=True, env=env or ENV)
    return p.returncode, p.stdout, p.stderr


def mute():
    rc, out, err = tool("read")
    return json.loads(out)["mute"] if rc == 0 else None


def order():
    rc, out, err = tool("read")
    return json.loads(out)["order"] if rc == 0 else None


DEFAULT = ["azureDevOps", "kubernetes", "github"]


now = int(time.time())
check("read with no state folder: nothing silenced, exit 0", tool("read")[0] == 0 and mute() == {})
check("read does not create anything", not SD.exists())
rc, _, err = tool("mute", "kubernetes", str(now + 3600)); check("mute an hour", rc == 0 and mute() == {"kubernetes": now + 3600}, err)
check("mute forever", tool("mute", "github", "forever")[0] == 0 and mute() == {"kubernetes": now + 3600, "github": -1})
check("clear one", tool("mute", "kubernetes", "clear")[0] == 0 and mute() == {"github": -1})
check("folder is 0700, file is 0600", stat.S_IMODE(SD.stat().st_mode) == 0o700 and stat.S_IMODE((SD / "state.json").stat().st_mode) == 0o600)
check("no temporary file is left behind", sorted(p.name for p in SD.iterdir()) == ["state.json", "state.lock"], str(list(SD.iterdir())))
check("file holds only the allow-listed data", json.loads((SD / "state.json").read_text()) == {"version": 1, "mute": {"github": -1}, "order": DEFAULT})
SD.chmod(0o755); tool("mute", "azureDevOps", "forever")
check("a folder that was too open is tightened", stat.S_IMODE(SD.stat().st_mode) == 0o700)

for label, args in (("unknown provider", ("mute", "bogus", "forever")), ("not a number", ("mute", "github", "soon")), ("zero", ("mute", "github", "0")),
                    ("negative", ("mute", "github", "-5")), ("absurd", ("mute", "github", str(2 ** 50))), ("missing args", ("mute", "github")), ("unknown command", ("wipe",))):
    rc, out, err = tool(*args); check("rejects " + label, rc != 0, "%s %s" % (rc, err))
check("rejected input changed nothing", mute() == {"github": -1, "azureDevOps": -1})

# expired entries disappear on read
(SD / "state.json").write_text(json.dumps({"version": 1, "mute": {"github": now - 10, "kubernetes": now + 600, "azureDevOps": True, "bogus": -1}}))
check("read drops expired, boolean and unknown entries", mute() == {"kubernetes": now + 600}, str(mute()))
# corrupt / hostile files are treated as empty, and the next write repairs them
for label, content in (("not json", "{nope"), ("a list", "[1,2]"), ("huge", json.dumps({"mute": {}, "pad": "x" * 40000})), ("binary", "\x00\x01\x02")):
    (SD / "state.json").write_text(content); check("read of a %s file => nothing silenced" % label, mute() == {})
(SD / "state.json").write_text("{nope"); tool("mute", "github", "forever")
check("a write repairs a corrupt file", mute() == {"github": -1})

# symlinks are never followed
real = tmp / "real.json"; real.write_text(json.dumps({"mute": {"github": -1}}))
(SD / "state.json").unlink(); (SD / "state.json").symlink_to(real)
check("a symlinked state file is ignored on read", mute() == {})
before = real.read_text(); rc, _, err = tool("mute", "kubernetes", "forever")
check("a symlinked state file is never written through", real.read_text() == before, err)
(SD / "state.json").unlink()
shutil.move(str(SD), str(tmp / "elsewhere")); SD.symlink_to(tmp / "elsewhere")
check("a symlinked state folder is ignored on read", mute() == {})
rc, _, err = tool("mute", "github", "forever")
check("a symlinked state folder is refused on write", rc != 0 and not (tmp / "elsewhere" / "state.json").exists(), err)
SD.unlink()

# XDG_STATE_HOME rules
env2 = dict(ENV, XDG_STATE_HOME="relative/path")
rc, _, err = tool("mute", "github", "forever", env=env2)
check("a relative XDG_STATE_HOME is ignored (falls back to ~/.local/state)", rc == 0 and (home / ".local/state/io.github.heinsk.devops-monitor/state.json").exists(), err)

# several writers at once never corrupt the file
shutil.rmtree(xdg, ignore_errors=True)
procs = [subprocess.Popen([sys.executable, str(SCRIPTS / "state_store.py"), "mute", p, "forever"], env=ENV) for p in ("azureDevOps", "kubernetes", "github") * 8]
check("24 concurrent writers all succeed", all(p.wait() == 0 for p in procs))
check("...and the result is complete and valid", mute() == {"azureDevOps": -1, "kubernetes": -1, "github": -1}, str(mute()))

# card order: only the three provider names, each once, and never at the cost of the silences
shutil.rmtree(xdg, ignore_errors=True)
check("default order when there is no state", order() == DEFAULT)
tool("mute", "github", "forever")
rc, _, err = tool("order", "github", "azureDevOps", "kubernetes")
check("order is saved", rc == 0 and order() == ["github", "azureDevOps", "kubernetes"], err)
check("saving the order keeps the silences", mute() == {"github": -1})
tool("mute", "kubernetes", "forever")
check("saving a silence keeps the order", order() == ["github", "azureDevOps", "kubernetes"] and mute() == {"github": -1, "kubernetes": -1})
check("file holds only names and times", json.loads((SD / "state.json").read_text()) == {"version": 1, "mute": {"github": -1, "kubernetes": -1}, "order": ["github", "azureDevOps", "kubernetes"]})
check("folder is 0700, file is 0600 after an order write", stat.S_IMODE(SD.stat().st_mode) == 0o700 and stat.S_IMODE((SD / "state.json").stat().st_mode) == 0o600)
for label, args in (("an unknown name", ("order", "github", "azureDevOps", "bogus")), ("a repeated name", ("order", "github", "github", "kubernetes")),
                    ("too few names", ("order", "github", "kubernetes")), ("too many names", ("order", "github", "kubernetes", "azureDevOps", "github")),
                    ("a path", ("order", "github", "kubernetes", "../x")), ("an empty name", ("order", "github", "kubernetes", ""))):
    rc, out, err = tool(*args); check("order rejects " + label, rc != 0, "%s %s" % (rc, err))
check("rejected orders changed nothing", order() == ["github", "azureDevOps", "kubernetes"])
for label, stored, expected in (
        ("unknown and repeated names are dropped, missing ones appended", ["github", "bogus", "github", "kubernetes"], ["github", "kubernetes", "azureDevOps"]),
        ("a list of wrong types falls back to the default", [1, None, {"a": 1}, ["github"]], DEFAULT),
        ("an empty list falls back to the default", [], DEFAULT),
        ("a string is not a list", "github", DEFAULT),
        ("a dict is not a list", {"github": 1}, DEFAULT),
        ("a list with a nested provider list is ignored", [["github"], "kubernetes"], ["kubernetes", "azureDevOps", "github"])):
    (SD / "state.json").write_text(json.dumps({"version": 1, "mute": {}, "order": stored}))
    check("read: " + label, order() == expected, str(order()))
for label, content in (("not json", "{nope"), ("a list", "[1,2]"), ("huge", json.dumps({"order": ["github"], "pad": "x" * 40000}))):
    (SD / "state.json").write_text(content); check("read of a %s file => default order" % label, order() == DEFAULT)
(SD / "state.json").write_text("{nope"); tool("order", "kubernetes", "github", "azureDevOps")
check("an order write repairs a corrupt file", order() == ["kubernetes", "github", "azureDevOps"] and mute() == {})
real = tmp / "real-order.json"; real.write_text(json.dumps({"order": ["github", "kubernetes", "azureDevOps"]}))
(SD / "state.json").unlink(); (SD / "state.json").symlink_to(real)
check("a symlinked state file gives the default order", order() == DEFAULT)
before = real.read_text(); tool("order", "github", "kubernetes", "azureDevOps")
check("a symlinked state file is never written through for the order", real.read_text() == before)
(SD / "state.json").unlink()
shutil.rmtree(xdg, ignore_errors=True)
procs = [subprocess.Popen([sys.executable, str(SCRIPTS / "state_store.py"), *a], env=ENV) for a in
         (("order", "github", "kubernetes", "azureDevOps"), ("mute", "github", "forever"), ("order", "kubernetes", "github", "azureDevOps"), ("mute", "kubernetes", "forever")) * 6]
check("concurrent order and silence writers all succeed", all(p.wait() == 0 for p in procs))
check("...and neither part is lost", mute() == {"github": -1, "kubernetes": -1} and order() in (["github", "kubernetes", "azureDevOps"], ["kubernetes", "github", "azureDevOps"]), "%s %s" % (mute(), order()))
shutil.rmtree(tmp, ignore_errors=True)
finish()
