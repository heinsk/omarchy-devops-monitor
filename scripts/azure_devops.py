#!/usr/bin/python3
"""
scripts/azure_devops.py
Fetch Azure DevOps pipeline, release, and deployment status.

Supports multiple organizations and projects simultaneously.
Outputs a single normalized JSON object to stdout.
Exits 0 on success, 1 on unrecoverable failure.

Usage:
    azure_devops.py [--mock] [--top N]
                    [--target ORG PROJECT [--target ORG2 PROJECT2 ...]]

Authentication:
    Uses the existing `az` / `az devops` CLI session: `az login` (an Azure
    subscription is not needed, `--allow-no-subscriptions` is enough) or a
    personal access token from `az devops login`. No credentials are stored
    or printed by this plugin.

Dependencies:
    - azure-cli  (az)
    - azure-devops extension  (az extension add --name azure-devops)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from provider_notice import make_notice  # noqa: E402  (fixed-text notices)

# ── Constants ─────────────────────────────────────────────────────────────────

PROVIDER  = "azure-devops"
MOCK_FILE = Path(__file__).parent.parent / "mock" / "azure-devops.json"

ALLOWED_AZURE_HOSTS = {
    "dev.azure.com",
    "vsrm.dev.azure.com",
    "visualstudio.com",
}

MAX_STDOUT_BYTES   = 512 * 1024   # 512 KB — producer-side cap (reject at cap+1)
MAX_STDERR_BYTES   = 16  * 1024   # 16 KB
MAX_OUTPUT_BYTES   = 256 * 1024   # 256 KB — cap on final JSON output to QML
MAX_RELEASE_DETAIL = 10
MAX_TIMELINE_RUNS  = 3
MAX_TOP            = 100
MAX_ARG_LEN        = 256
MAX_CHECK_BYTES     = 64  * 1024  # 64 KB — az --version can be large with many extensions
MAX_TARGETS         = 20          # hard cap on number of --target entries processed
CMD_TIMEOUT        = 30           # seconds — wall-clock deadline per subprocess call

PIPELINE_RUNNING_STATES = {"inprogress", "running", "cancelling"}
PIPELINE_SUCCESS_STATES = {"succeeded", "success", "partiallysucceeded"}
PIPELINE_FAILED_STATES  = {"failed", "failure", "canceled", "cancelled"}

RELEASE_RUNNING_STATES  = {"inprogress", "active", "queued", "scheduled"}
RELEASE_SUCCESS_STATES  = {"succeeded", "success", "partiallysucceeded"}
RELEASE_FAILED_STATES   = {"failed", "failure", "rejected", "abandoned", "canceled", "cancelled"}

# ── Module-level cached az path ───────────────────────────────────────────────

_AZ_PATH: str | None = None


def _find_az() -> str:
    global _AZ_PATH
    if _AZ_PATH is None:
        path = shutil.which("az", path="/usr/local/bin:/usr/bin:/bin")
        if not path:
            raise RuntimeError("az CLI not found — install azure-cli")
        _AZ_PATH = path
    return _AZ_PATH


# ── Active-process registry for signal-based cleanup ──────────────────────────
#
# az is started with start_new_session=True so it lives in its own session,
# independent of this script's session. If this script itself is killed
# (e.g. QML calling terminate() on the Python process), the az child would
# be orphaned and keep running unless we explicitly kill it here first.

_active_procs: set[subprocess.Popen] = set()


def _register_proc(proc: subprocess.Popen) -> None:
    _active_procs.add(proc)


def _unregister_proc(proc: subprocess.Popen) -> None:
    _active_procs.discard(proc)


def _kill_pgroup(proc: subprocess.Popen) -> None:
    """Kill the entire process group — handles az spawning child processes."""
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _cleanup_and_exit(signum, frame) -> None:
    """
    Signal handler: if this script is terminated, kill every active
    az child process group before exiting, so nothing is orphaned.
    """
    for proc in list(_active_procs):
        _kill_pgroup(proc)
    sys.exit(1)


signal.signal(signal.SIGTERM, _cleanup_and_exit)
signal.signal(signal.SIGINT,  _cleanup_and_exit)


# ── Security helpers ──────────────────────────────────────────────────────────

def _trusted_env() -> dict[str, str]:
    home = os.environ.get("HOME", "")
    return {
        "HOME":                                home,
        "PATH":                                "/usr/local/bin:/usr/bin:/bin",
        "AZURE_CONFIG_DIR":                    os.path.join(home, ".azure"),
        "AZURE_EXTENSION_USE_DYNAMIC_INSTALL": "no",
    }


def _validate_azure_url(url: str) -> str:
    if not url:
        return ""
    try:
        # No whitespace, control or backslash characters: browsers read some of them
        # differently from urlparse().
        if any(ch.isspace() or not ch.isprintable() or ch == "\\" for ch in url):
            return ""
        parsed = urlparse(url)
        if parsed.scheme != "https":
            return ""
        # "https://dev.azure.com:443@evil.com/" has the user name "dev.azure.com" and
        # the real host evil.com: refuse user information, and judge the real hostname.
        if parsed.username is not None or parsed.password is not None:
            return ""
        host = (parsed.hostname or "").lower()
        if any(host == h or host.endswith("." + h) for h in ALLOWED_AZURE_HOSTS):
            return url
    except Exception:
        pass
    return ""


def _validate_org(org: str) -> bool:
    if not org or len(org) > MAX_ARG_LEN:
        return False
    return bool(_validate_azure_url(org.rstrip("/") + "/"))


def _validate_project(project: str) -> bool:
    if not project or len(project) > 64:
        return False
    return bool(re.match(r'^[\w][\w\s\-\.]{0,63}$', project))


def _scrub(text: str) -> str:
    return re.sub(r"[A-Za-z0-9+/]{40,}={0,2}", "[REDACTED]", text)


# ── Concurrent, deadline-bound stream draining ────────────────────────────────

def _drain_streams(
    proc: subprocess.Popen,
    cap_out: int,
    cap_err: int,
    deadline_s: float,
) -> tuple[bytes, bytes, bool, bool]:
    """
    Read stdout and stderr concurrently using select.poll(), bounded by a
    single wall-clock deadline. This avoids the sequential-read hang where
    a child that never closes stdout blocks forever before stderr — or the
    timeout — is ever reached, and avoids the pipe-buffer deadlock where the
    child fills stderr while we are blocked reading stdout.

    Returns (stdout_bytes, stderr_bytes, timed_out, overflowed).
    Caps are enforced during the read (producer-side), not after.
    """
    stdout_fd = proc.stdout.fileno()
    stderr_fd = proc.stderr.fileno()

    poller = select.poll()
    poller.register(stdout_fd, select.POLLIN | select.POLLHUP | select.POLLERR)
    poller.register(stderr_fd, select.POLLIN | select.POLLHUP | select.POLLERR)

    buffers: dict[int, bytearray] = {stdout_fd: bytearray(), stderr_fd: bytearray()}
    caps:    dict[int, int]       = {stdout_fd: cap_out, stderr_fd: cap_err}
    open_fds = {stdout_fd, stderr_fd}

    start = time.monotonic()

    while open_fds:
        remaining = deadline_s - (time.monotonic() - start)
        if remaining <= 0:
            return bytes(buffers[stdout_fd]), bytes(buffers[stderr_fd]), True, False

        events = poller.poll(remaining * 1000)  # milliseconds
        if not events:
            continue  # loop re-checks remaining time

        for fd, ev in events:
            if ev & select.POLLIN:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    poller.unregister(fd)
                    open_fds.discard(fd)
                    continue
                buffers[fd].extend(chunk)
                if len(buffers[fd]) > caps[fd]:
                    return (
                        bytes(buffers[stdout_fd])[:caps[stdout_fd]],
                        bytes(buffers[stderr_fd])[:caps[stderr_fd]],
                        False,
                        True,
                    )
            elif ev & (select.POLLHUP | select.POLLERR):
                poller.unregister(fd)
                open_fds.discard(fd)

    return bytes(buffers[stdout_fd]), bytes(buffers[stderr_fd]), False, False


def _run(args: list[str]) -> tuple[list[Any], str | None]:
    """
    Run an az CLI command with concurrently-drained, byte-capped,
    deadline-bound output. Kills the process group on overflow or timeout,
    including any grandchild processes az itself spawns.
    Returns (parsed_json_list, error_string). Never raises.
    """
    try:
        az = _find_az()
    except RuntimeError as exc:
        return [], str(exc)

    cmd = [az if a == "az" else a for a in args] + ["--output", "json"]

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_trusted_env(),
            start_new_session=True,   # own process group — killable as a tree
        )
    except FileNotFoundError:
        return [], "az CLI not found — install azure-cli"
    except Exception as exc:
        return [], str(exc)

    _register_proc(proc)
    try:
        stdout_data, stderr_data, timed_out, overflowed = _drain_streams(
            proc, MAX_STDOUT_BYTES, MAX_STDERR_BYTES, CMD_TIMEOUT
        )

        if timed_out:
            _kill_pgroup(proc)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            return [], f"Command timed out after {CMD_TIMEOUT}s — process group killed"

        if overflowed:
            _kill_pgroup(proc)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            return [], "Response exceeded byte cap — process group killed"

        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _kill_pgroup(proc)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            return [], "Process did not exit after streams closed — killed"

    finally:
        _unregister_proc(proc)
        try:
            proc.stdout.close()
            proc.stderr.close()
        except Exception:
            pass

    if proc.returncode != 0:
        err = _scrub(stderr_data.decode("utf-8", errors="replace").strip()) or f"az exited {proc.returncode}"
        return [], err

    try:
        data = json.loads(stdout_data)
        if isinstance(data, dict):
            data = [data]
        return data or [], None
    except json.JSONDecodeError as exc:
        return [], f"JSON parse error: {exc}"


def _run_simple(cmd: list[str]) -> tuple[int, bytes, bytes]:
    """
    Run a simple command (az --version, az account show, etc.) with the
    same concurrent, deadline-bound, byte-capped draining as _run().
    Returns (returncode, stdout, stderr).
    """
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_trusted_env(),
            start_new_session=True,
        )
    except Exception as exc:
        return -1, b"", str(exc).encode()

    _register_proc(proc)
    try:
        stdout_data, stderr_data, timed_out, overflowed = _drain_streams(
            proc, MAX_CHECK_BYTES, MAX_STDERR_BYTES, 10
        )

        if timed_out or overflowed:
            _kill_pgroup(proc)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            return -1, b"", b"timed out or exceeded byte cap"

        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _kill_pgroup(proc)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            return -1, b"", b"process did not exit after streams closed"

        return proc.returncode, stdout_data, stderr_data

    finally:
        _unregister_proc(proc)
        try:
            proc.stdout.close()
            proc.stderr.close()
        except Exception:
            pass


# ── Dependency / auth checks ──────────────────────────────────────────────────

def check_az() -> tuple[str | None, str | None, str | None]:
    """Return (error, error_code, dependency)."""
    try:
        az = _find_az()
        rc, _, _ = _run_simple([az, "--version"])
        return (None, None, None) if rc == 0 else (
            "az CLI returned non-zero on --version", None, None
        )
    except RuntimeError as exc:
        # _find_az() raises this specifically when the az binary is missing.
        return str(exc), "missing_dependency", "azure-cli"


def check_az_devops() -> tuple[str | None, str | None, str | None]:
    try:
        az = _find_az()
        rc, _, _ = _run_simple([az, "extension", "show", "--name", "azure-devops"])
        return (None, None, None) if rc == 0 else (
            "az devops extension not installed — run: az extension add --name azure-devops",
            None, None,
        )
    except RuntimeError as exc:
        return str(exc), "missing_dependency", "azure-cli"


# There is deliberately no "az account show" check. That command is about Azure
# (Entra ID) sessions, but Azure DevOps also works with a personal access token
# from `az devops login`, which has no Azure account at all. The real queries
# decide: when az devops says nobody is signed in, the panel shows the sign-in
# notice (see main()).
NOT_SIGNED_IN = "Before you can run Azure DevOps commands"   # fixed text printed by the az devops extension
MSG_NOT_SIGNED_IN = "Not signed in to Azure DevOps — run: az login --allow-no-subscriptions"


def _is_not_signed_in(err: Any) -> bool:
    return isinstance(err, str) and NOT_SIGNED_IN in err


# ── State helpers ─────────────────────────────────────────────────────────────

def _run_state(run: dict) -> str:
    status = (run.get("status") or "").lower()
    result = (run.get("result") or "").lower()
    if status in PIPELINE_RUNNING_STATES:  return "running"
    if result in PIPELINE_SUCCESS_STATES:  return "success"
    if result in PIPELINE_FAILED_STATES:   return "failed"
    if status in PIPELINE_SUCCESS_STATES:  return "success"
    if status in PIPELINE_FAILED_STATES:   return "failed"
    return "unknown"


def _release_state(rel: dict) -> str:
    environments = rel.get("environments") or []
    if environments:
        env_statuses = [(e.get("status") or "").lower() for e in environments]
        if any(s in {"rejected", "failed", "canceled", "cancelling"} for s in env_statuses):
            return "failed"
        if any(s in {"inprogress", "queued", "scheduled"} for s in env_statuses):
            return "running"
        if all(s == "succeeded" for s in env_statuses if s != "notstarted"):
            return "success"
    raw = (rel.get("status") or "").lower()
    if raw in RELEASE_RUNNING_STATES:  return "running"
    if raw in RELEASE_SUCCESS_STATES:  return "success"
    if raw in RELEASE_FAILED_STATES:   return "failed"
    return "unknown"


def _duration_minutes(start: str, finish: str, is_running: bool) -> int:
    if not start:
        return -1
    try:
        def _parse(s: str) -> datetime:
            s = s.split(".")[0].rstrip("Z")
            return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        t_start = _parse(start)
        t_end   = _parse(finish) if finish and not is_running else datetime.now(timezone.utc)
        return max(0, int((t_end - t_start).total_seconds() / 60))
    except Exception:
        return -1


# ── Per-target fetchers ───────────────────────────────────────────────────────

def fetch_target(org: str, project: str, top: int) -> dict[str, Any]:
    base = ["--org", org, "--project", project]

    runs,          runs_err     = _run(["az", "pipelines", "runs", "list",
                                        "--top", str(top), "--status", "all"] + base)
    releases_list, releases_err = _run(["az", "pipelines", "release", "list",
                                        "--top", str(top)] + base)

    releases: list[dict] = []
    for rel in releases_list[:MAX_RELEASE_DETAIL]:
        rel_id = rel.get("id")
        if rel_id:
            detail, _ = _run(["az", "pipelines", "release", "show",
                               "--id", str(rel_id)] + base)
            if detail:
                releases.extend(detail if isinstance(detail, list) else [detail])
            else:
                releases.append(rel)
        else:
            releases.append(rel)

    pipeline_counts = _count_states(runs,     PIPELINE_RUNNING_STATES, PIPELINE_SUCCESS_STATES, PIPELINE_FAILED_STATES)
    release_counts  = _count_states(releases, RELEASE_RUNNING_STATES,  RELEASE_SUCCESS_STATES,  RELEASE_FAILED_STATES)

    errors = [e for e in (runs_err, releases_err) if e]
    status = _derive_status(pipeline_counts, release_counts, bool(errors), bool(runs or releases))

    result: dict[str, Any] = {
        "organization":  org,
        "project":       project,
        "status":        status,
        "pipelines":     pipeline_counts,
        "deployments":   release_counts,
        "pipelineList":  _build_pipeline_list(runs, org, project),
        "releaseList":   _build_release_list(releases, org, project),
    }
    if errors:
        result["warnings"] = errors
    return result


def _short_branch(ref: Any) -> str:
    """Readable branch name from a build's sourceBranch (e.g. refs/heads/main).

    refs/heads/x -> x, refs/pull/N/merge -> "PR #N", refs/tags/x -> "tag x".
    Control characters are dropped and the result is length-bounded; it is
    only ever displayed as plain text.
    """
    if not isinstance(ref, str):
        return ""
    ref = "".join(ch for ch in ref if ch.isprintable()).strip()
    m = re.match(r"^refs/pull/(\d{1,9})/(?:merge|head)$", ref)
    if m:
        return "PR #" + m.group(1)
    if ref.startswith("refs/heads/"):
        ref = ref[len("refs/heads/"):]
    elif ref.startswith("refs/tags/"):
        ref = "tag " + ref[len("refs/tags/"):]
    return ref[:80]


MAX_TEXT_LEN = 200


def _text(value: Any, limit: int = MAX_TEXT_LEN) -> str:
    """Display text from the service: printable characters only, bounded.

    str.isprintable() is False for control characters, zero-width and
    bidirectional-override characters, so a pipeline named with U+202E
    cannot reorder the text the panel or a notification shows.
    """
    if not isinstance(value, str):
        return ""
    return "".join(ch for ch in value if ch.isprintable())[:limit]


def _build_pipeline_list(runs: list[dict], org: str, project: str) -> list[dict]:
    seen: dict[str, list[dict]] = {}
    for run in runs:
        name = run.get("pipeline", {}).get("name") or run.get("definition", {}).get("name") or "Unknown"
        if name not in seen:
            seen[name] = []
        if len(seen[name]) < 2:
            seen[name].append(run)

    running_count = 0
    result = []

    for name, pair in seen.items():
        current  = pair[0]
        previous = pair[1] if len(pair) > 1 else None

        current_state = _run_state(current)
        last_state    = _run_state(previous) if previous else None

        raw_url = ""
        links = current.get("_links", {})
        if isinstance(links, dict) and links.get("web", {}).get("href"):
            raw_url = links["web"]["href"]
        else:
            pipeline_id = (current.get("pipeline") or current.get("definition") or {}).get("id")
            if org and project and pipeline_id:
                raw_url = "{}/{}/_build?definitionId={}".format(org.rstrip("/"), project, pipeline_id)
        url = _validate_azure_url(raw_url)

        start_time   = current.get("startTime")  or current.get("createdDate")  or ""
        finish_time  = current.get("finishTime") or current.get("finishedDate") or ""
        is_running   = (current.get("status") or "").lower() in PIPELINE_RUNNING_STATES
        duration_min = _duration_minutes(start_time, finish_time, is_running)

        current_stage = ""
        if current_state == "running" and running_count < MAX_TIMELINE_RUNS:
            running_count += 1
            run_id = current.get("id")
            if run_id:
                timeline_result, _ = _run([
                    "az", "devops", "invoke",
                    "--org", org,
                    "--area", "build",
                    "--resource", "timeline",
                    "--route-parameters", "project=" + project, "buildId=" + str(run_id),
                    "--api-version", "7.1"
                ])
                timeline = timeline_result[0] if timeline_result else {}
                if isinstance(timeline, dict):
                    records = timeline.get("records") or []
                    running_stages = [
                        r for r in records
                        if (r.get("state") or "").lower() == "inprogress"
                        and (r.get("type") or "").lower() == "stage"
                    ]
                    if running_stages:
                        current_stage = running_stages[0].get("name") or ""
                    else:
                        any_running = [r for r in records if (r.get("state") or "").lower() == "inprogress"]
                        if any_running:
                            current_stage = any_running[0].get("name") or ""

        result.append({
            "name":         _text(name) or "Unknown",
            "status":       current_state,
            "lastStatus":   last_state,
            "url":          url,
            "durationMin":  duration_min,
            "currentStage": _text(current_stage),
            "branch":       _short_branch(current.get("sourceBranch")),
            "runId":        _safe_id(current.get("id")),
        })
    return result


def _build_release_list(releases: list[dict], org: str, project: str) -> list[dict]:
    seen: dict[str, list[dict]] = {}
    for rel in releases:
        name = (rel.get("releaseDefinition") or {}).get("name") or rel.get("name") or "Unknown"
        if name not in seen:
            seen[name] = []
        if len(seen[name]) < 2:
            seen[name].append(rel)

    result = []
    task_budget = [RELEASE_TASK_BUDGET]
    for name, pair in seen.items():
        current  = pair[0]
        previous = pair[1] if len(pair) > 1 else None

        current_state = _release_state(current)
        last_state    = _release_state(previous) if previous else None

        raw_url = ""
        links = current.get("_links") or {}
        if isinstance(links, dict) and links.get("web", {}).get("href"):
            raw_url = links["web"]["href"]
        else:
            release_id = current.get("id")
            if org and project and release_id:
                raw_url = "{}/{}/_releaseProgress?_a=release-pipeline-progress&releaseId={}".format(
                    org.rstrip("/"), project, release_id
                )
        url = _validate_azure_url(raw_url)

        start_time   = current.get("createdOn")  or current.get("createdDate")  or ""
        finish_time  = current.get("modifiedOn") or current.get("finishedDate") or ""
        duration_min = _duration_minutes(start_time, finish_time, current_state == "running")

        result.append({
            "name":        _text(name) or "Unknown",
            "releaseName": _text(current.get("name") or ""),
            "status":      current_state,
            "lastStatus":  last_state,
            "url":         url,
            "durationMin": duration_min,
            "releaseId":   _safe_id(current.get("id")),
            "stages":      release_stages(current, task_budget),
        })
    return result


# ── Job and task detail (shown when a row is expanded) ───────────────────────

MAX_DETAIL_JOBS     = 25    # jobs shown per run
MAX_DETAIL_TASKS    = 40    # tasks shown per job
MAX_DETAIL_STAGES   = 8     # release stages shown
MAX_DETAIL_MESSAGES = 3     # error messages kept per job / task
MAX_DETAIL_MSG_LEN  = 300   # characters kept per message


def _safe_id(value: Any) -> int:
    """A positive integer id, or 0 when the value is anything else."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int) and 0 < value < 10 ** 12:
        return value
    if isinstance(value, str) and value.isdigit() and len(value) <= 12:
        return int(value) or 0
    return 0


