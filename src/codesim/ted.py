"""Measure ordered tree edit distance and explain the node mapping."""

from dataclasses import dataclass
from time import perf_counter

from apted import APTED

from codesim import native
from codesim.costs import Costs
from codesim.units import Lines, Node, Unit

type Mapping = list[tuple[Node | None, Node | None]]


@dataclass(slots=True)
class EditTimings:
    """Measure a comparison, including the APTED time inside class matching.

    Attributes:
        seconds: Elapsed time for the whole pair, including explanations.
        indexing: Seconds spent preparing the worker's inputs for APTED.
        apted: Seconds spent computing raw distances.
        calls: Number of raw distance computations.
        mapping: Seconds spent recovering edit mappings.
        mappings: Number of mappings recovered.
        assignment: Seconds spent solving the class cost matrix.
        matrix: Seconds building the member matrix, including its distance calls.
        repeated: Portion of apted spent recomputing selected member distances.
        repeats: Number of these repeated distance computations.
        peak_mib: Process peak resident memory through this pair, when available.
    """

    seconds: float = 0.0
    indexing: float = 0.0
    apted: float = 0.0
    calls: int = 0
    mapping: float = 0.0
    mappings: int = 0
    assignment: float = 0.0
    matrix: float = 0.0
    repeated: float = 0.0
    repeats: int = 0
    peak_mib: float | None = None

    def record(self, start: float, indexed: float, mapping_seconds: float | None) -> None:
        """Separate input preparation, distance computation and edit recovery.

        Args:
            start: Clock reading before input preparation.
            indexed: Clock reading before computing the distance.
            mapping_seconds: Time spent recovering edits, or None if skipped.
        """
        self.indexing += indexed - start
        self.apted += perf_counter() - indexed - (mapping_seconds or 0.0)
        self.calls += 1
        if mapping_seconds is not None:
            self.mapping += mapping_seconds
            self.mappings += 1


def edit(
    a: Node, b: Node, weight: float, *, mapping: bool = True,
    size: int = 1, threshold: float = float("inf"),
    timings: EditTimings | None = None, engine: native.Engine | None = None,
) -> tuple[float, Mapping]:
    """Calculate the cost of transforming A into B.

    Args:
        a: Source root.
        b: Target root.
        weight: Local spelling weight.
        mapping: Recover correspondences to explain the distance.
        size: Combined node count for normalization, or one for a raw cost.
        threshold: Skip mapping for a result above this inclusive limit.
        timings: Optional counters shared by all edits for this pair.
        engine: Selected backend and its prepared inputs. Defaults to Rust.

    Returns:
        Cost and node pairs with None on the missing side.

    Raises:
        ValueError: The selected engine cannot load or compute the requested cost.
    """
    backend = engine if engine is not None else native.Engine()
    start = perf_counter()
    if backend.name == "python":
        reference = APTED(a, b, Costs(weight))
        indexed = perf_counter()
        distance = reference.compute_edit_distance() / size
        operations: Mapping = []
        seconds = None
        if mapping and distance <= threshold:
            before_mapping = perf_counter()
            operations = reference.compute_edit_mapping()
            seconds = perf_counter() - before_mapping
    else:
        left, right = backend.tree(a), backend.tree(b)
        indexed = perf_counter()
        distance, operations, seconds = native.compute(left, right, weight, mapping, size, threshold)
    if timings:
        timings.record(start, indexed, seconds)
    return distance, operations


@dataclass
class Difference:
    """Describe neighboring operations with a location in each file.

    Attributes:
        a_lines: Inclusive source range.
        b_lines: Inclusive target range.
        change: Insertion, deletion or relabeling.
        summary: Single-line description with source context.
    """

    a_lines: Lines
    b_lines: Lines
    change: str
    summary: str


@dataclass
class Member:
    """Represent a unit match or an unmatched member.

    Attributes:
        a: Source reference, absent for insertions.
        b: Target reference, absent for deletions.
        distance: Normalized cost for a match, otherwise None.
    """

    a: str | None
    b: str | None
    distance: float | None


