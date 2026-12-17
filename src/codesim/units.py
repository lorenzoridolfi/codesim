"""Share source positions, classifications and trees across languages and workers."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

type Kind = Literal["function", "method", "class"]
type Lines = tuple[int, int]
type Key = tuple[str, int, str]
type Role = Literal[
    "plain", "drop", "declaration", "local", "external", "str", "num", "bool", "none", "fstr"
]


@dataclass(slots=True)
class Syntax:
    """Represent a source fragment classified by a language adapter.

    Attributes:
        kind: Original grammar label.
        lines: Inclusive source line range.
        span: Half-open byte range.
        role: Classification that determines how to normalize this node.
        children: Child fragments in source order.
        call: Full call target containing this occurrence, when applicable.
    """

    kind: str
    lines: Lines
    span: tuple[int, int]
    role: Role
    children: tuple[Syntax, ...]
    call: str = ""


@dataclass(slots=True)
class Definition:
    """Describe a definition before normalization.

    Attributes:
        kind: Category used to select comparable definitions.
        name: Qualified name in the module.
        start: Declaration line after any decorators.
        ancestors: Enclosing declaration lines, outermost first.
        root: Classified syntax tree including decorators.
    """

    kind: Kind
    name: str
    start: int
    ancestors: tuple[int, ...]
    root: Syntax


@dataclass(slots=True)
class Parsed:
    """Keep the result of parsing a file independent of its grammar.

    Attributes:
        source: Original bytes used to apply text replacements.
        definitions: Definitions in source order.
        error: First invalid line, or None for a valid file.
    """

    source: bytes
    definitions: list[Definition]
    error: int | None = None


@dataclass(slots=True, eq=False)
class Node:
    """Identify an individual occurrence in an ordered tree edit mapping.

    Attributes:
        kind: Comparable node type.
        lines: First and last source lines, inclusive.
        children: Ordered child nodes.
        value: Normalized label, empty for structural nodes.
        spelling: Original spelling of a local identifier.
        context: Call target or source excerpt for the explanation.
    """

    kind: str
    lines: Lines
    children: tuple[Node, ...] = ()
    value: str = ""
    spelling: str = ""
    context: str = ""

    def walk(self) -> Iterator[Node]:
        """Traverse this tree in preorder.

        Yields:
            The root followed by each subtree from left to right.
        """
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass(slots=True)
class Unit:
    """Represent a definition ready for indexing and measurement.

    Attributes:
        file: Path relative to the analysis root.
        start: First line of the inner definition.
        end: Last line of the definition.
        kind: Unit category used for compatibility checks.
        name: Qualified display name.
        tree: Complete normalized tree.
        nodes: Tree size including its root.
        text: Source text prepared for tokenization.
        ancestors: Starting lines of enclosing definitions.
        members: Direct methods with independent placeholder numbering.
        body: Class tree with the direct methods removed.
        truncated: Whether tokenization discarded any input.
    """

    file: str
    start: int
    end: int
    kind: Kind
    name: str
    tree: Node
    nodes: int
    text: str
    ancestors: tuple[int, ...] = ()
    members: tuple[Unit, ...] = ()
    body: Node | None = None
    truncated: bool = False

    @property
    def key(self) -> Key:
        """Sort key ordered by path, numeric line and qualified name."""
        return self.file, self.start, self.name

    @property
    def reference(self) -> str:
        """Serialized identity for group and member references."""
        return f"{self.file}:{self.start}:{self.name}"

    def compatible(self, other: Unit) -> bool:
        """Check whether a pair can be measured.

        Args:
            other: Second endpoint of the pair.

        Returns:
            True for compatible categories without an ancestor relationship.
        """
        return (self.kind == "class") == (other.kind == "class") and (
            self.file != other.file
            or (self.start not in other.ancestors and other.start not in self.ancestors)
        )
