"""Every commit this repository adds is Samuel Mendez's, author and committer.

Setting --author alone leaves the committer as whatever the clone's git config
says, and GitHub then shows "authored and <someone> committed". This test
catches that before a pull request does, and it also catches an assistant
trailer (Co-Authored-By, Generated with, a session link) left in a message.

It only looks at commits that are NOT yet in the published history -- whatever
`origin/main` points at, falling back to `main` -- so the published commits are
never a reason to fail: rewriting them would break the marketplace listing.
A commit merged through GitHub's own button is committed by GitHub (web-flow),
which is the platform signing its own merge, not an attribution to hide.
Outside a git checkout (an installed plugin folder has no .git) it skips.
"""
import re
import subprocess
from support import *

OWNER = "Samuel Mendez"
# GitHub signs the merge commits made with its own button.
PLATFORM = ("GitHub", "web-flow")
# Anything that names the assistant, in a name, an address or a trailer.
FORBIDDEN = re.compile(r"claude|anthropic\.com|co-authored-by|generated with", re.I)


def git(*args):
    p = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


rc, _, _ = git("rev-parse", "--git-dir")
if rc != 0:
    print("SKIP not a git checkout, nothing to audit")
    finish()

# What is on the remote's main is published; everything after it is ours.
rc, _, _ = git("rev-parse", "--verify", "--quiet", "origin/main")
base = "origin/main" if rc == 0 else "main"
rc, head, _ = git("rev-parse", "HEAD")
rc, listing, err = git("log", "--format=%H%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%B%x1e",
                       "%s..HEAD" % base)
check("the commits added since %s can be read" % base, rc == 0, err)

commits = [c for c in listing.split("\x1e") if c.strip()]
if not commits:
    print("SKIP nothing new since %s" % base)
    finish()

for entry in commits:
    sha, an, ae, cn, ce, body = (entry.strip().split("\x1f") + [""] * 6)[:6]
    short = sha[:9]
    subject = body.strip().splitlines()[0][:52] if body.strip() else "(no subject)"
    check("%s is authored by the owner (%s)" % (short, subject), an == OWNER, an)
    check("%s is committed by the owner too, not only authored" % short,
          cn == OWNER or cn in PLATFORM, cn)
    check("%s has no assistant name in its author or committer" % short,
          not FORBIDDEN.search(ae) and not FORBIDDEN.search(ce), ae + " / " + ce)
    offenders = [ln.strip() for ln in body.splitlines() if FORBIDDEN.search(ln)]
    check("%s has no assistant trailer in its message" % short, not offenders, offenders[:2])

finish()