def _message(value: Any) -> str:
    """One error message as plain text: printable, single line, bounded."""
    if not isinstance(value, str):
        return ""
    text = "".join(ch if ch.isprintable() else " " for ch in value)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_DETAIL_MSG_LEN]


def _issue_messages(issues: Any, errors_only: bool = True) -> list[str]:
    """Messages of a record's issues. Build issues use "type", release issues "issueType"."""
    out: list[str] = []
    if not isinstance(issues, list):
        return out
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        kind = str(issue.get("type") or issue.get("issueType") or "").lower()
        if errors_only and kind != "error":
            continue
        msg = _message(issue.get("message"))
        if msg and msg not in out:
            out.append(msg)
        if len(out) >= MAX_DETAIL_MESSAGES:
            break
    return out


def _detail_status(state: Any, result: Any) -> str:
    """success | failed | running | pending | cancelled | skipped | unknown."""
    st = str(state or "").lower()
    rs = str(result or "").lower()
    if st == "inprogress":
        return "running"
    if st in ("pending", "notstarted", "queued", "scheduled"):
        return "pending"
    if rs in ("succeeded", "succeededwithissues", "partiallysucceeded"):
        return "success"
    if rs in ("failed", "rejected"):
        return "failed"
    if rs in ("canceled", "cancelled", "abandoned"):
        return "cancelled"
    if rs == "skipped":
        return "skipped"
    return "unknown"


