"""Mock mode of the three providers, and the hardened config.json reader / writer."""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
from support import *

UI = REPO / "ui"

# ── mock mode: valid JSON, expected shape ────────────────────────────────────
for script, key in (("azure_devops", "targets"), ("kubernetes", "clusters"), ("github_actions", "repos")):
    rc, j, out, err = run_script(script, ["--mock"])
    check(script + " --mock: exit 0, valid JSON with a status", rc == 0 and j and j.get("status") in ("healthy", "warning", "critical"), out[:120])
    check(script + " --mock: has '%s'" % key, j and isinstance(j.get(key), list) and len(j[key]) > 0)
    check(script + " --mock: output below 256 KB", len(out.encode()) <= 256 * 1024)

# ── config.json reader / writer, on a private copy of the scripts ────────────
tmp = Path(tempfile.mkdtemp(prefix="devops-monitor-config-"))
shutil.copytree(SCRIPTS, tmp / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
# The copy that ships inside the plugin folder, and the file the plugin
# actually reads and writes: the person's own, outside the folder Omarchy
# watches. config_path.py copies the first onto the second once.
bundled = tmp / "config.json"
cfg = tmp / ".config" / "io.github.heinsk.devops-monitor" / "config.json"
BASE = {"providers": {"azureDevOps": True, "kubernetes": False, "github": False}, "myOwnKey": {"keep": [1, 2, 3]}}


def put_text(text):
    """Set the state the plugin will read: the person's own file, in place."""
    cfg.parent.mkdir(parents=True, exist_ok=True)
    if cfg.is_symlink() or cfg.exists():
        cfg.unlink()
    cfg.write_text(text)


def put(obj=BASE):
    put_text(json.dumps(obj, indent=2))


def tool(name, *args):
    p = subprocess.run([sys.executable, str(tmp / "scripts" / name), *args], capture_output=True, text=True,
                       env={"HOME": str(tmp), "PATH": "/usr/bin:/bin"})
    return p.returncode, p.stdout, p.stderr


# ── the move out of the plugin folder, and the one-time copy across ──────────
# A plugin that was configured before this change has its settings in the
# bundled file; the first read must carry them over untouched.
bundled.write_text(json.dumps({**BASE, "github": {"repos": ["owner/name"]}}, indent=2) + "\n")
rc, out, err = tool("read_config.py")
check("the first read copies the settings out of the plugin folder",
      rc == 0 and json.loads(out)["github"] == {"repos": ["owner/name"]}, err)
check("...to the person's own config directory, byte for byte",
      cfg.read_text() == bundled.read_text(), str(cfg))
check("...private to them (folder 0700, file 0600)",
      oct(cfg.parent.stat().st_mode & 0o777) == "0o700"
      and oct(cfg.stat().st_mode & 0o777) == "0o600",
      oct(cfg.parent.stat().st_mode) + " " + oct(cfg.stat().st_mode))

# Writing must stay out of the watched folder: that is the whole point, since
# Omarchy reloads every plugin on any write inside it.
before_bundled = bundled.read_text()
rc, out, err = tool("write_config.py", "kubernetes", "true")
check("a toggle never writes inside the plugin folder",
      rc == 0 and bundled.read_text() == before_bundled, err)
check("...it writes the person's file instead",
      json.loads(cfg.read_text())["providers"]["kubernetes"] is True)

# A later plugin update ships its own config.json again; the person's settings
# must survive it, because the copy happens only when their file is absent.
bundled.write_text(json.dumps({"providers": {"azureDevOps": False, "kubernetes": False, "github": False}}, indent=2))
rc, out, err = tool("read_config.py")
check("a plugin update does not undo the person's settings",
      rc == 0 and json.loads(out)["providers"]["kubernetes"] is True, err)

# No config directory to be had: the reader still shows the shipped defaults,
# the writer refuses rather than falling back to the watched folder.
blocked = tmp / "blocked"
blocked.write_text("not a directory")
hard = dict(HOME=str(tmp), PATH="/usr/bin:/bin", XDG_CONFIG_HOME=str(blocked))
p = subprocess.run([sys.executable, str(tmp / "scripts" / "read_config.py")],
                   capture_output=True, text=True, env=hard)
check("with nowhere to write, the reader falls back to the shipped file",
      p.returncode == 0 and json.loads(p.stdout)["providers"]["kubernetes"] is False, p.stderr[:120])
before_bundled = bundled.read_text()
p = subprocess.run([sys.executable, str(tmp / "scripts" / "write_config.py"), "github", "true"],
                   capture_output=True, text=True, env=hard)
check("...and the writer refuses instead of writing into the plugin folder",
      p.returncode != 0 and bundled.read_text() == before_bundled, p.stderr[:120])

# config_path.py prints the path the panel shows, with XDG_CONFIG_HOME honoured
# only when it is absolute (same rule as the state file).
rc, out, err = tool("config_path.py")
check("config_path prints the path under the person's config directory",
      rc == 0 and out.strip() == str(cfg), out)
p = subprocess.run([sys.executable, str(tmp / "scripts" / "config_path.py")], capture_output=True, text=True,
                   env=dict(HOME=str(tmp), PATH="/usr/bin:/bin", XDG_CONFIG_HOME="relative/dir"))
check("a relative XDG_CONFIG_HOME is ignored", p.returncode == 0 and p.stdout.strip() == str(cfg), p.stdout)


# The exit code tells the panel whether the location may be watched: a folder
# that cannot be used still prints the path, with code 1.
shutil.rmtree(tmp / ".config", ignore_errors=True)
(tmp / ".config").mkdir()
(tmp / ".config" / "io.github.heinsk.devops-monitor").write_text("not a folder")
rc, out, err = tool("config_path.py")
check("an unusable location still prints the path but exits with 1",
      rc == 1 and out.strip() == str(cfg), (rc, out))
shutil.rmtree(tmp / ".config", ignore_errors=True)
rc, out, err = tool("config_path.py")
check("a usable location exits with 0", rc == 0 and out.strip() == str(cfg), (rc, out))


# ── the folder the file lives in is checked on every call ────────────────────
# Whoever can write there decides which organisation, clusters and repositories
# get queried, so it must be the person's own and closed to everyone else.
def fresh_home():
    shutil.rmtree(tmp / ".config", ignore_errors=True)
    shutil.rmtree(tmp / "dotfiles", ignore_errors=True)
    bundled.write_text(json.dumps(BASE, indent=2) + "\n")


fresh_home()
cfg.parent.mkdir(parents=True)
cfg.parent.chmod(0o777)
rc, out, err = tool("read_config.py")
check("a folder that was already too open is closed to 0700 and used",
      rc == 0 and oct(cfg.parent.stat().st_mode & 0o777) == "0o700" and cfg.is_file(),
      oct(cfg.parent.stat().st_mode))

# A symlinked folder (GNU Stow, chezmoi) is followed: the file is created in
# the real one, even before the file exists.
fresh_home()
(tmp / "dotfiles").mkdir(mode=0o755)
(tmp / ".config").mkdir()
cfg.parent.symlink_to(tmp / "dotfiles")
rc, out, err = tool("read_config.py")
check("a symlinked folder is followed and the file is created in the real one",
      rc == 0 and (tmp / "dotfiles" / "config.json").is_file(), err)
rc, out, err = tool("write_config.py", "github", "true")
check("...and a toggle writes there too",
      rc == 0 and json.loads((tmp / "dotfiles" / "config.json").read_text())["providers"]["github"] is True, err)

# ...but not when other users can write to it, and its mode is not ours to change.
fresh_home()
(tmp / "dotfiles").mkdir(mode=0o755)
(tmp / "dotfiles").chmod(0o777)
(tmp / ".config").mkdir()
cfg.parent.symlink_to(tmp / "dotfiles")
rc, out, err = tool("read_config.py")
check("a symlinked folder that others can write is refused: the shipped file is read instead",
      rc == 0 and not (tmp / "dotfiles" / "config.json").exists(), err)
rc, out, err = tool("write_config.py", "github", "true")
check("...and a toggle writes nothing",
      rc != 0 and not (tmp / "dotfiles" / "config.json").exists()
      and oct((tmp / "dotfiles").stat().st_mode & 0o777) == "0o777", err)

# A folder that belongs to someone else (only provable as root, which can chown).
if os.geteuid() == 0:
    fresh_home()
    cfg.parent.mkdir(parents=True)
    os.chown(cfg.parent, 12345, 12345)
    rc, out, err = tool("write_config.py", "github", "true")
    check("a folder owned by another user is refused", rc != 0 and "not owned by you" in err, err)

# The shipped file is read through one descriptor. If a path were checked and
# then opened, swapping it for a FIFO in between would block the read for ever:
# make os.stat claim a regular file while the real one is a FIFO.
fresh_home()
fifo = tmp / "fifo-config.json"
os.mkfifo(fifo)
probe = (
    "import os, sys\n"
    "sys.path.insert(0, %r)\n"
    "import config_path\n"
    "from pathlib import Path\n"
    "config_path.BUNDLED_PATH = Path(%r)\n"
    "real_stat, regular = os.stat, %r\n"
    "os.stat = lambda p, *a, **k: real_stat(regular) if str(p) == %r else real_stat(p, *a, **k)\n"
    "try:\n"
    "    config_path.ensure_config()\n"
    "except config_path.ConfigPathError as e:\n"
    "    print('refused')\n"
) % (str(tmp / "scripts"), str(fifo), str(bundled), str(fifo))
try:
    p = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=10,
                       env={"HOME": str(tmp), "PATH": "/usr/bin:/bin"})
    blocked, said = False, p.stdout.strip()
