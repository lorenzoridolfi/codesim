"""Encode normalized trees once per scan for the Rust APTED extension."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cache

from codesim.units import Node, Unit

type Columns = tuple[list[int], list[int], list[int], list[int]]
type IndexPairs = list[tuple[int | None, int | None]]
type Operations = tuple[
    Callable[[Columns, Columns, float], float],
    Callable[[Columns, Columns, float, int, float], tuple[float, IndexPairs, float | None]],
]


def _load_rust() -> Operations:
    """Load the extension only for the Rust backend.

    Returns:
        Distance and threshold-aware mapping functions.

    Raises:
        ImportError: The extension is missing or cannot be loaded.
    """
    from codesim._ted import distance, measure

    return distance, measure


@cache
def _operations() -> Operations:
    """Resolve the native operations once per process.

    Returns:
        The two native entry points used by the selected engine.

    Raises:
        ValueError: The extension needs to be built or reinstalled.
    """
    try:
        return _load_rust()
    except ImportError as error:
        raise ValueError(
            "ted.engine=rust requires codesim._ted; build it with "
            f"`uv sync --reinstall-package codesim`: {error}"
        ) from error


@dataclass(slots=True)
class FlatTree:
    """Keep native columns and the source nodes used to explain a mapping.

    Attributes:
        columns: Kind, value, spelling and parent indices in postorder.
        nodes: Original occurrences in that same order.
    """

    columns: Columns
    nodes: list[Node]


def _encode(root: Node, labels: dict[str, int]) -> FlatTree:
    """Encode a root using the invocation's shared label dictionary.

    Args:
        root: Normalized tree to encode.
        labels: Interned text from both sides of all comparisons.

    Returns:
        Postorder columns with -1 for absent text and the root's parent.
    """
    nodes: list[Node] = []
    parents: list[int] = []

    def visit(node: Node) -> int:
        """Append a subtree after its children.

        Args:
            node: Subtree root.

        Returns:
            Postorder index of the subtree root.
        """
        children = [visit(child) for child in node.children]
        index = len(nodes)
        for child in children:
            parents[child] = index
        nodes.append(node)
        parents.append(-1)
        return index

    visit(root)
    kinds = [labels.setdefault(n.kind, len(labels)) for n in nodes]
    values = [labels.setdefault(n.value, len(labels)) if n.value else -1 for n in nodes]
    spellings = [labels.setdefault(n.spelling, len(labels)) if n.spelling else -1 for n in nodes]
    return FlatTree((kinds, values, spellings, parents), nodes)


def _roots(unit: Unit) -> Iterator[Node]:
    """Identify the trees needed by one side of an assignment.

    Args:
        unit: Source or target definition.

    Yields:
        A function tree, or the residual class tree and direct methods.
    """
    if unit.body is None:
        yield unit.tree
    else:
        yield unit.body
        for method in unit.members:
            yield method.tree


@dataclass(slots=True)
class Engine:
    """Select a backend and carry only the encoded trees needed by a worker.

    Attributes:
        name: Explicit backend selection.
        trees: Encoded trees keyed by their original root occurrences.
        labels: Shared label dictionary for trees encoded in this invocation.
    """

    name: str = "rust"
    trees: dict[Node, FlatTree] = field(default_factory=dict)
    labels: dict[str, int] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        """Check the selected backend before dispatching work.

        Raises:
            ValueError: The selection is invalid or the extension failed to load.
        """
        if self.name not in {"python", "rust"}:
            raise ValueError(f"Invalid ted.engine={self.name}")
        if self.name == "rust":
            _operations()

    def pair(self, a: Unit, b: Unit) -> "Engine":
        """Share labels and encodings across candidates without shipping the index.

        Args:
            a: Source unit.
            b: Target unit.

        Returns:
            Backend with just the trees for this pair.
        """
        if self.name == "python":
            return self
        selected = {root: self.tree(root) for unit in (a, b) for root in _roots(unit)}
        return Engine(self.name, selected)

    def tree(self, root: Node) -> FlatTree:
        """Encode each root once and retain its original node references.

        Args:
            root: Normalized tree used for a distance calculation.

        Returns:
            Postorder columns for the native engine.
        """
        if root not in self.trees:
            self.trees[root] = _encode(root, self.labels)
        return self.trees[root]


def compute(
    a: FlatTree, b: FlatTree, weight: float, mapping: bool, size: int, threshold: float
) -> tuple[float, list[tuple[Node | None, Node | None]], float | None]:
    """Translate native postorder indices back to original source occurrences.

    Args:
        a: Encoded source.
        b: Encoded target.
        weight: Spelling cost for local names.
        mapping: Whether an explanation can be needed.
        size: Normalization divisor.
        threshold: Largest normalized distance to explain.

    Returns:
        Normalized distance, source mapping and optional native mapping seconds.

    Raises:
        ValueError: The native engine rejected the input or the cost precision.
    """
    distance, measure = _operations()
    if not mapping:
        return distance(a.columns, b.columns, weight) / size, [], None
    cost, pairs, seconds = measure(a.columns, b.columns, weight, size, threshold)
    operations = [
        (a.nodes[i] if i is not None else None, b.nodes[j] if j is not None else None)
        for i, j in pairs
    ]
    return cost / size, operations, seconds