def _seconds(start: Any, finish: Any) -> int:
    """Whole seconds between two ISO timestamps, or -1 when unknown."""
    if not isinstance(start, str) or not isinstance(finish, str) or not start or not finish:
        return -1
    try:
        def _p(s: str) -> datetime:
            return datetime.strptime(s.split(".")[0].rstrip("Z"), "%Y-%m-%dT%H:%M:%S")
        return max(0, int((_p(finish) - _p(start)).total_seconds()))
    except Exception:
        return -1


GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
                    r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _logs_url(base: str, job_id: Any, task_id: Any = None) -> str:
    """Address of one job's (or one task's) logs inside a build's page.

    The identifiers come from the timeline, so each is required to look like
    a GUID before it is put in a URL, and the whole address is validated
    again afterwards.
    """
    if not base or not isinstance(job_id, str) or not GUID_RE.match(job_id):
        return ""
    url = base + "&j=" + job_id
    if task_id is not None:
        if not isinstance(task_id, str) or not GUID_RE.match(task_id):
            return ""
        url += "&t=" + task_id
    return _validate_azure_url(url)


def parse_timeline(timeline: Any, org: str = "", project: str = "",
                   build_id: Any = 0) -> list[dict]:
    """Jobs (and their tasks) of one build, from its timeline.

    The timeline is a flat list of records; a Task's parentId is its Job.
    Every text is cleaned and bounded, and only plain data is returned.
    """
    records = timeline.get("records") if isinstance(timeline, dict) else None
    if not isinstance(records, list):
        return []
    records = [r for r in records if isinstance(r, dict)]
    by_id = {r.get("id"): r for r in records if isinstance(r.get("id"), str)}

    # Base of every link below. Without the three parts there are no links,
    # and the panel simply shows no icon.
    base = ""
    if org and project and isinstance(build_id, int) and not isinstance(build_id, bool) and build_id > 0:
        base = "%s/%s/_build/results?buildId=%d&view=logs" % (
            org.rstrip("/"), quote(project, safe=""), build_id)

    def _order(r: dict) -> int:
        o = r.get("order")
        return o if isinstance(o, int) and not isinstance(o, bool) else 0

    jobs: list[dict] = []
    for rec in sorted((r for r in records if str(r.get("type") or "").lower() == "job"), key=_order):
        if len(jobs) >= MAX_DETAIL_JOBS:
            break
        stage = ""
        node = rec
        for _ in range(3):                      # Job -> Phase -> Stage
            node = by_id.get(node.get("parentId")) or {}
            if str(node.get("type") or "").lower() == "stage":
                stage = _text(node.get("name"), 80)
                break
        tasks: list[dict] = []
        for t in sorted((r for r in records
                         if r.get("parentId") == rec.get("id")
                         and str(r.get("type") or "").lower() == "task"), key=_order):
            if len(tasks) >= MAX_DETAIL_TASKS:
                break
            tasks.append({
                "name":        _text(t.get("name"), 80) or "task",
                "status":      _detail_status(t.get("state"), t.get("result")),
                "durationSec": _seconds(t.get("startTime"), t.get("finishTime")),
                "messages":    _issue_messages(t.get("issues")),
                "url":         _logs_url(base, rec.get("id"), t.get("id")),
            })
        jobs.append({
            "name":        _text(rec.get("name"), 80) or "job",
            "stage":       stage,
            "status":      _detail_status(rec.get("state"), rec.get("result")),
            "durationSec": _seconds(rec.get("startTime"), rec.get("finishTime")),
            "messages":    _issue_messages(rec.get("issues")),
            "tasks":       tasks,
            "url":         _logs_url(base, rec.get("id")),
        })
    return jobs


