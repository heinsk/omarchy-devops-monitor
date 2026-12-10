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


def ensure_config() -> Path:
    """Return the person's config.json, copying the plugin's across once.

    Raises ConfigPathError if there is no usable file and none can be made;
    the caller decides whether to fall back to reading the bundled copy or to
    refuse to write.
    """
    target = config_path()
    if _is_regular_file(target):
        return target

    folder = target.parent
    try:
        os.makedirs(str(folder), mode=0o700, exist_ok=True)
        if os.path.islink(str(folder)) or not os.path.isdir(str(folder)):
            raise ConfigPathError(f"{folder} is not a directory")

        st = os.stat(str(BUNDLED_PATH))
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_CONFIG_BYTES:
            raise ConfigPathError("the plugin's own config.json is not usable")
        data = BUNDLED_PATH.read_bytes()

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
        raise ConfigPathError(f"{target} could not be created ({e.strerror or 'error'})")
    return target


def main() -> int:
    try:
        print(ensure_config())
    except ConfigPathError:
        print(config_path())               # where it would be, had it worked
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
