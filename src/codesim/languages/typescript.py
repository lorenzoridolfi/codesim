"""Select TypeScript and TSX implementations for Oxc."""

from pathlib import Path

from codesim.languages.ecmascript import ECMAScript


class TypeScript(ECMAScript):
    """Recognize TypeScript modules that can contain executable code."""

    name = "typescript"
    extensions = (".ts", ".mts", ".cts", ".tsx")

    def accepts(self, path: Path) -> bool:
        """Exclude declaration files before selecting the final extension.

        Args:
            path: Candidate file.

        Returns:
            Whether the file can contain TypeScript implementations.
        """
        return not path.name.endswith((".d.ts", ".d.mts", ".d.cts")) and super().accepts(path)