def _release_status(value: Any) -> str:
    """Status of a release environment or task: same words as _detail_status."""
    v = str(value or "").lower()
    if v in ("succeeded", "partiallysucceeded"):
        return "success"
    if v in ("failed", "rejected"):
        return "failed"
    if v == "inprogress":
        return "running"
    if v in ("notstarted", "queued", "scheduled", "pending"):
        return "pending"
    if v in ("canceled", "cancelled", "cancelling"):
        return "cancelled"
    if v == "skipped":
        return "skipped"
    return "unknown"


# Release detail travels with every refresh, so it is kept small: only what
# needs attention (tasks that did not succeed, in stages that failed or run),
# and a global task budget for all releases of one target.
RELEASE_TASK_BUDGET = 60


def release_stages(release: Any, budget: list[int] | None = None) -> list[dict]:
    """Stages of a release and the tasks of the latest attempt that need attention.

    Read from the release that `az pipelines release show` already returned,
    so no extra request is made. Missing or unexpected parts are skipped.
    `budget` is a one-item list holding the tasks still allowed (shared by
    all the releases of a target).
    """
    envs = release.get("environments") if isinstance(release, dict) else None
    if not isinstance(envs, list):
        return []
    if budget is None:
        budget = [RELEASE_TASK_BUDGET]
    stages: list[dict] = []
    for env in envs:
        if not isinstance(env, dict) or len(stages) >= MAX_DETAIL_STAGES:
            continue
        status = _release_status(env.get("status"))
        tasks: list[dict] = []
        messages: list[str] = []
        steps = [s for s in (env.get("deploySteps") or []) if isinstance(s, dict)]
        if steps and status in ("failed", "running"):
            for phase in (steps[-1].get("releaseDeployPhases") or []):
                if not isinstance(phase, dict):
                    continue
                log = _message(phase.get("errorLog"))
                if log and log not in messages and len(messages) < MAX_DETAIL_MESSAGES:
                    messages.append(log)
                for job in (phase.get("deploymentJobs") or []):
                    if not isinstance(job, dict):
                        continue
                    for t in (job.get("tasks") or []):
                        if not isinstance(t, dict) or budget[0] <= 0 or len(tasks) >= MAX_DETAIL_TASKS:
                            continue
                        t_status = _release_status(t.get("status"))
                        if t_status in ("success", "skipped", "pending"):
                            continue
                        budget[0] -= 1
                        tasks.append({
                            "name":        _text(t.get("name"), 80) or "task",
                            "status":      t_status,
                            "durationSec": _seconds(t.get("startTime"), t.get("finishTime")),
                            "messages":    _issue_messages(t.get("issues"))[:1],
                        })
        stages.append({
            "name":     _text(env.get("name"), 80) or "stage",
            "status":   status,
            "messages": messages,
            "tasks":    tasks,
        })
    return stages


