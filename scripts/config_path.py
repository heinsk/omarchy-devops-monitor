#!/usr/bin/python3
"""
scripts/config_path.py
Where this plugin's config.json lives, and the one-time move out of the
plugin folder.

Omarchy watches its whole plugins directory with inotify (close_write,
create, delete, move) and reloads every plugin on any write inside it, so a
file the panel writes cannot live there: toggling a provider would tear the
shell's plugins down and build them again. The file the person edits
therefore lives in their own config directory,

    $XDG_CONFIG_HOME/io.github.heinsk.devops-monitor/config.json
    (default ~/.config/...)

and the copy that ships with the plugin is only the starting point. Only an
absolute $XDG_CONFIG_HOME is honoured, as elsewhere in this plugin.

The move needs no migration step of its own: the file that shipped and the
file the person edited are the same one, so copying it across covers both the
plugin that was already configured and the one just installed. It happens at
most once, because the destination is created with O_EXCL -- two copies
racing cannot overwrite each other, and a later plugin update that rewrites
the bundled file cannot undo the person's settings.
"""
from __future__ import annotations
import errno
import os
import stat
from pathlib import Path

APP_ID = "io.github.heinsk.devops-monitor"
FILE_NAME = "config.json"
MAX_CONFIG_BYTES = 256 * 1024  # 256 KB, as in read_config.py

# The copy that ships with the plugin: the starting point, and the file the
# person edited before this moved.
BUNDLED_PATH = Path(__file__).resolve().parent.parent / FILE_NAME


class ConfigPathError(Exception):
    pass


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "")
    if not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / APP_ID


def config_path() -> Path:
    return config_dir() / FILE_NAME


def _is_regular_file(path: Path) -> bool:
    """True for a real file; a symlink is not one, whatever it points at."""
    try:
        return stat.S_ISREG(os.lstat(str(path)).st_mode)
    except OSError:
        return False


def _make_dir() -> None:
    """Create the config directory, private to the person (0700)."""
    folder = config_dir()
    try:
        os.makedirs(str(folder), mode=0o700, exist_ok=True)
    except OSError as e:
        raise ConfigPathError(
            f"{folder} could not be created ({e.strerror or 'error'})")
    try:
        st = os.lstat(str(folder))
    except OSError as e:
        raise ConfigPathError(
            f"{folder} could not be inspected ({e.strerror or 'error'})")
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise ConfigPathError(f"{folder} is not a directory")


def _read_bundled() -> bytes:
    try:
        fd = os.open(str(BUNDLED_PATH), os.O_RDONLY | os.O_NONBLOCK)
    except OSError as e:
        raise ConfigPathError(
            f"the plugin's own config.json could not be read "
            f"({e.strerror or 'error'})")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_CONFIG_BYTES:
            raise ConfigPathError("the plugin's own config.json is not usable")
        data = os.read(fd, MAX_CONFIG_BYTES + 1)
        if len(data) > MAX_CONFIG_BYTES:
            raise ConfigPathError("the plugin's own config.json is too large")
        return data
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def ensure_config() -> Path:
    """Return the person's config.json, copying the plugin's across once.

    Raises ConfigPathError if there is no usable file and none can be made;
    the caller decides whether to fall back to reading the bundled copy or to
    refuse to write.
    """
    target = config_path()
    if _is_regular_file(target):
        return target

    _make_dir()
    data = _read_bundled()

    # O_EXCL: the first process to get here writes it, any other finds it
    # already there. The file is the person's own, so 0600.
    try:
        fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return target                      # somebody else just made it
    except OSError as e:
        raise ConfigPathError(
            f"{target} could not be created ({e.strerror or 'error'})")
    try:
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
    except OSError as e:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(str(target))         # never leave half a config behind
        except OSError:
            pass
        raise ConfigPathError(
            f"{target} could not be written ({e.strerror or 'error'})")
    else:
        try:
            os.close(fd)
        except OSError:
            pass
    return target


def main() -> int:
    """Print the path the panel should name when it offers to open the file."""
    try:
        print(ensure_config())
    except ConfigPathError:
        print(config_path())               # where it would be, had it worked
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
