"""scripts/clipboard_read.py: the bounded clipboard read used by the settings editor's paste."""
import io, os, shutil, signal, stat, subprocess, sys, tempfile, time
from contextlib import redirect_stdout
from pathlib import Path
from support import *
import clipboard_read as cr

TMP = Path(tempfile.mkdtemp(prefix="devops-monitor-clip-"))
FAKE = TMP / "wl-paste"
TIMEOUT_BIN = shutil.which("timeout") or "/usr/bin/timeout"
check("the 'timeout' program (coreutils) is available for these tests", os.access(TIMEOUT_BIN, os.X_OK))


def fake(mode, payload=b"", exit_code=0):
    """A fake wl-paste. MODE: text | flood | hang | fork-hang | fork-exit."""
    (TMP / "mode").write_text(mode)
    (TMP / "payload").write_bytes(payload)
    (TMP / "exit").write_text(str(exit_code))
    for name in ("pid", "child", "args"):
        (TMP / name).unlink(missing_ok=True)
    FAKE.write_text(f"""#!{sys.executable}
import os, sys, time
d = {str(TMP)!r}
open(d + "/pid", "w").write(str(os.getpid()))
open(d + "/args", "w").write(" ".join(sys.argv[1:]))
mode = open(d + "/mode").read()
payload = open(d + "/payload", "rb").read()
code = int(open(d + "/exit").read())
if mode == "text":
    sys.stdout.buffer.write(payload); sys.stdout.flush(); sys.exit(code)
elif mode == "flood":
    out = sys.stdout.buffer
    chunk = b"a" * 65536
    while True:
        out.write(chunk); out.flush()
elif mode == "hang":
    sys.stdout.write("par"); sys.stdout.flush()
    time.sleep(60)
elif mode.startswith("fork"):
    if os.fork() == 0:                    # a helper that keeps stdout open and never answers
        open(d + "/child", "w").write(str(os.getpid()))
        time.sleep(60)
        os._exit(0)
    time.sleep(0.3)
    if mode == "fork-exit":               # the leader answers and exits; the helper stays behind
        sys.stdout.write("par"); sys.stdout.flush()
        os._exit(0)
    time.sleep(60)
""")
    FAKE.chmod(FAKE.stat().st_mode | stat.S_IXUSR)


def dead(pid_file, wait=2.0):
    """True when the process whose pid is in PID_FILE is gone (a zombie nobody reaped counts)."""
    end = time.monotonic() + wait
    while True:
        try:
            pid = int(pid_file.read_text())
        except (OSError, ValueError):
            return False
        try:
            os.kill(pid, 0)
            state = Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0]
            if state == "Z":
                return True
        except (ProcessLookupError, OSError, IndexError):
            return True
        if time.monotonic() > end:
            return False
        time.sleep(0.05)


def run(limit=64, primary=False, seconds=2.0):
    return cr.paste(limit, primary, str(FAKE), TIMEOUT_BIN, seconds)


# ---- what is pasted -------------------------------------------------------------
fake("text", b"my-org/web-app")
check("plain text", run() == (0, "my-org/web-app"), run())
fake("text", b"  \n my-org/web-app \r\n\n")
check("spaces and line breaks AROUND the text are removed", run() == (0, "my-org/web-app"), run())
fake("text", "My Project".encode())
check("a space inside is kept", run() == (0, "My Project"))
fake("text", "ñandú-プロジェクト".encode())
check("multi-byte text", run() == (0, "ñandú-プロジェクト"), run())
fake("text", b"a" * 64)
check("exactly the limit is accepted", run(64) == (0, "a" * 64))
fake("text", b"a" * 65)
check("one over the limit is refused, not cut", run(64) == (2, ""), run(64))
fake("text", ("ñ" * 64).encode())
check("the limit counts characters, not bytes", run(64) == (0, "ñ" * 64))
fake("text", b"a" * 1000)
check("a long text is refused", run(64) == (2, ""))
fake("text", b"", 1)
check("empty clipboard (wl-paste exits 1) -> nothing to paste", run() == (3, ""), run())
fake("text", b"   \n  ")
check("only spaces -> nothing to paste", run() == (3, ""), run())
fake("text", b"partial", 3)
check("a failing wl-paste that printed something -> could not read", run() == (5, ""), run())
for what, payload in (("a line break inside", b"a/b\nc/d"), ("a tab inside", b"a/b\tc"), ("an escape character", b"a/b\x1b[31m"),
                      ("a NUL byte", b"a/b\x00c"), ("a zero-width space", "a/b​c".encode()), ("a bidi override", "a/b‮c".encode()),
                      ("a line separator", "a/b c".encode()), ("invalid UTF-8", b"a/\xff\xfeb"), ("a BOM inside", "a/﻿b".encode())):
    fake("text", payload)
    check("%s -> not one plain line" % what, run() == (6, ""), run())