except subprocess.TimeoutExpired:
    blocked, said = True, "timeout"
check("a shipped file swapped for a FIFO after the check is refused, not read for ever",
      not blocked and said == "refused", said)
os.unlink(fifo)
fresh_home()

put()
rc, out, err = tool("read_config.py")
check("read_config prints the file", rc == 0 and json.loads(out) == BASE, err)
rc, out, err = tool("write_config.py", "kubernetes", "true")
now = json.loads(cfg.read_text())
check("write_config toggles one provider", rc == 0 and now["providers"]["kubernetes"] is True and now["providers"]["azureDevOps"] is True, err)
check("write_config keeps keys it does not know", now["myOwnKey"] == {"keep": [1, 2, 3]})
# notifications.enabled (master switch of the desktop alerts)
cfg.write_text(json.dumps({**BASE, "notifications": {"enabled": False, "providers": ["github"], "maxPerHour": 7}}, indent=2) + "\n")
rc, out, err = tool("write_config.py", "notifications", "true")
now = json.loads(cfg.read_text())
check("write_config turns notifications.enabled on and keeps the rest of the block",
      rc == 0 and now["notifications"] == {"enabled": True, "providers": ["github"], "maxPerHour": 7} and now["providers"] == BASE["providers"], err + str(now.get("notifications")))
