#!/usr/bin/python3
"""
scripts/history_store.py
How each Kubernetes cluster and namespace has been over the last 24 hours.

kubernetes.py calls record_and_view() after every refresh: it adds what it just
read to the history file and returns, for each cluster, a small summary the
panel draws (a strip of 48 half-hour blocks, restart counts, one strip of 24
hourly blocks per namespace). Nothing else reads or writes the file.

    history_store.py clear        delete the recorded history

What is stored (and what is not):
  - Time is cut into 30-minute slots, 48 of them (24 h). A slot keeps, per
    cluster, the worst state seen in it, the container restarts counted in it
    and, per namespace, the worst state seen in it.
  - Never stored: pod names, annotations, error messages, credentials or any
    other content of a cluster. Namespace names are, because the panel needs
    them to match a strip to its row; they are checked against Kubernetes'
    naming rule on the way in and on the way out.
  - A slot that does not exist means "no data" (the shell was not running).
    That is different from a bad state and is drawn differently.

Where: $XDG_STATE_HOME/io.github.heinsk.devops-monitor/history.json, next to
state.json and under the same rules (see state_store.py): folder 0700, file
0600, both owned by the current user, no symlinks, writes atomic and
serialized with flock. On top of that:
  - the file is capped at 768 KiB and read with a bounded read;
  - a file that is corrupt, too big, of another version or not ours is never
    trusted: it is replaced by an empty history, and the panel says so;
  - everything read back is re-validated (names, ranges, sizes) before use;
  - when nothing changed, the file is rewritten at most every 5 minutes.

record_and_view() never raises: history is a convenience, so a problem with it
becomes a short fixed message in the cluster's view and the rest of the panel
keeps working.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import sys
import time
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from state_store import StateError, _open_dir  # noqa: E402  (same folder, same checks)

FILE_NAME = "history.json"
LOCK_NAME = "history.lock"
VERSION = 1

MAX_BYTES = 768 * 1024
SLOT_SECONDS = 30 * 60
SLOTS = 48                     # 24 hours
HOURS = SLOTS // 2             # one block per hour in the namespace strips
MAX_CLUSTERS = 20              # same cap as kubernetes.py MAX_CONTEXTS
MAX_NAMESPACES = 30            # namespaces remembered per cluster and slot (worst first)
MAX_NAME_LEN = 253
MAX_RESTARTS = 10 ** 9
HEARTBEAT = 5 * 60             # rewrite an unchanged file at most this often
RESTART_GAP = 15 * 60          # an older reading is no baseline for counting restarts
RESET_NOTICE = 24 * 60 * 60    # how long the panel keeps saying the history was reset

LETTERS = "HWF"                # healthy, warning, failed (index = severity code)
NS_RE = re.compile(r"^(\?|[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?)$")
NS_CODE = {"healthy": 0, "warning": 1, "failed": 2}

MSG_UNAVAILABLE = "History is not available (state folder)"
MSG_NOT_SAVED = "History could not be saved"


def _valid_cluster_name(name: Any) -> bool:
    return (isinstance(name, str) and 0 < len(name) <= MAX_NAME_LEN
            and not re.search(r"[\x00-\x1f\x7f]", name))


def _int_in(value: Any, low: int, high: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return None
    return value


# ── Reading the file ─────────────────────────────────────────────────────────

def _read_file(dfd: int) -> tuple[Any, str]:
    """(parsed JSON, "ok") | (None, "missing") | (None, "bad"). Bounded, never follows links."""
    try:
        fd = os.open(FILE_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
    except FileNotFoundError:
        return None, "missing"
    except OSError:
        return None, "bad"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_size > MAX_BYTES:
            return None, "bad"
        data = os.read(fd, MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_BYTES:
        return None, "bad"
    try:
        return json.loads(data.decode("utf-8")), "ok"
    except (UnicodeDecodeError, ValueError):
        return None, "bad"


def _clean_bucket(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    sev = _int_in(raw.get("s"), 0, 2)
    restarts = _int_in(raw.get("r"), 0, MAX_RESTARTS)
    if sev is None or restarts is None:
        return None
    ns: dict[str, int] = {}
    raw_ns = raw.get("n")
    if isinstance(raw_ns, dict):
        for name, code in raw_ns.items():
            if len(ns) >= MAX_NAMESPACES:
                break
            if isinstance(name, str) and NS_RE.match(name) and _int_in(code, 0, 2) is not None:
                ns[name] = code
    return {"s": sev, "r": restarts, "n": ns}


def _clean(raw: Any, now: int) -> dict:
    """Keep only what is well-formed and inside the 24-hour window."""
    current = now // SLOT_SECONDS
    out: dict[str, Any] = {"clusters": {}, "resetAt": None}
    if not isinstance(raw, dict):
        return out
    reset_at = _int_in(raw.get("resetAt"), 1, now)
    out["resetAt"] = reset_at
    clusters = raw.get("clusters")
    if not isinstance(clusters, dict):
        return out
    for name, entry in clusters.items():
        if len(out["clusters"]) >= MAX_CLUSTERS:
            break
        if not _valid_cluster_name(name) or not isinstance(entry, dict):
            continue
        buckets: dict[int, dict] = {}
        raw_buckets = entry.get("b")
        if isinstance(raw_buckets, dict):
            for key, bucket in raw_buckets.items():
                try:
                    slot = int(key)
                except (TypeError, ValueError):
                    continue
                cleaned = _clean_bucket(bucket)
                if cleaned is not None and current - (SLOTS - 1) <= slot <= current:
                    buckets[slot] = cleaned
        last = _int_in(entry.get("last"), 0, MAX_RESTARTS)
        last_at = _int_in(entry.get("lastAt"), 1, now)
        if last is None or last_at is None or now - last_at > SLOTS * SLOT_SECONDS:
            last = last_at = None
        out["clusters"][name] = {"last": last, "lastAt": last_at, "b": buckets}
    return out


# ── Recording ────────────────────────────────────────────────────────────────

def _severity(cluster: dict) -> int | None:
    """0 healthy, 1 warning, 2 failed; None when the cluster has no usable state."""
    status = cluster.get("status")
    if status == "offline":
        return 2
    if status not in ("healthy", "warning"):
        return None
    for issue in cluster.get("issues") or []:
        if isinstance(issue, dict) and issue.get("severity") == "failed":
            return 2
    return 1 if status == "warning" else 0


def _record_cluster(entry: dict, cluster: dict, now: int) -> None:
    severity = _severity(cluster)
    if severity is None:
        return
    slot = now // SLOT_SECONDS
    bucket = entry["b"].setdefault(slot, {"s": 0, "r": 0, "n": {}})
    bucket["s"] = max(bucket["s"], severity)

    restarts = _int_in(cluster.get("restarts"), 0, MAX_RESTARTS)
    if restarts is not None:
        # Restarts = growth of the cluster's counter since the previous reading.
        # No recent reading (first one, or the shell was closed) means no baseline,
        # and a counter that went down (pods were deleted) counts as zero.
        if entry["last"] is not None and 0 <= now - entry["lastAt"] <= RESTART_GAP:
            bucket["r"] = min(MAX_RESTARTS, bucket["r"] + max(0, restarts - entry["last"]))
        entry["last"], entry["lastAt"] = restarts, now

    seen = bucket["n"]
    for ns in cluster.get("namespaces") or []:
        if not isinstance(ns, dict):
            continue
        name, code = ns.get("name"), NS_CODE.get(ns.get("severity"))
        if not isinstance(name, str) or not NS_RE.match(name) or code is None:
            continue
        if name in seen:
            seen[name] = max(seen[name], code)
        elif len(seen) < MAX_NAMESPACES:
            seen[name] = code


def _serialize(data: dict, now: int) -> bytes:
    """JSON for the file, within MAX_BYTES (the oldest slots go first if it is too big)."""
    while True:
        out = json.dumps({"v": VERSION, "w": now, "resetAt": data["resetAt"], "clusters": {
            name: {"last": e["last"], "lastAt": e["lastAt"], "b": {str(k): v for k, v in e["b"].items()}}
            for name, e in data["clusters"].items()}}, separators=(",", ":")).encode()
        slots = sorted({s for e in data["clusters"].values() for s in e["b"]})
        if len(out) <= MAX_BYTES or not slots:
            return out
        for e in data["clusters"].values():
            e["b"].pop(slots[0], None)


def _write_file(dfd: int, payload: bytes) -> None:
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


# ── What the panel gets ──────────────────────────────────────────────────────

def _view(entry: dict | None, ns_names: list[str], now: int, reset_at: int | None) -> dict:
    current = now // SLOT_SECONDS
    first = current - (SLOTS - 1)
    buckets = entry["b"] if entry else {}
    strip, restarts = [], []
    for slot in range(first, current + 1):
        b = buckets.get(slot)
        strip.append(LETTERS[b["s"]] if b else "N")
        restarts.append(b["r"] if b else 0)
    namespaces: dict[str, str] = {}
    for name in ns_names:
        if not isinstance(name, str) or not NS_RE.match(name):
            continue
        hours = []
        # Blocks follow the clock (slots 2h and 2h+1 are one hour), so a block never
        # changes its contents as time passes; only the newest one is still filling.
        for hour in range(current // 2 - HOURS + 1, current // 2 + 1):
            codes = [buckets[s]["n"][name] for s in (2 * hour, 2 * hour + 1)
                     if s in buckets and name in buckets[s]["n"]]
            hours.append(LETTERS[max(codes)] if codes else "N")
        namespaces[name] = "".join(hours)
    return {"strip": "".join(strip), "restarts": restarts, "restartsMax": max(restarts),
            "namespaces": namespaces, "seen": len(buckets),
            "reset": reset_at is not None and 0 <= now - reset_at < RESET_NOTICE}


def record_and_view(clusters: list[dict], now: int | float | None = None) -> dict[str, dict]:
    """Add this refresh to the history; return {cluster name: view} for the panel."""
    stamp = int(time.time() if now is None else now)
    names = [c["name"] for c in clusters if isinstance(c, dict) and _valid_cluster_name(c.get("name"))]
    try:
        return _record(clusters, names, stamp)
    except (StateError, OSError):
        message = MSG_UNAVAILABLE
    except Exception:  # best effort: the history must never take the panel down
        message = MSG_NOT_SAVED
    return {name: {"error": message} for name in names}


def _record(clusters: list[dict], names: list[str], now: int) -> dict[str, dict]:
    dfd = _open_dir(create=True)
    try:
        lock = os.open(LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            raw, state = _read_file(dfd)
            data = _clean(raw, now)
            written = _int_in(raw.get("w"), 0, now) if isinstance(raw, dict) else None
            if state == "bad" or (state == "ok" and (not isinstance(raw, dict) or raw.get("v") != VERSION)):
                data = {"clusters": {}, "resetAt": now}      # unreadable: start over, and say so
                written = None
            before = json.dumps(data, sort_keys=True)

            for cluster in clusters:
                name = cluster.get("name") if isinstance(cluster, dict) else None
                if not _valid_cluster_name(name):
                    continue
                if name not in data["clusters"] and len(data["clusters"]) >= MAX_CLUSTERS:
                    continue
                entry = data["clusters"].setdefault(name, {"last": None, "lastAt": None, "b": {}})
                _record_cluster(entry, cluster, now)
            data["clusters"] = {n: e for n, e in data["clusters"].items() if e["b"] or e["last"] is not None}

            if json.dumps(data, sort_keys=True) != before or written is None or now - written >= HEARTBEAT:
                try:
                    _write_file(dfd, _serialize(data, now))
                except OSError:
                    return {n: {**_view(data["clusters"].get(n), _ns_of(clusters, n), now, data["resetAt"]),
                                "error": MSG_NOT_SAVED} for n in names}
            return {n: _view(data["clusters"].get(n), _ns_of(clusters, n), now, data["resetAt"]) for n in names}
        finally:
            os.close(lock)
    finally:
        os.close(dfd)


def _ns_of(clusters: list[dict], name: str) -> list[str]:
    for c in clusters:
        if isinstance(c, dict) and c.get("name") == name:
            return [n.get("name") for n in c.get("namespaces") or [] if isinstance(n, dict)]
    return []


# ── Clearing ─────────────────────────────────────────────────────────────────

def clear() -> None:
    try:
        dfd = _open_dir(create=False)
    except StateError:
        return                       # no state folder: nothing recorded
    try:
        lock = os.open(LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                os.unlink(FILE_NAME, dir_fd=dfd)
            except FileNotFoundError:
                pass
        finally:
            os.close(lock)
    finally:
        os.close(dfd)


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[1] == "clear":
        try:
            clear()
        except OSError as exc:
            sys.stderr.write("history not cleared: %s\n" % (exc.strerror or "error"))
            return 1
        return 0
    sys.stderr.write("usage: history_store.py clear\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