# ── State counting ────────────────────────────────────────────────────────────

def _count_states(items: list[dict], running_states: set, success_states: set, failed_states: set) -> dict[str, int]:
    running = success = failed = 0
    for item in items:
        status    = (item.get("status") or "").lower()
        result    = (item.get("result") or "").lower()
        effective = result if result else status
        if status in running_states:      running += 1
        elif effective in success_states: success += 1
        elif effective in failed_states:  failed  += 1
    return {"running": running, "success": success, "failed": failed}


def _derive_status(pipelines: dict, deployments: dict, has_errors: bool, has_data: bool) -> str:
    if pipelines["failed"] > 0 or deployments["failed"] > 0:
        return "warning"
    if has_errors and not has_data:
        return "offline"
    if has_data:
        return "healthy"
    return "unknown"


# ── Aggregation ───────────────────────────────────────────────────────────────

def aggregate(targets: list[dict[str, Any]]) -> dict[str, Any]:
    def _sum(key: str, subkey: str) -> int:
        return sum(t[key][subkey] for t in targets if key in t)

    total_pipelines   = {k: _sum("pipelines", k)   for k in ("running", "success", "failed")}
    total_deployments = {k: _sum("deployments", k) for k in ("running", "success", "failed")}

    statuses = [t["status"] for t in targets]
    if "warning" in statuses or "critical" in statuses: overall = "warning"
    elif "offline" in statuses:                          overall = "warning"
    elif all(s == "healthy" for s in statuses):          overall = "healthy"
    elif all(s == "unknown" for s in statuses):          overall = "unknown"
    else:                                                overall = "healthy"

    return {
        "provider":    PROVIDER,
        "status":      overall,
        "pipelines":   total_pipelines,
        "deployments": total_deployments,
        "targets":     targets,
    }


