"""Persist corpus-independent data outside the analyzed directories."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _outside(path: Path, protected: set[Path]) -> Path:
    """Check the effective destination after resolving symbolic links.

    Args:
        path: Proposed cache location.
        protected: Trees where writes are forbidden.

    Returns:
        Resolved external path.

    Raises:
        ValueError: The destination lies inside a protected tree.
    """
    resolved = path.expanduser().resolve()
    if any(resolved.is_relative_to(root.resolve()) for root in protected):
        raise ValueError(f"cache_dir inside protected directory: {resolved}")
    return resolved


class Cache:
    """Share content-based entries between searches in the main process.

    Attributes:
        db: Connection owned by the current scan.
        directory: External root for persistent data.
        protected: Directories excluded from model writes.
    """

    def __init__(self, db: sqlite3.Connection, directory: Path, protected: set[Path]) -> None:
        """Prepare keyed storage.

        Args:
            db: Open SQLite connection.
            directory: Verified cache location.
            protected: Read-only directory roots.
        """
        self.db = db
        self.directory = directory
        self.protected = protected
        db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, data TEXT NOT NULL)")

    def read(self, key: str) -> str | None:
        """Look up a serialized vector.

        Args:
            key: Content and parameter identity.

        Returns:
            Stored JSON or None on a cache miss.
        """
        row = self.db.execute("SELECT data FROM vectors WHERE key = ?", (key,)).fetchone()
        return str(row[0]) if row else None

    def write(self, key: str, data: object) -> None:
        """Store a vector before measurement.

        Args:
            key: Content and parameter identity.
            data: JSON-compatible vector representation.
        """
        self.db.execute(
            "INSERT OR REPLACE INTO vectors VALUES (?, ?)", (key, json.dumps(data))
        )

    @property
    def model_path(self) -> Path:
        """Verified external destination for tokenizer and model resources."""
        return _outside(self.directory / "models", self.protected)


@contextmanager
def open_cache(path: Path, roots: set[Path]) -> Iterator[Cache]:
    """Restrict writes to external storage and close it after the search.

    Args:
        path: Configured cache location.
        roots: Analyzed directories to protect along with the working directory.

    Yields:
        A cache shared by the active searches.

    Raises:
        ValueError: The destination lies inside a protected directory.
    """
    protected = roots | {Path.cwd()}
    directory = _outside(path, protected)
    database = _outside(directory / "vectors.sqlite3", protected)
    directory.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    try:
        with connection:
            yield Cache(connection, directory, protected)
    finally:
        connection.close()
