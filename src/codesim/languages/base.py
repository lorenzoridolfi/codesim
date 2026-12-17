"""Select a language for discovery, direct comparison and calibration."""

from pathlib import Path
from typing import Protocol

from codesim.languages.javascript import JavaScript
from codesim.languages.python import Python
from codesim.languages.typescript import TypeScript
from codesim.units import Parsed


class Language(Protocol):
    """Extract units with resolved scopes, literal categories and positions."""

    name: str
    family: str

    def accepts(self, path: Path) -> bool:
        """Check whether the adapter recognizes a file.

        Args:
            path: Candidate file path.

        Returns:
            True if this adapter supports the file.
        """
        ...

    def parse(self, path: Path, source: bytes) -> Parsed:
        """Parse a file without exposing the grammar.

        Args:
            path: Path used to qualify definitions.
            source: Original file bytes.

        Returns:
            Classified definitions or the first invalid line.
        """
        ...


LANGUAGES: tuple[Language, ...] = (Python(), JavaScript(), TypeScript())


def language_for(path: Path) -> Language | None:
    """Select a language for the file.

    Args:
        path: Discovered or explicitly selected file.

    Returns:
        Matching adapter or None for unsupported files.
    """
    return next((lang for lang in LANGUAGES if lang.accepts(path)), None)