# ── Output — bounded to MAX_OUTPUT_BYTES ─────────────────────────────────────

def emit(payload: dict) -> None:
    output = json.dumps(payload)
    if len(output.encode()) > MAX_OUTPUT_BYTES:
        emit_error("Output exceeded size limit — reduce number of targets or pipelines")
        return
    print(output)


def emit_error(error: str, status: str = "offline",
                error_code: str | None = None, dependency: str | None = None,
                notice: dict | None = None) -> None:
    payload = {"provider": PROVIDER, "status": status, "error": error}
    if error_code:
        payload["errorCode"] = error_code
    if dependency:
        payload["dependency"] = dependency
    if notice:
        payload["notice"] = notice
    print(json.dumps(payload))


# ── Notices (fixed text; see provider_notice.py) ──────────────────────────────

def _notice_az_missing() -> dict:
    return make_notice(
        "setup", "Azure CLI is not installed",
        "Azure DevOps needs the Azure CLI (package: azure-cli) and its azure-devops extension. "
        "Install the package with your package manager, then:",
        [("1. Add the extension", "az extension add --name azure-devops"),
         ("2. Log in", "az login")],
        "The panel checks again on the next refresh.")


def _notice_extension_missing() -> dict:
    return make_notice(
        "setup", "Azure DevOps extension is not installed",
        "The Azure CLI is installed, but it needs the azure-devops extension to read your pipelines.",
        [("Add the extension", "az extension add --name azure-devops")],
        "The panel checks again on the next refresh.")


