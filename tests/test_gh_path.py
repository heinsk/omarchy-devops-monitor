"""The gh executable receives the person's GitHub tokens, so nobody else may be able to replace it."""
import os
import stat
import tempfile
from pathlib import Path
from support import *          # also puts scripts/ on sys.path

import github_actions as gh

root = Path(tempfile.mkdtemp(prefix="gh-path-"))


def make(name, file_mode=0o755, dir_mode=0o700, parent_mode=0o700):
    parent = root / (name + "-parent")
    folder = parent / "bin"
    folder.mkdir(parents=True)
    exe = folder / "gh"
    exe.write_text("#!/bin/sh\nexit 0\n")
    os.chmod(exe, file_mode)
    os.chmod(folder, dir_mode)
    os.chmod(parent, parent_mode)
    return str(exe)


def usable(path):
    return gh._usable_gh(path) is not None


try:
    ok = make("ok", dir_mode=0o755, parent_mode=0o755)
    check("an executable you own, in folders only you can change, is accepted", usable(ok))
    check("the resolved path is returned", gh._usable_gh(ok) == os.path.realpath(ok))

    check("a file writable by its group is refused", not usable(make("fg", file_mode=0o775)))
    check("a file writable by others is refused", not usable(make("fo", file_mode=0o757)))
    check("a file writable by group only is refused", not usable(make("fg2", file_mode=0o720)))
    check("a folder writable by its group is refused", not usable(make("dg", dir_mode=0o775)))
    check("a folder writable by others is refused", not usable(make("do", dir_mode=0o757)))
    check("a folder above it writable by its group is refused", not usable(make("pg", parent_mode=0o775)))
    check("a folder above it writable by others is refused", not usable(make("po", parent_mode=0o757)))
    check("a sticky shared folder is the one exception",
          usable(make("st", dir_mode=0o1777, parent_mode=0o755)))

    # A link to an unsafe file is judged by where it really points.
    unsafe = make("lnk", file_mode=0o775)
    link = root / "link-to-gh"
    link.symlink_to(unsafe)
    check("a symlink to a group-writable file is refused", not usable(str(link)))
    safe_link = root / "link-to-ok"
    safe_link.symlink_to(ok)
    check("a symlink to a safe file is accepted", usable(str(safe_link)))

    check("a relative path is refused", not usable("gh"))
    check("a missing file is refused", not usable(str(root / "missing" / "gh")))
    check("a folder is not an executable", not usable(str(root)))
    noexec = make("nx", file_mode=0o644)
    check("a file that is not executable is refused", not usable(noexec))
finally:
    for p in sorted(root.rglob("*"), reverse=True):
        try:
            os.chmod(p, 0o700)
        except OSError:
            pass
    import shutil
    shutil.rmtree(root, ignore_errors=True)

finish()