rc, out, err = tool("write_config.py", "notifications", "false")
check("...and off again", rc == 0 and json.loads(cfg.read_text())["notifications"]["enabled"] is False, err)
cfg.write_text(json.dumps(BASE, indent=2) + "\n")
rc, out, err = tool("write_config.py", "notifications", "true")
now = json.loads(cfg.read_text())
check("a config without a notifications block gets {enabled: true} and nothing else changes",
      rc == 0 and now["notifications"] == {"enabled": True} and {k: v for k, v in now.items() if k != "notifications"} == BASE, err + str(now))
cfg.write_text(json.dumps({**BASE, "notifications": "yes"}))
before_bad = cfg.read_text()
rc, out, err = tool("write_config.py", "notifications", "true")
check("a notifications value that is not an object is refused and left alone", rc != 0 and cfg.read_text() == before_bad, err)
# history.enabled (the Kubernetes history switch, on unless it says false)
cfg.write_text(json.dumps({**BASE, "history": {"enabled": True}}, indent=2) + "\n")
rc, out, err = tool("write_config.py", "history", "false")
check("write_config turns history.enabled off", rc == 0 and json.loads(cfg.read_text())["history"] == {"enabled": False}, err)
rc, out, err = tool("write_config.py", "history", "true")
check("...and on again", rc == 0 and json.loads(cfg.read_text())["history"] == {"enabled": True}, err)
cfg.write_text(json.dumps(BASE, indent=2) + "\n")
rc, out, err = tool("write_config.py", "history", "false")
now = json.loads(cfg.read_text())
check("a config without a history block gets {enabled: false} and nothing else changes",
      rc == 0 and now["history"] == {"enabled": False} and {k: v for k, v in now.items() if k != "history"} == BASE, err + str(now))
