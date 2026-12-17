"""Compare classes by finding a minimum-cost assignment of their members."""

from dataclasses import dataclass
from time import perf_counter

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import linear_sum_assignment

from codesim.native import Engine
from codesim.ted import (
    Difference,
    EditTimings,
    Measurement,
    Member,
    differences,
    edit,
    measure,
)
from codesim.units import Node, Unit


@dataclass
class Part:
    """Represent a method or the remaining class body.

    Attributes:
        unit: Definition used for member references.
        root: Tree assigned to this part alone.
        size: Number of nodes charged for an unmatched part.
    """

    unit: Unit
    root: Node
    size: int


def _parts(unit: Unit) -> list[Part]:
    """Partition the class without counting direct methods twice.

    Args:
        unit: Class to partition.

    Returns:
        The residual body followed by methods in source order.

    Raises:
        ValueError: The class has no residual body.
    """
    if unit.body is None:
        raise ValueError(f"Missing class body: {unit.reference}")
    methods = [Part(m, m.tree, m.nodes) for m in unit.members]
    remaining = unit.nodes - sum(m.size for m in methods)
    return [Part(unit, unit.body, remaining), *methods]


def _matrix(
    left: list[Part], right: list[Part], weight: float, timings: EditTimings | None, engine: Engine
) -> NDArray[np.float64]:
    """Give each member a separate insertion or deletion slot.

    Args:
        left: Parts of the source class.
        right: Parts of the target class.
        weight: Local spelling weight.
        timings: Optional counters for member comparisons.
        engine: Shared distance backend for all matrix entries.

    Returns:
        Square assignment matrix with forbidden matches set to infinity.
    """
    start = perf_counter()
    m, n = len(left), len(right)
    costs = np.full((m + n, m + n), np.inf)
    costs[m:, n:] = 0
    for i, a in enumerate(left):
        costs[i, n + i] = a.size
        for j, b in enumerate(right):
            costs[i, j] = edit(
                a.root, b.root, weight, mapping=False, timings=timings, engine=engine
            )[0]
    for j, member in enumerate(right):
        costs[m + j, j] = member.size
    if timings:
        timings.matrix += perf_counter() - start
    return costs


def _unmatched(result: Measurement, part: Part, other: Unit, deleted: bool) -> None:
    """Anchor a missing member at the other class header.

    Args:
        result: Class result receiving the unmatched member and its edit.
        part: Unmatched member.
        other: Class lacking this member.
        deleted: Whether the member occurs only in the source.
    """
    lines = part.root.lines
    anchor = (other.start, other.start)
    name = part.unit.name
    if deleted:
        result.differences.append(Difference(lines, anchor, "deleted", f"`{name}` only in A"))
    else:
        result.differences.append(Difference(anchor, lines, "inserted", f"`{name}` only in B"))
    if part.unit.kind == "method":
        reference = part.unit.reference
        result.members.append(Member(reference if deleted else None, None if deleted else reference, None))


def _explain_match(
    result: Measurement, x: Part, y: Part, cost: float, weight: float,
    timings: EditTimings | None, engine: Engine,
) -> None:
    """Recover edits only for the correspondences chosen by the assignment.

    Args:
        result: Class result receiving the edits and member references.
        x: Source part.
        y: Target part.
        cost: Raw cost from the assignment matrix.
        weight: Local spelling weight.
        timings: Optional counters including edits recomputed for the explanation.
        engine: Backend used to compute the assignment costs.
    """
    if cost:
        previous = timings.apted if timings else 0.0
        mapping = edit(x.root, y.root, weight, timings=timings, engine=engine)[1]
        if timings:
            timings.repeated += timings.apted - previous
            timings.repeats += 1
        result.differences.extend(differences(x.root, y.root, mapping, weight))
    if x.unit.kind == "method" or y.unit.kind == "method":
        result.members.append(Member(x.unit.reference, y.unit.reference, cost / (x.size + y.size)))


def compare(
    a: Unit, b: Unit, weight: float, threshold: float = 1.0,
    timings: EditTimings | None = None, engine: Engine | None = None,
) -> Measurement:
    """Measure compatible units and recover the selected matches.

    Args:
        a: Source unit.
        b: Target unit.
        weight: Spelling weight used for every member combination.
        threshold: Maximum distance needing an explanation.
        timings: Optional counters for distance, mapping and assignment.
        engine: Distance backend shared by all parts of this comparison.

    Returns:
        Normalized distance, edit operations and reportable member matches.
    """
    if a.kind != "class":
        return measure(a, b, weight, threshold, timings, engine)
    backend = engine if engine is not None else Engine()
    left, right = _parts(a), _parts(b)
    costs = _matrix(left, right, weight, timings, backend)
    start = perf_counter()
    rows, cols = linear_sum_assignment(costs)
    if timings:
        timings.assignment += perf_counter() - start
    total = float(costs[rows, cols].sum()) / (a.nodes + b.nodes)
    result = Measurement(total, [], [])
    if total > threshold:
        return result
    for i, j in zip(rows, cols, strict=True):
        if i < len(left) and j < len(right):
            _explain_match(result, left[i], right[j], float(costs[i, j]), weight, timings, backend)
        elif i < len(left):
            _unmatched(result, left[i], b, True)
        elif j < len(right):
            _unmatched(result, right[j], a, False)
    return result