fake("text", b"x")
run(64, True)
check("--primary is passed to wl-paste", "--primary" in (TMP / "args").read_text(), (TMP / "args").read_text())
run(64, False)
check("...and only then", "--primary" not in (TMP / "args").read_text())
check("it asks wl-paste for text only, without a trailing newline", "--no-newline" in (TMP / "args").read_text() and "--type text/plain" in (TMP / "args").read_text())

# ---- limits in bytes and time -----------------------------------------------------
fake("flood")
t0 = time.monotonic(); res = run(64, seconds=5.0); took = time.monotonic() - t0
check("an endless clipboard is refused as too long", res == (2, ""), res)
check("...quickly, without reading it all (< 1.5 s)", took < 1.5, took)
check("...and wl-paste is killed", dead(TMP / "pid"))
fake("hang")
t0 = time.monotonic(); res = run(64, seconds=0.6); took = time.monotonic() - t0
check("an owner that never answers -> could not read", res == (5, ""), res)
check("...after about the time limit (0.5 - 1.5 s)", 0.5 <= took < 1.5, took)
check("...and wl-paste is killed", dead(TMP / "pid"))
for mode in ("fork-hang", "fork-exit"):
    fake(mode)
    t0 = time.monotonic(); res = run(64, seconds=1.0); took = time.monotonic() - t0
    check("%s: returns in time (< 2 s)" % mode, took < 2.0, (res, took))
    check("%s: the helper process was started" % mode, (TMP / "child").exists())
    check("%s: the helper is killed" % mode, dead(TMP / "child"))
    check("%s: wl-paste is killed" % mode, dead(TMP / "pid"))
fake("fork-hang")
kids = []
for i in range(3):
    run(64, seconds=0.8)
    keep = TMP / ("child%d" % i)
    keep.write_text((TMP / "child").read_text())
    kids.append(keep)
check("three pastes in a row leave no helper running", all(dead(k) for k in kids))

# ---- being stopped ------------------------------------------------------------------
def runner(mode):
    fake(mode)
    code = ("import sys; sys.path.insert(0, %r); import clipboard_read as c; sys.exit(c.main(['x', '64'], %r, %r, 30))"
            % (str(SCRIPTS), str(FAKE), TIMEOUT_BIN))
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    for _ in range(80):
        if (TMP / "pid").exists() and (mode == "hang" or (TMP / "child").exists()):
            break
        time.sleep(0.05)
    time.sleep(0.2)
    return p
for mode in ("hang", "fork-hang", "fork-exit"):
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        p = runner(mode)
        p.send_signal(sig)
        try:
            rc = p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill(); rc = None
        ok = rc == 5 and dead(TMP / "pid") and (mode == "hang" or dead(TMP / "child"))
        check("%s stops the script (%s) quickly and kills everything it started" % (signal.Signals(sig).name, mode), ok, (rc,))
# If the script is killed so hard that nothing can run, `timeout` still stops wl-paste.
p = runner("hang")
p.kill(); p.wait()
check("after SIGKILL of the script, wl-paste is still stopped by `timeout` (within 4 s)", dead(TMP / "pid", wait=4.0))

# ---- missing programs and arguments ------------------------------------------------
check("wl-paste missing -> code 4", cr.paste(64, False, str(TMP / "nope"), TIMEOUT_BIN, 1.0) == (4, ""))
fake("text", b"x")
check("timeout missing -> code 4", cr.paste(64, False, str(FAKE), str(TMP / "nope"), 1.0) == (4, ""))
fake("text", b"my-org/web-app")
def call(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cr.main(["clipboard_read.py", *argv], str(FAKE), TIMEOUT_BIN, 2.0)
    return code, buf.getvalue()
check("main prints the text with no newline", call(["64"]) == (0, "my-org/web-app"), call(["64"]))
check("main accepts --primary", call(["64", "--primary"]) == (0, "my-org/web-app"))
for bad in (["0"], ["201"], ["x"], [], ["64", "65"], ["-1"], ["64", "--primary", "x"], ["６４"], ["--primary"]):
    check("main refuses arguments %r" % (bad,), call(bad)[0] == 64, call(bad))
fake("text", b"x" * 70)
check("main prints nothing when the text is too long", call(["64"]) == (2, ""), call(["64"]))
finish()