@dataclass
class Measurement:
    """Keep the exact result before applying publication rules.

    Attributes:
        distance: Raw edit cost divided by the combined tree size.
        differences: Localized edits or the groups selected for publication.
        members: Direct pair or class member assignment.
        more_differences: Number of edit groups omitted from the report.
    """

    distance: float
    differences: list[Difference]
    members: list[Member]
    more_differences: int = 0

    def for_report(self, limit: int) -> "Measurement":
        """Group and limit edits before transferring a result to the coordinator.

        Args:
            limit: Maximum number of groups to display.

        Returns:
            The measured distance, visible groups, all members and omission count.
        """
        changes = grouped(self.differences)
        return Measurement(
            self.distance, changes[:limit], self.members, max(0, len(changes) - limit)
        )


def _anchors(root: Node, mapping: dict[Node, Node]) -> dict[Node, Lines]:
    """Locate a mapped neighbor or ancestor for each unmatched node.

    Args:
        root: Tree containing the unmatched nodes.
        mapping: Matched nodes pointing into the other tree.

    Returns:
        Opposite-side reference lines for each unmatched child.
    """
    anchors: dict[Node, Lines] = {}
    for parent in root.walk():
        mapped = mapping.get(parent)
        reference = mapped.lines if mapped else anchors.get(parent, root.lines)
        previous = None
        following = next((mapping[c] for c in parent.children if c in mapping), None)
        for child in parent.children:
            if child in mapping:
                previous = mapping[child]
            else:
                neighbor = previous or following
                anchors[child] = neighbor.lines if neighbor else reference
    return anchors


def _summary(node: Node) -> str:
    """Format a source fragment for display.

    Args:
        node: Node participating in an edit.

    Returns:
        A single line of source context or a structural label.
    """
    return " ".join((node.context or node.value or node.kind).split())


def differences(a: Node, b: Node, mapping: Mapping, weight: float) -> list[Difference]:
    """Turn positive-cost operations into localized changes.

    Args:
        a: Source tree.
        b: Target tree.
        mapping: Correspondences recovered from APTED.
        weight: Local spelling weight used in the measurement.

    Returns:
        Ungrouped edits with references on both sides.
    """
    costs = Costs(weight)
    matches = {x: y for x, y in mapping if x is not None and y is not None}
    left = _anchors(a, matches)
    right = _anchors(b, dict(zip(matches.values(), matches, strict=True)))
    edits = []
    for x, y in mapping:
        if x and y:
            if costs.rename(x, y):
                edits.append(Difference(
                    x.lines, y.lines, "changed", f"`{_summary(x)}` in A, `{_summary(y)}` in B"
                ))
        elif x:
            edits.append(Difference(x.lines, left.get(x, b.lines), "deleted", f"`{_summary(x)}` only in A"))
        elif y:
            edits.append(Difference(right.get(y, a.lines), y.lines, "inserted", f"`{_summary(y)}` only in B"))
    return edits


def grouped(edits: list[Difference]) -> list[Difference]:
    """Combine adjacent edits of the same type in source order.

    Args:
        edits: Localized operations from one pair.

    Returns:
        Contiguous groups before the report limit is applied.
    """
    result: list[Difference] = []
    for edit in sorted(edits, key=lambda d: (d.a_lines, d.b_lines, d.change)):
        if result and result[-1].change == edit.change:
            last = result[-1]
            if (edit.a_lines[0] <= last.a_lines[1] + 1
                    and edit.b_lines[0] <= last.b_lines[1] + 1
                    and last.b_lines[0] <= edit.b_lines[1] + 1):
                result[-1] = Difference(
                    (last.a_lines[0], max(last.a_lines[1], edit.a_lines[1])),
                    (min(last.b_lines[0], edit.b_lines[0]), max(last.b_lines[1], edit.b_lines[1])),
                    edit.change, max(last.summary, edit.summary, key=len),
                )
                continue
        result.append(edit)
    return result


def measure(
    a: Unit, b: Unit, weight: float, threshold: float = 1.0,
    timings: EditTimings | None = None, engine: native.Engine | None = None,
) -> Measurement:
    """Measure a whole function or method pair.

    Args:
        a: Source definition.
        b: Target definition.
        weight: Local spelling weight.
        threshold: Maximum distance needing an explanation.
        timings: Optional counters for this comparison.
        engine: Selected distance backend and prepared inputs.

    Returns:
        Normalized distance, explanation and a single member match.
    """
    distance, mapping = edit(
        a.tree, b.tree, weight, size=a.nodes + b.nodes, threshold=threshold,
        timings=timings, engine=engine,
    )
    return Measurement(
        distance, differences(a.tree, b.tree, mapping, weight) if mapping and distance else [],
        [Member(a.reference, b.reference, distance)],
    )
