"""App version shown on the login page and in the sidebar, from the VERSION file.

Bump VERSION by hand for a release (MAJOR.MINOR.PATCH).
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read_version(root: Path = ROOT) -> str:
    """The version in ROOT/VERSION, or "dev" when the file is missing or empty."""
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


def version_label(root: Path = ROOT) -> str:
    """"v1.0.0", or "dev" when there is no VERSION file."""
    version = read_version(root)
    return version if version == "dev" else f"v{version}"
