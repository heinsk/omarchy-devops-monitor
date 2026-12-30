#!/usr/bin/python3
"""
scripts/state_store.py
The plugin's small piece of persistent state: which providers have their
notifications silenced, and in which order the provider cards are shown.
(Everything else lives in config.json, which this script never touches.)

Usage:
    state_store.py read
    state_store.py mute <azureDevOps|kubernetes|github> <EPOCH_SECONDS|forever|clear>
    state_store.py order <PROVIDER> <PROVIDER> <PROVIDER>

`read` prints {"mute": {"<provider>": <epoch seconds> | -1 (forever)},
"order": ["<provider>", ...]} and ALWAYS succeeds: a missing, unreadable,
oversized, foreign or corrupt file is treated as "nothing silenced, default
order". `order` is always the three providers, each once: unknown or repeated
names are dropped and missing ones are appended in the default order.

Where: $XDG_STATE_HOME/io.github.heinsk.devops-monitor/state.json (default
~/.local/state/...). Only an absolute $XDG_STATE_HOME is honoured.

Safety rules (this is a file the plugin writes on its own, so it is strict):
  - the folder is created 0700 and the file 0600; both must belong to the
    current user, and neither may be a symlink (the folder is opened with
    O_NOFOLLOW and every later access goes through that descriptor);
  - writes are atomic (temporary file + rename in the same folder) and
    serialized with flock, so two writers can never leave a half file;
  - the file is capped at 16 KiB and only the allow-listed providers and
    integer values survive a read; anything else is dropped;
  - no credentials, names of pods or any provider data are ever stored: only
    provider names (the card order) and times (the silences).
"""
from __future__ import annotations

import fcntl
import json
import os
import stat
import sys
import time

PLUGIN_ID = "io.github.heinsk.devops-monitor"
PROVIDERS = ("azureDevOps", "kubernetes", "github")
MAX_BYTES = 16 * 1024
FILE_NAME = "state.json"
LOCK_NAME = "state.lock"
MAX_EPOCH = 2 ** 40          # ~ year 36000; anything above is rejected


class StateError(Exception):
    pass


def _state_dir_path() -> str:
    base = os.environ.get("XDG_STATE_HOME", "")
    if not base or not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, PLUGIN_ID)


def _open_dir(create: bool) -> int:
    """Open the state folder with O_NOFOLLOW and check owner / type. Returns an fd."""
    path = _state_dir_path()
    if create:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise StateError(f"state folder not available ({exc.strerror or 'error'})")
    st = os.fstat(fd)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        os.close(fd)
        raise StateError("state folder is not owned by the current user")
    if st.st_mode & 0o077:
        os.fchmod(fd, 0o700)          # ours, but too open: tighten it
    return fd


def _clean(obj: object, now: float) -> dict[str, int]:
    """Keep only allow-listed providers with an integer value; drop expired ones."""
    mute: dict[str, int] = {}
    raw = obj.get("mute") if isinstance(obj, dict) else None
    if isinstance(raw, dict):
        for name in PROVIDERS:
            value = raw.get(name)
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            if value == -1 or (0 < value <= MAX_EPOCH and value > now):
                mute[name] = value
    return mute


def _clean_order(obj: object) -> list[str]:
    """The three providers, each once: stored names first, the rest in default order."""
    raw = obj.get("order") if isinstance(obj, dict) else None
    out: list[str] = []
    if isinstance(raw, list):
        for name in raw:
            if isinstance(name, str) and name in PROVIDERS and name not in out:
                out.append(name)
    return out + [name for name in PROVIDERS if name not in out]


def _read_file(dfd: int) -> dict:
    try:
        fd = os.open(FILE_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
    except OSError:
        return {}
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_size > MAX_BYTES:
            return {}
        data = os.read(fd, MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_BYTES:
        return {}
    try:
        return json.loads(data.decode("utf-8"))
    except Exception:
        return {}


def read_state() -> dict:
    try:
        dfd = _open_dir(create=False)
    except StateError:
        return {"mute": {}, "order": list(PROVIDERS)}
    try:
        data = _read_file(dfd)
        return {"mute": _clean(data, time.time()), "order": _clean_order(data)}
    finally:
        os.close(dfd)


def _update(change) -> None:
    """Read the file under the lock, let `change(mute, order)` edit it, write it back
    atomically. Both parts are cleaned first, so one writer never drops the other's data."""
    dfd = _open_dir(create=True)
    try:
        lock = os.open(LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = _read_file(dfd)
            mute = _clean(data, time.time())
            order = _clean_order(data)
            mute, order = change(mute, order)
            payload = json.dumps({"version": 1, "mute": mute, "order": order}, separators=(",", ":")).encode()
            tmp = f".{FILE_NAME}.{os.getpid()}.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
            try:
                try:
                    os.write(fd, payload)
                    os.fsync(fd)
                finally:
                    os.close(fd)
                os.rename(tmp, FILE_NAME, src_dir_fd=dfd, dst_dir_fd=dfd)
            except BaseException:
                try:
                    os.unlink(tmp, dir_fd=dfd)       # never leave a half-written temporary file
                except OSError:
                    pass
                raise
        finally:
            os.close(lock)           # releases the flock
    finally:
        os.close(dfd)


def write_mute(provider: str, until: str) -> None:
    if provider not in PROVIDERS:
        raise StateError("unknown provider")
    if until == "forever":
        value: int | None = -1
    elif until == "clear":
        value = None
    else:
        try:
            value = int(until)
        except ValueError:
            raise StateError("invalid time")
        if not 0 < value <= MAX_EPOCH:
            raise StateError("invalid time")

    def change(mute: dict[str, int], order: list[str]):
        if value is None:
            mute.pop(provider, None)
        else:
            mute[provider] = value
        return mute, order

    _update(change)


def write_order(names: list[str]) -> None:
    """Exactly the three providers, each once, in the order to show them."""
    if len(names) != len(PROVIDERS) or sorted(names) != sorted(PROVIDERS):
        raise StateError("order must list each provider once")

    _update(lambda mute, order: (mute, list(names)))


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[1] == "read":
        print(json.dumps(read_state()))
        return 0
    if len(argv) == 4 and argv[1] == "mute":
        try:
            write_mute(argv[2], argv[3])
        except (StateError, OSError) as exc:
            sys.stderr.write("state not saved: %s\n" % (getattr(exc, "strerror", None) or exc))
            return 1
        return 0
    if len(argv) == 5 and argv[1] == "order":
        try:
            write_order(argv[2:5])
        except (StateError, OSError) as exc:
            sys.stderr.write("state not saved: %s\n" % (getattr(exc, "strerror", None) or exc))
            return 1
        return 0
    sys.stderr.write("usage: state_store.py read | mute <provider> <epoch|forever|clear> | order <p> <p> <p>\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
