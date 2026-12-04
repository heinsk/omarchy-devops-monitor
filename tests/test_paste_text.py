"""scripts/paste_text.py: the bounded clipboard read used by the settings editor's text boxes."""
import io, os, stat, sys, tempfile, time
from contextlib import redirect_stdout
from pathlib import Path
from support import *
import paste_text

TMP = Path(tempfile.mkdtemp(prefix="devops-monitor-paste-"))
FAKE = TMP / "wl-paste"
PIDFILE = TMP / "pid"
ARGSFILE = TMP / "args"


def fake(mode: str, payload: str = ""):
    """A fake wl-paste. MODE: text | empty | flood | hang | fail."""
    (TMP / "mode").write_text(mode)
    (TMP / "payload").write_text(payload)
    FAKE.write_text(f"""#!{sys.executable}
import os, sys, time
d = {str(TMP)!r}
open(d + "/pid", "w").write(str(os.getpid()))
open(d + "/args", "w").write(" ".join(sys.argv[1:]))
mode = open(d + "/mode").read()
payload = open(d + "/payload").read()
if mode == "text":
    sys.stdout.write(payload); sys.stdout.flush()
elif mode == "empty":
    sys.exit(1)
elif mode == "flood":
    out = sys.stdout.buffer
    chunk = b"a" * 65536
    while True:
        out.write(chunk); out.flush()
elif mode == "hang":
    sys.stdout.write("par"); sys.stdout.flush()
    time.sleep(60)
elif mode == "fail":
    sys.stdout.write("partial"); sys.stdout.flush(); sys.exit(3)
""")
    FAKE.chmod(FAKE.stat().st_mode | stat.S_IXUSR)


def gone(pid_file=PIDFILE):
    try:
        pid = int(pid_file.read_text())
    except (OSError, ValueError):
        return False
    for _ in range(20):                    # give the kernel a moment to reap it
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        try:
            os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            pass
        time.sleep(0.05)
    return False


def run(max_chars, primary=False, timeout=2.0):
    return paste_text.paste(max_chars, primary, str(FAKE), timeout)


fake("text", "https://dev.azure.com/my-org")
check("plain text is returned", run(200) == (0, "https://dev.azure.com/my-org"), run(200))
check("the clipboard is read as plain text, no newline, no primary", ARGSFILE.read_text() == "--no-newline --type text/plain", ARGSFILE.read_text())
run(200, primary=True)
check("--primary is passed for a middle click", ARGSFILE.read_text().endswith("--primary"), ARGSFILE.read_text())

fake("text", "  my-org/web-app \r\n\t")
check("surrounding whitespace is dropped", run(200) == (0, "my-org/web-app"), run(200))
fake("text", "line one\nline two​\u0007 end")
check("line breaks and control / invisible characters become single spaces", run(200) == (0, "line one line two end"), run(200))

fake("text", "x" * 64)
check("text of exactly the limit fits", run(64) == (0, "x" * 64))
fake("text", "x" * 65)
check("one character over the limit is refused, not cut", run(64) == (2, ""), run(64))
fake("text", "é" * 200)
check("multi-byte text is counted in characters (200 of 200 fits)", run(200) == (0, "é" * 200), run(200)[0])
fake("text", "é" * 201)
check("201 multi-byte characters are refused", run(200) == (2, ""))
fake("text", "   \n\t ")
check("only whitespace -> nothing to paste", run(64) == (3, ""), run(64))
fake("empty")
check("empty clipboard (wl-paste exits 1) -> nothing to paste", run(64) == (3, ""), run(64))
fake("fail")
check("wl-paste failing after sending data -> could not read", run(64) == (5, ""), run(64))

# The clipboard owner sends an endless stream: it must be cut off after a few hundred
# bytes, quickly, and the process must not be left running.
fake("flood")
t0 = time.monotonic()
res = run(64, timeout=5.0)
took = time.monotonic() - t0
check("an endless clipboard is refused as too long", res == (2, ""), res)
check("... without reading it all or waiting for the timeout (< 2 s)", took < 2.0, took)
check("... and wl-paste is killed", gone())

# The owner never answers: it must give up at the time limit and kill it.
fake("hang")
t0 = time.monotonic()
res = run(64, timeout=0.6)
took = time.monotonic() - t0
check("an unresponsive clipboard owner -> could not read", res == (5, ""), res)
check("... after about the time limit (0.5 - 2 s)", 0.5 <= took < 2.0, took)
check("... and wl-paste is killed", gone())

check("wl-paste not installed -> code 4", paste_text.paste(64, False, str(TMP / "nope"), 1.0) == (4, ""))

# main(): argument handling and output
fake("text", "my-org/web-app")
def call(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = paste_text.main(["paste_text.py", *argv], str(FAKE), 2.0)
    return code, buf.getvalue()
check("main prints the text with no trailing newline", call(["64"]) == (0, "my-org/web-app"), call(["64"]))
check("main accepts --primary", call(["64", "--primary"]) == (0, "my-org/web-app"))
for bad in (["0"], ["201"], ["x"], [], ["64", "65"], ["-1"], ["64", "--primary", "x"]):
    check("main refuses arguments %r" % (bad,), call(bad)[0] == 64, call(bad))
fake("text", "x" * 70)
check("main prints nothing when the text is too long", call(["64"]) == (2, ""), call(["64"]))
finish()
