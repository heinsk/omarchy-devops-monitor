#!/usr/bin/python3
"""
scripts/config_path.py
Where this plugin's config.json lives, and the one-time copy out of the
plugin folder.

Omarchy watches its whole plugins directory with inotify and reloads every
plugin on any write inside it, so a file the panel writes cannot live there:
toggling a provider would tear the shell's plugins down and build them again.
The file the person edits therefore lives in their own config directory,

    $XDG_CONFIG_HOME/io.github.heinsk.devops-monitor/config.json
    (default ~/.config/...)

and the copy that ships with the plugin is only the starting point. Only an
absolute $XDG_CONFIG_HOME is honoured, as elsewhere in this plugin.

There is no separate migration step: the file that shipped and the file the
person edited before this moved are the same one, so copying it across covers
both a plugin that was already configured and one just installed. It happens
once, because the copy is published with a hard link, which fails if the
destination exists: a later plugin update that rewrites the bundled file
cannot undo the person's settings.

The folder is checked on every call: it must be owned by the person and not
writable by anyone else (a real folder left too open is closed to 0700; a
symlinked one, as Stow or chezmoi leave, is followed but refused if open).

Run with no arguments it prints the path, which is how the panel knows what to
show and what to open.
"""
from __future__ import annotations
import os
import stat
import tempfile
from pathlib import Path

APP_ID = "io.github.heinsk.devops-monitor"
MAX_CONFIG_BYTES = 256 * 1024  # 256 KB, as in read_config.py

# The copy that ships with the plugin: the starting point.
BUNDLED_PATH = Path(__file__).resolve().parent.parent / "config.json"


class ConfigPathError(Exception):
    pass


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "")
    if not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / APP_ID / "config.json"


def _is_regular_file(path: Path) -> bool:
    """True for a real file; a symlink is not one, whatever it points at."""
    try:
        return stat.S_ISREG(os.lstat(str(path)).st_mode)
    except OSError:
        return False


def _check_folder(folder: Path) -> None:
    """The folder must be ours and closed to other users, as state_store.py
    requires of its own: whoever can write here decides which organisation,
    clusters and repositories the plugin queries."""
    st = os.stat(str(folder))               # follows a symlink (Stow, chezmoi)
    if not stat.S_ISDIR(st.st_mode):
        raise ConfigPathError(f"{folder} is not a directory")
    if st.st_uid != os.geteuid():
        raise ConfigPathError(f"{folder} is not owned by you")
    if st.st_mode & 0o022:
        if os.path.islink(str(folder)):     # the real folder is not ours to chmod
            raise ConfigPathError(f"{folder} can be written by other users")
        os.chmod(str(folder), 0o700)        # our own folder left too open: close it


def _read_bundled() -> bytes:
    """The plugin's shipped config.json, read through one descriptor so what
    is checked is what is read (a path checked and then opened can be swapped
    for a FIFO in between, and the read would block)."""
    fd = os.open(str(BUNDLED_PATH), os.O_RDONLY | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_CONFIG_BYTES:
            raise ConfigPathError("the plugin's own config.json is not usable")
        data = os.read(fd, MAX_CONFIG_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_CONFIG_BYTES:
        raise ConfigPathError("the plugin's own config.json is too large")
    return data


def ensure_config() -> Path:
    """Return the person's config.json, copying the plugin's across once.

    Raises ConfigPathError if there is no usable file and none can be made;
    the caller decides whether to fall back to reading the bundled copy or to
    refuse to write.
    """
    target = config_path()
    folder = target.parent
    try:
        os.makedirs(str(folder), mode=0o700, exist_ok=True)
        _check_folder(folder)
        if _is_regular_file(target):
            return target

        data = _read_bundled()

        # Written whole to a private (0600) temporary file, then linked into
        # place: the real name never holds half a config, and the link fails
        # if another process got there first.
        fd, tmp = tempfile.mkstemp(dir=str(folder), prefix=".config.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.link(tmp, str(target))
        except FileExistsError:
            pass                            # keep the file that is already there
        finally:
            os.unlink(tmp)
    except OSError as e:
        raise ConfigPathError(f"{target} could not be set up ({e.strerror or 'error'})")
    return target


def main() -> int:
    """Print the config path. The exit code says whether the location passed
    every check: the panel shows the path either way (so the person can see
    where the file should be) but only watches it when the code is 0."""
    try:
        print(ensure_config())
    except ConfigPathError:
        print(config_path())               # where it would be, had it worked
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
