#!/usr/bin/python3
"""
scripts/paste_text.py
A bounded clipboard read for the settings editor's text boxes.

    paste_text.py MAX_CHARS [--primary]

Why it exists: the text boxes of the panel live inside the shell that draws the
bar. Qt's own paste reads the WHOLE clipboard (or primary selection) from the
owning application before the box can apply its length limit, so a huge or
unresponsive clipboard owner could stall the shell. The panel therefore turns
the native paste off and asks this script instead. It:

  - runs `wl-paste` (package wl-clipboard) with an argument array, no shell;
  - gives it at most TIMEOUT seconds in total, then kills it;
  - reads at most MAX_CHARS * 4 + 8 bytes (UTF-8 never needs more than 4 bytes
    per character), then kills it, so a large clipboard is never read in full;
  - turns control characters, line breaks and runs of spaces into one space;
  - refuses (exit 2) text that does not fit MAX_CHARS, instead of cutting it,
    so a half-pasted URL can never be saved as if it were complete.

Output: the text on stdout (no trailing newline), at most MAX_CHARS characters.

Exit codes: 0 ok | 2 too long | 3 nothing to paste | 4 wl-paste not installed |
            5 could not read (timeout, wl-paste failed) | 64 bad arguments
"""
from __future__ import annotations

import os
import re
import select
import subprocess
import sys
import time

WL_PASTE = "/usr/bin/wl-paste"
TIMEOUT = 2.0
HARD_MAX_CHARS = 200            # the longest value any settings box accepts

_NOISE = re.compile(
    "[\u0000-\u001f\u007f-\u009f​-‏‪-‮⁠-⁤⁦-⁯﻿\\s]+"
)

OK, TOO_LONG, EMPTY, MISSING, FAILED, USAGE = 0, 2, 3, 4, 5, 64


def _read_bounded(argv: list[str], cap: int, timeout: float) -> tuple[int, bytes, bool]:
    """Run ARGV; return (return code or -1, at most CAP bytes, True when more was available)."""
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    data = bytearray()
    more = False
    timed_out = False
    deadline = time.monotonic() + timeout
    fd = proc.stdout.fileno()
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                timed_out = True
                break
            ready, _, _ = select.select([fd], [], [], min(left, 0.2))
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            room = cap - len(data)
            data.extend(chunk[:max(room, 0)])
            if len(chunk) > room:
                more = True
                break
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        try:
            proc.stdout.close()
        except OSError:
            pass
    if timed_out:
        return -1, bytes(data), more
    return proc.returncode if proc.returncode is not None else -1, bytes(data), more


def paste(max_chars: int, primary: bool = False, wl_paste: str = WL_PASTE,
          timeout: float = TIMEOUT) -> tuple[int, str]:
    """Return (exit code, text)."""
    if not (1 <= max_chars <= HARD_MAX_CHARS):
        return USAGE, ""
    if not os.access(wl_paste, os.X_OK):
        return MISSING, ""
    argv = [wl_paste, "--no-newline", "--type", "text/plain"]
    if primary:
        argv.append("--primary")
    cap = max_chars * 4 + 8
    try:
        rc, raw, more = _read_bounded(argv, cap, timeout)
    except OSError:
        return FAILED, ""
    if rc == -1:
        return FAILED, ""                    # timed out
    if rc != 0 and not more:
        # wl-paste exits non-zero when the clipboard is empty or has no text
        return (EMPTY, "") if not raw else (FAILED, "")
    text = _NOISE.sub(" ", raw.decode("utf-8", errors="ignore")).strip()
    if more or len(text) > max_chars:
        return TOO_LONG, ""
    if not text:
        return EMPTY, ""
    return OK, text


def main(argv: list[str], wl_paste: str = WL_PASTE, timeout: float = TIMEOUT) -> int:
    args = argv[1:]
    primary = False
    if args and args[-1] == "--primary":
        primary = True
        args = args[:-1]
    if len(args) != 1 or not args[0].isdigit():
        return USAGE
    code, text = paste(int(args[0]), primary, wl_paste, timeout)
    if code == OK:
        sys.stdout.write(text)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
