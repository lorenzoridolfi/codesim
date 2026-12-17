"""Check distance and vector properties on pairs from real fixture files."""

import itertools
import json
import subprocess
import sys
from pathlib import Path

from codesim.config import load
from codesim.normalize import analyze
from codesim.ted import measure
from codesim.wl import features

FIXTURES = Path(__file__).parent / "fixtures"


def test_distance_properties() -> None:
    """Verify identity, symmetry and bounds for generated pairs."""
    units = [
        u for p in sorted(FIXTURES.glob("*.py"))
        for u in analyze(FIXTURES, Path(p.name))[0] if u.kind != "class"
    ]
    for a, b in itertools.combinations_with_replacement(units, 2):
        value = measure(a, b, 0.25).distance
        assert value == measure(b, a, 0.25).distance
        assert 0 <= value <= 1
        if a is b:
            assert value == 0


def test_vector_across_processes() -> None:
    """Produce identical columns and weights in independent interpreters."""
    script = """
from pathlib import Path
from codesim.config import load
from codesim.normalize import analyze
from codesim.wl import vectors
units, _ = analyze(Path.cwd(), Path('renaming.py'))
matrix = vectors(units, load(['name_weight=0.25'])[0])
print(matrix.indices.tolist(), matrix.data.tolist())
"""
    command = [sys.executable, "-c", script]
    first, second = (subprocess.check_output(command, cwd=FIXTURES) for _ in range(2))
    assert first == second


def test_class_wl() -> None:
    """Preserve whole-class WL counts when methods change order."""
    settings, _ = load([])
    a = analyze(FIXTURES, Path("order/before.py"))[0][0]
    b = analyze(FIXTURES, Path("order/after.py"))[0][0]
    assert features(a.tree, settings) == features(b.tree, settings)


def test_json_reproducible() -> None:
    """Allow only elapsed time to differ between the two scans."""
    command = [
        str(Path(sys.executable).with_name("codesim")), "scan", "order",
        "jobs=2", "min_nodes=1", "output.format=json",
    ]
    outputs = []
    for _ in range(2):
        result = subprocess.run(command, cwd=FIXTURES, capture_output=True, check=False)
        assert result.returncode == 1, result.stderr
        data = json.loads(result.stdout)
        assert data["stats"].pop("seconds") >= 0
        outputs.append(data)
    assert outputs[0] == outputs[1]


def test_ecmascript_vectors() -> None:
    """Equivalent typed and untyped implementations supply the same WL features."""
    settings, _ = load([])
    for left, right in (("pricing.js", "cart.ts"), ("card.jsx", "card.tsx")):
        a, b = (analyze(FIXTURES / "ecmascript", Path(name))[0][0] for name in (left, right))
        assert features(a.tree, settings) == features(b.tree, settings)