cfg.write_text(json.dumps({**BASE, "history": "yes"}))
before_bad = cfg.read_text()
rc, out, err = tool("write_config.py", "history", "true")
check("a history value that is not an object is refused and left alone", rc != 0 and cfg.read_text() == before_bad, err)
put()
rc, out, err = tool("write_config.py", "bogus", "true")
check("write_config rejects an unknown provider", rc != 0)
rc, out, err = tool("write_config.py", "github", "maybe")
check("write_config rejects a value other than true/false", rc != 0)
before = cfg.read_text()
real = tmp / "real.json"; real.write_text(before); cfg.unlink(); cfg.symlink_to(real)
rc, out, err = tool("write_config.py", "github", "true")
check("write_config refuses a symlink and writes nothing", rc != 0 and real.read_text() == before and "symlink" in err, err)
cfg.unlink(); cfg.write_text("{ not json")
rc, out, err = tool("write_config.py", "github", "true")
check("write_config refuses invalid JSON and leaves the file", rc != 0 and cfg.read_text() == "{ not json", err)
cfg.write_text(json.dumps({"x": "y" * (300 * 1024)}))
rc, out, err = tool("read_config.py")
check("read_config refuses a file above 256 KB", rc != 0 and out == "", err[:100])
shutil.rmtree(tmp, ignore_errors=True)


# The plugin must install and run with the standard command: nothing in the
# file it ships with may need a CLI the install does not bring. No provider is
# enabled, so the panel opens and says so instead of failing on a missing az.
# The version is in two places and the marketplace reads one of them.
manifest = json.loads((REPO / "manifest.json").read_text())
check("the panel shows the version the manifest declares",
      ('pluginVersion: "%s"' % manifest["version"]) in (UI / "Panel.qml").read_text(),
      manifest["version"])

shipped = json.loads((REPO / "config.json").read_text())
for name, on in (shipped.get("providers") or {}).items():
    check("the shipped config leaves %s off" % name, on is False, on)
panel_src = (UI / "Panel.qml").read_text()
check("the panel says what to do when nothing is on",
      'objectName: "noProviders"' in panel_src and "NOTHING TO WATCH YET" in panel_src)
check("...naming the tool each provider needs, since none is installed for them",
      all(t in panel_src for t in ("needs az with the azure-devops extension",
                                   "needs kubectl and a kubeconfig",
                                   "needs gh, already signed in")))
check("...and offering the step that helps", "onClicked: tabs._tab = 1" in panel_src)
check("...which is gone as soon as a provider is on",
      'root.service.github.status === "disabled"' in panel_src)
check("the docs call every provider optional",
      all(("### %s (optional)" % p) in (REPO / "README.md").read_text()
          for p in ("Azure DevOps", "Kubernetes", "GitHub Actions")))
check("the documented default matches the file",
      "| `azureDevOps` | boolean | `false` |" in (REPO / "docs" / "configuration.md").read_text())

finish()
