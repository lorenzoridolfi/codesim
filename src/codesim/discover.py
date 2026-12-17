"""Discover files under a root while respecting Git and local exclusions."""

import os
import subprocess
from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path

from codesim.languages.base import language_for

SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist"}


def _raise(error: OSError) -> None:
    """Propagate errors otherwise discarded by directory traversal.

    Args:
        error: Original directory access failure.

    Raises:
        OSError: The original failure including the affected path.
    """
    raise error


def _git_files(root: Path) -> Iterator[Path]:
    """Read Git's tracked and nonignored paths below the scan root.

    Args:
        root: Directory inside a working tree.

    Yields:
        Relative paths including names containing whitespace.

    Raises:
        OSError: Git could not list the files.
    """
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root, capture_output=True, check=False,
    )
    if result.returncode:
        raise OSError(f"{root}: git ls-files: {os.fsdecode(result.stderr)}")
    for encoded in result.stdout.split(b"\0"):
        if encoded:
            yield Path(os.fsdecode(encoded))


def _files(root: Path) -> Iterator[Path]:
    """Restrict Git or directory traversal to the selected subtree.

    Args:
        root: Absolute scan directory.

    Yields:
        Relative paths before additional exclusions.

    Raises:
        ValueError: The root is unavailable.
        OSError: Git or directory traversal failed.
    """
    if not root.is_dir():
        raise ValueError(f"Directory unavailable: {root}")
    if any((base / ".git").exists() for base in (root, *root.parents)):
        yield from _git_files(root)
        return
    for base, dirs, names in root.walk(on_error=_raise):
        dirs[:] = [name for name in dirs if name not in SKIP]
        for name in names:
            yield (base / name).relative_to(root)


def discover(root: Path, exclude: list[str], language: str = "all") -> list[Path]:
    """Filter recognized files by language and relative glob patterns.

    Args:
        root: Directory passed to scan.
        exclude: Exclusion patterns relative to the root.
        language: Adapter name or all supported languages.

    Returns:
        Unique supported files in sorted order.
    """
    return sorted({
        path for path in _files(root.resolve())
        if (adapter := language_for(path)) and language in ("all", adapter.name)
        and not any(fnmatchcase(path.as_posix(), pat) for pat in exclude)
    })
