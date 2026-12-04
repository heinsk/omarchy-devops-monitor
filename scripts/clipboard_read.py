#!/usr/bin/env python3
"""
clipboard_read.py - read ONE line of plain text from the Wayland clipboard, with hard limits.

Used by the settings editor for pasting into its text boxes. The text boxes do not use
Qt's own paste because Qt reads the whole clipboard before a box can apply its length
limit; here the read is bounded in bytes and in time instead.

    clipboard_read.py MAX_CHARS [--primary]

MAX_CHARS is the length of the box (1..200). --primary reads the primary selection
(middle click) instead of the clipboard.

What it does
  * Runs  timeout --signal=KILL 2.5 wl-paste --no-newline --type text/plain  (argument
    array, no shell) in its own session, and reads its output for at most 2 seconds and
    at most MAX_CHARS*4+16 bytes. Past either limit it stops reading.
  * ALWAYS kills the whole session (timeout, wl-paste and anything they started) when
    it is done, however it ends; a stop signal (TERM / HUP / INT) is turned into a clean
    exit so that the same clean-up runs. If this script is killed so hard that nothing
    runs (SIGKILL), `timeout` still kills wl-paste after 2.5 seconds.
  * Never changes the text. It refuses what does not fit instead of cutting it: text
    longer than the box, text that is not one plain line (a line break, tab or other
    control / invisible character inside, or bytes that are not UTF-8). Only spaces and
    line breaks around the text are removed.

Prints the text (no trailing newline) and exits 0, or prints nothing and exits with
  2  longer than MAX_CHARS            5  could not read (failed or took too long)
  3  nothing to paste (empty / no text) 6  not one plain line of text
  4  wl-paste or timeout not installed 64 wrong arguments
"""
from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import time
import unicodedata

WL_PASTE = "/usr/bin/wl-paste"
TIMEOUT_BIN = "/usr/bin/timeout"
READ_SECONDS = 2.0          # this script stops reading after this long
BACKSTOP_SECONDS = "2.5"    # `timeout` kills wl-paste after this long, whatever happens to us
HARD_MAX_CHARS = 200

_STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)

OK, TOO_LONG, EMPTY, MISSING, FAILED, NOT_A_LINE, USAGE = 0, 2, 3, 4, 5, 6, 64


def _kill_group(proc: subprocess.Popen) -> None:
    """SIGKILL everything in the child's session. Called before the child is reaped, so
    its pid cannot have been reused yet."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _read(argv: list[str], cap: int, seconds: float) -> tuple[str, bytes, int | None]:
    """Run ARGV and read its stdout. Returns (how, data, exit code):
    how is "eof" (it finished), "cap" (more than CAP bytes came; DATA is cut at CAP) or
    "time" (it took longer than SECONDS)."""
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    data = bytearray()
    how = "eof"
    try:
        fd = proc.stdout.fileno()
        deadline = time.monotonic() + seconds
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                how = "time"
                break
            ready, _, _ = select.select([fd], [], [], left)
            if not ready:
                continue                      # the loop checks the deadline again
            chunk = os.read(fd, 4096)
            if not chunk:
                break                         # end of output
            data += chunk
            if len(data) > cap:
                how = "cap"
                del data[cap:]
                break
        if how == "eof":
            # The output ended: let it exit on its own, so that its exit code is its own
            # (killing it first would turn a normal exit into "killed").
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                how = "time"
    finally:
        # A stop signal must not interrupt the clean-up: ignore them until it is done.
        before = {sig: signal.signal(sig, signal.SIG_IGN) for sig in _STOP_SIGNALS}
        try:
            _kill_group(proc)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
            try:
                proc.stdout.close()
            except OSError:
                pass
        finally:
            for sig, handler in before.items():
                signal.signal(sig, handler)
    return how, bytes(data), proc.returncode


def _classify(raw: bytes, max_chars: int) -> tuple[int, str]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return NOT_A_LINE, ""
    text = text.strip()
    if text == "":
        return EMPTY, ""
    for ch in text:
        category = unicodedata.category(ch)
        # C*: control, format (zero-width, bidi), unassigned, private use, surrogates; Zl / Zp: line and paragraph separators.
        if category[0] == "C" or category in ("Zl", "Zp"):
            return NOT_A_LINE, ""
    if len(text) > max_chars:
        return TOO_LONG, ""
    return OK, text


def paste(max_chars: int, primary: bool = False, wl_paste: str = WL_PASTE,
          timeout_bin: str = TIMEOUT_BIN, seconds: float = READ_SECONDS) -> tuple[int, str]:
    """Return (exit code, text)."""
    if not (1 <= max_chars <= HARD_MAX_CHARS):
        return USAGE, ""
    if not (os.access(wl_paste, os.X_OK) and os.access(timeout_bin, os.X_OK)):
        return MISSING, ""
    argv = [timeout_bin, "--signal=KILL", BACKSTOP_SECONDS, wl_paste, "--no-newline", "--type", "text/plain"]
    if primary:
        argv.append("--primary")
    try:
        how, raw, rc = _read(argv, max_chars * 4 + 16, seconds)
    except OSError:
        return FAILED, ""
    if how == "time":
        return FAILED, ""
    if how == "cap":
        return TOO_LONG, ""
    if rc != 0:
        # wl-paste exits with 1 when the clipboard is empty or holds no text; 124 / 137 mean it was stopped.
        return (EMPTY, "") if (rc == 1 and not raw) else (FAILED, "")
    return _classify(raw, max_chars)


def _stop(signum, frame):
    for sig in _STOP_SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    raise SystemExit(FAILED)


def main(argv: list[str], wl_paste: str = WL_PASTE, timeout_bin: str = TIMEOUT_BIN,
         seconds: float = READ_SECONDS) -> int:
    args = argv[1:]
    primary = False
    if args and args[-1] == "--primary":
        primary = True
        args = args[:-1]
    if len(args) != 1 or not args[0].isascii() or not args[0].isdigit():
        return USAGE
    for sig in _STOP_SIGNALS:
        signal.signal(sig, _stop)
    code, text = paste(int(args[0]), primary, wl_paste, timeout_bin, seconds)
    if code == OK:
        sys.stdout.write(text)
        sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
