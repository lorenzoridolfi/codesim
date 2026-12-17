"""Compare native distances and edit mappings with the Python reference."""

from collections import Counter
from itertools import combinations
from pathlib import Path
from random import Random

import pytest

from codesim import _ted
from codesim.classes import compare
from codesim.config import load
from codesim.costs import Costs
from codesim.languages.base import language_for
from codesim.native import Columns, Engine
from codesim.normalize import analyze
from codesim.ted import EditTimings, Mapping, edit
from codesim.units import Node

FIXTURES = Path(__file__).parent / "fixtures"
WEIGHTS = (0.0, 0.25, 0.5, 1.0)


def _check_coverage(a: Node, b: Node, mapping: Mapping) -> None:
    """Require every source and target occurrence exactly once.

    Args:
        a: Source tree.
        b: Target tree.
        mapping: Edit operations returned by one engine.
    """
    assert Counter(x for x, _ in mapping if x is not None) == Counter(a.walk())
    assert Counter(y for _, y in mapping if y is not None) == Counter(b.walk())


def _check_pair(a: Node, b: Node, weight: float, engine: Engine) -> None:
    """Check the cost and coverage of both mappings, allowing optimal ties.

    Args:
        a: Source tree.
        b: Target tree.
        weight: Local spelling weight.
        engine: Native engine with shared labels.
    """
    expected, reference = edit(a, b, weight, engine=Engine("python"))
    actual, mapping = edit(a, b, weight, engine=engine)
    costs = Costs(weight)
    assert expected == actual == costs.mapping_cost(reference) == costs.mapping_cost(mapping)
    assert edit(a, b, weight, engine=engine, mapping=False) == (actual, [])
    assert edit(b, a, weight, engine=engine, mapping=False)[0] == actual
    _check_coverage(a, b, reference)
    _check_coverage(a, b, mapping)
    assert 0 <= actual / (len(engine.tree(a).nodes) + len(engine.tree(b).nodes)) <= 1


@pytest.mark.parametrize("weight", WEIGHTS)
def test_fixture_pairs(weight: float) -> None:
    """Compare every compatible fixture pair and the resulting class assignments.

    Args:
        weight: Local spelling weight for both backends.
    """
    units = [
        unit for path in sorted(FIXTURES.rglob("*")) if language_for(path)
        for unit in analyze(FIXTURES, path.relative_to(FIXTURES))[0]
    ]
    engine = Engine()
    for unit in units:
        assert edit(unit.tree, unit.tree, weight, engine=engine)[0] == 0
    for a, b in combinations(units, 2):
        if not a.compatible(b):
            continue
        _check_pair(a.tree, b.tree, weight, engine)
        if a.kind == "class":
            result = compare(a, b, weight, engine=engine.pair(a, b))
            reference = compare(a, b, weight, engine=Engine("python"))
            assert result.distance == reference.distance
            assert result.members == reference.members


def _generate(random: Random, depth: int) -> Node:
    """Generate a bounded ordered tree with structural and identifier nodes.

    Args:
        random: Reproducible source of shapes and labels.
        depth: Maximum number of branches below this root.

    Returns:
        A tree with a distinct object for each node occurrence.
    """
    if depth and random.randrange(3):
        children = tuple(_generate(random, depth - 1) for _ in range(random.randint(1, 3)))
        return Node(random.choice(("block", "call")), (1, 1), children)
    if random.randrange(2):
        return Node("external", (1, 1), value=random.choice(("a", "b")))
    return Node("local", (1, 1), value=random.choice(("$v0", "$v1")), spelling=random.choice(("x", "y")))


@pytest.mark.parametrize("weight", WEIGHTS)
def test_generated_pairs(weight: float) -> None:
    """Exercise different branching patterns, repeated labels and optimal ties.

    Args:
        weight: Local spelling weight for both backends.
    """
    random = Random(42)
    engine = Engine()
    for _ in range(32):
        a, b = _generate(random, 3), _generate(random, 3)
        _check_pair(a, b, weight, engine)
        assert edit(a, a, weight, engine=engine)[0] == 0


@pytest.mark.parametrize("weight", [0.1, 0.33])
def test_decimal_costs(weight: float) -> None:
    """Charge an exact decimal spelling cost and include a boundary match.

    Args:
        weight: Decimal fraction that cannot be represented exactly in binary.
    """
    a = Node("local", (1, 1), value="$v0", spelling="x")
    b = Node("local", (1, 1), value="$v0", spelling="y")
    engine = Engine()
    x, y = engine.tree(a).columns, engine.tree(b).columns
    assert _ted.distance_with_mapping(x, y, weight) == (weight, [(0, 0)])
    timings = EditTimings()
    assert edit(a, b, weight, size=2, threshold=weight / 2, timings=timings) == (weight / 2, [(a, b)])
    assert edit(a, b, weight, size=2, threshold=0, timings=timings) == (weight / 2, [])
    assert timings.calls == 2 and timings.mappings == 1


@pytest.mark.parametrize(("columns", "reason"), [
    (([], [], [], []), "empty"),
    (([0], [], [-1], [-1]), "lengths"),
    (([0], [-1], [-2], [-1]), "invalid label"),
    (([0], [-1], [-1], [0]), "invalid parent"),
    (([0, 1], [-1, -1], [-1, -1], [-1, -1]), "invalid parent"),
    (([0, 1, 2, 3], [-1] * 4, [-1] * 4, [2, 3, 3, -1]), "postorder"),
])
def test_malformed_columns(columns: Columns, reason: str) -> None:
    """Reject malformed inputs with the side and reason in the diagnostic.

    Args:
        columns: Invalid postorder representation.
        reason: Expected diagnostic fragment.
    """
    valid = ([0], [-1], [-1], [-1])
    with pytest.raises(ValueError, match=f"tree a.*{reason}"):
        _ted.distance(columns, valid, 0)
    with pytest.raises(ValueError, match=f"tree b.*{reason}"):
        _ted.distance_with_mapping(valid, columns, 0)


def test_engine_selection() -> None:
    """Select Rust by default and reject unsupported engine names."""
    assert load([])[0].ted.engine == "rust"
    assert load(["ted.engine=python"])[0].ted.engine == "python"
    with pytest.raises(ValueError, match="ted.engine"):
        load(["ted.engine=unknown"])
