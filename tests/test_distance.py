"""Check tree costs and mappings against hand-calculated results."""

from pathlib import Path

import pytest

from codesim.classes import compare
from codesim.costs import Costs
from codesim.normalize import analyze
from codesim.ted import edit, grouped, measure
from codesim.units import Node, Unit

FIXTURES = Path(__file__).parent / "fixtures"


def pair(name: str) -> tuple[Unit, Unit]:
    """Load two functions without applying search filters.

    Args:
        name: Fixture path relative to the test data.

    Returns:
        The two functions in source order.
    """
    units, error = analyze(FIXTURES, Path(name))
    assert error is None
    first, second = (unit for unit in units if unit.kind == "function")
    return first, second


def test_fractional_cost() -> None:
    """Charge one quarter for spelling alone and match both nodes."""
    x = Node("local", (1, 1), value="$v0", spelling="x")
    y = Node("local", (1, 1), value="$v0", spelling="y")
    a = Node("root", (1, 1), (x,))
    b = Node("root", (1, 1), (y,))
    cost, mapping = edit(a, b, 0.25)
    assert cost == Costs(0.25).mapping_cost(mapping) == 0.25
    assert set(mapping) == {(a, b), (x, y)}


def test_insertion_and_deletion() -> None:
    """Leave the additional child unmatched in both directions."""
    left = Node("external", (1, 1), value="a")
    right = Node("external", (1, 1), value="a")
    extra = Node("external", (2, 2), value="b")
    a = Node("root", (1, 1), (left,))
    b = Node("root", (1, 2), (right, extra))
    insertion, forward = edit(a, b, 0.25)
    deletion, reverse = edit(b, a, 0.25)
    assert insertion == Costs(0.25).mapping_cost(forward) == 1
    assert deletion == Costs(0.25).mapping_cost(reverse) == 1
    assert set(forward) == {(a, b), (left, right), (None, extra)}
    assert set(reverse) == {(b, a), (right, left), (extra, None)}


@pytest.mark.parametrize("name", ["renaming.py", "documentation.py", "literals.py"])
def test_equivalence(name: str) -> None:
    """Ignore consistent renaming, comments and changes to literal values.

    Args:
        name: Fixture isolating the variation under test.
    """
    a, b = pair(name)
    assert measure(a, b, 0).distance == 0
    if name == "renaming.py":
        assert measure(a, b, 1).distance > 0


def test_shadowing() -> None:
    """Reuse a spelling's placeholder across scopes within one unit."""
    a, b = pair("shadowing.py")
    assert "[$v0 for $v0 in $v0]" in a.text
    assert "[$v1 for $v1 in $v0]" in b.text
    assert measure(a, b, 0).distance > 0


def test_extra_statement() -> None:
    """Locate the insertion on the line of the additional call."""
    result = measure(*pair("statement.py"), 0)
    assert 0 < result.distance < 0.3
    assert any(d.change == "inserted" and d.b_lines == (27, 27) for d in grouped(result.differences))


def test_external_calls() -> None:
    """Include both complete call targets in the substitution summary."""
    result = measure(*pair("calls.py"), 0)
    assert result.distance > 0
    summary = grouped(result.differences)[0].summary
    assert "repository.save" in summary and "cache.delete" in summary


def test_reordered_methods() -> None:
    """Keep the assignment cost unchanged when methods move."""
    a = analyze(FIXTURES, Path("order/before.py"))[0][0]
    b = analyze(FIXTURES, Path("order/after.py"))[0][0]
    result = compare(a, b, 0)
    assert result.distance == 0
    assert len(result.members) == 2
    assert all(member.distance == 0 for member in result.members)
    assert not result.differences


def test_added_method() -> None:
    """Charge precisely the size of the unmatched method."""
    a = analyze(FIXTURES, Path("member/small.py"))[0][0]
    b = analyze(FIXTURES, Path("member/large.py"))[0][0]
    result = compare(a, b, 0)
    assert 0 < result.distance == b.members[-1].nodes / (a.nodes + b.nodes) < 0.3
    unmatched = [m for m in result.members if m.a is None]
    assert len(unmatched) == 1
    assert unmatched[0].b == "member/large.py:27:large.Store.reset"
    assert unmatched[0].distance is None
