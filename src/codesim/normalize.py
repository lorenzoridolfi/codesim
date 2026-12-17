"""Turn language classifications into comparable trees and encoder input."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from codesim.languages.base import language_for
from codesim.units import Node, Parsed, Span, Syntax, Unit


class Normalizer:
    """Track spelling and source edits for one unit.

    Attributes:
        source: Original file bytes.
        names: Local placeholders in first occurrence order.
        edits: Byte range substitutions for the encoder.
        omit: Method ranges removed from the residual class body.
    """

    def __init__(self, source: bytes, omit: frozenset[tuple[int, int]] = frozenset()) -> None:
        """Start an independent numbering sequence for a definition.

        Args:
            source: Bytes of the parsed file.
            omit: Subtrees already assigned to separate members.
        """
        self.source = source
        self.names: dict[str | int, str] = {}
        self.edits: list[tuple[int, int, bytes]] = []
        self.omit = omit

    def _local(self, part: Syntax) -> tuple[str, str]:
        """Number a local and schedule its single replacement in encoder text.

        Args:
            part: Local occurrence, possibly sharing a span with a public key.

        Returns:
            Placeholder and original name for weighted comparison.
        """
        start, end = part.span
        spelling = self.source[start:end].decode()
        key = spelling if part.binding is None else part.binding
        value = self.names.setdefault(key, f"$v{len(self.names)}")
        replacement = f"{spelling}: {value}" if part.shorthand else value
        self.edits.append((start, end, replacement.encode()))
        return value, spelling

    def tree(self, part: Syntax) -> Node:
        """Visit children in source order and retain their positions.

        Args:
            part: Fragment classified by the language adapter.

        Returns:
            Normalized node containing the children retained for comparison.
        """
        start, end = part.span
        kind = part.kind
        value = spelling = ""
        context = part.call or self.source[start:min(end, start + 100)].decode(errors="replace").split("\n")[0]
        if part.role == "local":
            kind = "local"
            value, spelling = self._local(part)
        elif part.role == "external":
            kind = "external"
            value = self.source[start:end].decode()
        elif part.role == "declaration":
            kind = "declaration"
        elif part.role != "plain":
            kind, value = "literal", "$" + part.role
        children = []
        for child in part.children:
            if child.role == "drop" or child.span in self.omit:
                self.edits.append((*child.span, b""))
            else:
                children.append(self.tree(child))
        return Node(kind, part.lines, tuple(children), value, spelling, context)

    def text(self, root: Syntax) -> str:
        """Apply byte range edits while preserving intervening text.

        Args:
            root: Definition whose substitutions were collected by tree.

        Returns:
            Unit source prepared for tokenization.
        """
        position, end = root.span
        pieces: list[bytes] = []
        for start, stop, replacement in self.edits:
            pieces.extend((self.source[position:start], replacement))
            position = stop
        return b"".join([*pieces, self.source[position:end]]).decode()


@dataclass(slots=True)
class AnalysisTimings:
    """Accumulate file analysis times for a scan or explicit comparison.

    Attributes:
        parsing: Seconds spent parsing, extracting and classifying definitions.
        normalization: Seconds spent preparing trees, text and class members.
    """

    parsing: float = 0.0
    normalization: float = 0.0


def analyze(
    root: Path, path: Path, timings: AnalysisTimings | None = None, *, source: bytes | None = None
) -> tuple[list[Unit], int | None]:
    """Extract normalized units for any command.

    Args:
        root: Directory to read from.
        path: Relative file identity.
        timings: Optional counters shared by all files in this invocation.
        source: File bytes already read for explicit position lookups.

    Returns:
        Normalized units or the first syntax error line.

    Raises:
        ValueError: No adapter recognizes the file.
    """
    language = language_for(path)
    if language is None:
        raise ValueError(f"Unsupported language: {path}")
    if source is None:
        source = (root / path).read_bytes()
    start = perf_counter()
    parsed = language.parse(path, source)
    parsed_at = perf_counter()
    units = _normalize(path, parsed, language.family)
    if timings:
        timings.parsing += parsed_at - start
        timings.normalization += perf_counter() - parsed_at
    return units, parsed.error


def _normalize(path: Path, parsed: Parsed, family: str) -> list[Unit]:
    """Build independent trees and associate direct methods with their classes.

    Args:
        path: Relative file identity.
        parsed: Definitions and source positions from the language adapter.
        family: Search corpus assigned by the adapter.

    Returns:
        Units in definition order, including each class's residual body.
    """
    units = []
    methods: dict[Span, list[Unit]] = {}
    starts = Counter(d.start for d in parsed.definitions)
    first_end: dict[int, int] = {}
    for definition in parsed.definitions:
        normalizer = Normalizer(parsed.source)
        tree = normalizer.tree(definition.root)
        offset = definition.offset
        line_start = parsed.source.rfind(b"\n", 0, offset) + 1
        column = len(parsed.source[line_start:offset].decode()) + 1
        unit = Unit(
            path.as_posix(), definition.start, tree.lines[1], definition.kind,
            definition.name, tree, sum(1 for _ in tree.walk()),
            normalizer.text(definition.root), family, definition.root.span, column,
            definition.ancestors,
        )
        units.append(unit)
        first_end[unit.end] = min(first_end.get(unit.end, unit.span[1]), unit.span[1])
        if unit.kind == "method" and not definition.field:
            methods.setdefault(unit.ancestors[-1], []).append(unit)
    for unit, definition in zip(units, parsed.definitions, strict=True):
        unit.show_column = starts[unit.start] > 1 or first_end.get(unit.start, unit.span[1]) <= unit.span[0]
        if unit.kind == "class":
            unit.members = tuple(methods.get(unit.span, []))
            omit = frozenset(member.span for member in unit.members)
            unit.body = Normalizer(parsed.source, omit).tree(definition.root)
    return units