def _notice_not_logged_in() -> dict:
    return make_notice(
        "setup", "Not signed in to Azure DevOps",
        "Azure DevOps accepts any sign-in that works at dev.azure.com; an Azure subscription is not needed. "
        "Pick one:",
        [("Sign in with your Microsoft account", "az login --allow-no-subscriptions"),
         ("Several tenants, or error AADSTS50076 (MFA)", "az login --allow-no-subscriptions --tenant TENANT_ID"),
         ("Or sign in with a personal access token", "az devops login --organization https://dev.azure.com/YOUR_ORG"),
         ("No browser on this machine?", "az login --allow-no-subscriptions --use-device-code")],
        "The panel checks again on the next refresh.")


def _notice_for_check(error_code: str | None, err: str) -> dict | None:
    """Pick the notice for a failed dependency/login check (None = plain error)."""
    if error_code == "missing_dependency":
        return _notice_az_missing()
    if err.startswith("az devops extension not installed"):
        return _notice_extension_missing()
    if err == MSG_NOT_SIGNED_IN:
        return _notice_not_logged_in()
    return None


def _notice_no_targets() -> dict:
    return make_notice(
        "empty", "No targets configured yet",
        "Add the organization and project you want to watch under azureDevOps.targets in config.json:",
        [("", '"targets": [{ "organization": "https://dev.azure.com/YOUR-ORG", "project": "YOUR-PROJECT" }]')],
        "Open config.json in terminal")


