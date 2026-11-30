"""App version shown in the sidebar: the number in the VERSION file plus the running git commit.

Bump VERSION by hand for a release (MAJOR.MINOR.PATCH). The commit is read straight from .git
(the server's Docker image has no git program), so the label always shows which commit is live,
for example "v1.0.0 · 607dcac".
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHORT_SHA = 7


def read_version(root: Path = ROOT) -> str:
    """The version in ROOT/VERSION, or "dev" when the file is missing or empty."""
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


def git_commit(root: Path = ROOT) -> str | None:
    """Full SHA of the checked-out commit, read from .git without the git program; None if unknown."""
    git = root / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head or None                  # detached HEAD holds the SHA itself
        ref = head[5:]
        loose = git / ref
        if loose.is_file():
            return loose.read_text(encoding="utf-8").strip() or None
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            sha, _, name = line.partition(" ")
            if name == ref:
                return sha
    except OSError:
        pass
    return None


def version_label(root: Path = ROOT) -> str:
    """"v1.0.0 · 607dcac", or just "v1.0.0" when the commit cannot be read."""
    sha = git_commit(root)
    version = read_version(root)
    label = version if version == "dev" else f"v{version}"
    return f"{label} · {sha[:SHORT_SHA]}" if sha else label


@lru_cache(maxsize=1)
def running_version() -> str:
    """version_label() of this process, read once: a deploy restarts the app."""
    return version_label()