# ── Argument parsing ──────────────────────────────────────────────────────────

class TargetAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if len(values) != 2:
            parser.error("--target requires exactly 2 arguments: ORG PROJECT")
        targets = getattr(namespace, self.dest, None) or []
        targets.append({"org": values[0], "project": values[1]})
        setattr(namespace, self.dest, targets)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Azure DevOps status")
    parser.add_argument("--mock",   action="store_true")
    parser.add_argument("--mock-error", choices=["missing-dependency", "generic"], default=None,
                        help="Dev aid, only with --mock: emit a synthetic error instead of "
                             "the mock fixture, to test the panel's error UI without touching "
                             "the real az CLI")
    parser.add_argument("--top",    type=int, default=50,
                        help=f"Max items per query (hard-capped at {MAX_TOP})")
    parser.add_argument("--target", nargs=2, metavar=("ORG", "PROJECT"),
                        action=TargetAction, dest="targets")
    args = parser.parse_args()

    if args.mock:
        if args.mock_error == "missing-dependency":
            emit_error("az CLI not found — install azure-cli",
                       error_code="missing_dependency", dependency="azure-cli",
                       notice=_notice_az_missing())
            return 0
        if args.mock_error == "generic":
            emit_error(MSG_NOT_SIGNED_IN, notice=_notice_not_logged_in())
            return 0
        try:
            emit(json.loads(MOCK_FILE.read_text()))
        except Exception as exc:
            emit_error(f"Failed to load mock file: {exc}")
        return 0

    for check in (check_az, check_az_devops):
        err, error_code, dependency = check()
        if err:
            emit_error(err, error_code=error_code, dependency=dependency,
                       notice=_notice_for_check(error_code, err))
            return 1

    targets = args.targets or []
    if not targets:
        emit_error("No targets configured.", error_code="not_configured",
                   notice=_notice_no_targets())
        return 1

    if len(targets) > MAX_TARGETS:
        emit_error(f"Too many targets configured ({len(targets)}) — max is {MAX_TARGETS}")
        return 1

    valid_targets = []
    for t in targets:
        org     = t["org"]
        project = t["project"]
        if not _validate_org(org):
            emit_error(f"Invalid organization URL (must be HTTPS Azure DevOps, max {MAX_ARG_LEN} chars)")
            return 1
        if not _validate_project(project):
            emit_error("Invalid project name (alphanumeric/dash/dot/space, max 64 chars)")
            return 1
        valid_targets.append(t)

    top = min(args.top, MAX_TOP)
    results = [fetch_target(t["org"], t["project"], top) for t in valid_targets]
    # Every query of every target failed because nobody is signed in: say how to sign in
    # instead of showing the raw errors.
    warnings = [w for r in results for w in r.get("warnings", [])]
    if warnings and all(_is_not_signed_in(w) for w in warnings) \
            and not any(r.get("pipelineList") or r.get("releaseList") for r in results):
        emit_error(MSG_NOT_SIGNED_IN, notice=_notice_not_logged_in())
        return 1
    emit(aggregate(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
