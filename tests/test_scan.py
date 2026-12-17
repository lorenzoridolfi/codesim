"""Exercise read-only commands against real source files."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

FIXTURES = Path(__file__).parent / "fixtures"
WORK = FIXTURES.parents[1] / "tmp"
PROGRAM = Path(sys.executable).with_name("codesim")


def run(*args: str, status: int, cwd: Path = FIXTURES) -> str:
    """Run the installed entry point and compare protected directory snapshots.

    Args:
        *args: Command and arguments.
        status: Expected exit status.
        cwd: Protected working directory.

    Returns:
        Standard output on success or the diagnostic on a usage error.
    """
    before = snapshot(cwd)
    result = subprocess.run(
        [PROGRAM, *args], cwd=cwd, text=True, capture_output=True, check=False
    )
    assert result.returncode == status, result.stderr
    assert snapshot(cwd) == before
    return result.stderr if status == 2 else result.stdout


def snapshot(root: Path) -> dict[Path, bytes | None]:
    """Capture the directory structure and file contents.

    Args:
        root: Tree to inspect.

    Returns:
        File bytes by path and None for directories.
    """
    return {p: p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


def test_containment() -> None:
    """Never select an enclosing definition as a neighbor."""
    assert not run("scan", "nesting", "min_nodes=1", "threshold=1", "candidates.min_cosine=0", status=0)
    run("compare", "nesting/outer.py:4", "nesting/outer.py:13", status=2)


def test_syntax() -> None:
    """Continue analyzing other files after reporting the first invalid line."""
    WORK.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=WORK, prefix="syntax-error-scan-") as directory:
        root = Path(directory)
        for name in ("invalid.py.txt", "valid.py"):
            (root / name.removesuffix(".txt")).write_bytes((FIXTURES / "syntax" / name).read_bytes())
        output = run("scan", ".", "min_nodes=1", "jobs=1", cwd=root, status=1)
        assert "skipped_files  invalid.py:1" in output
        assert "valid.one" in output and "valid.two" in output


def test_maximum() -> None:
    """Report an oversized candidate without an exact measurement."""
    output = run("scan", "size", "min_nodes=1", "max_nodes=2", status=0)
    assert "not_measured" in output and "large.first" in output


def test_direct() -> None:
    """Bypass search filters for an explicit comparison and honor the threshold."""
    args = ("compare", "readonly/definitions.py:20", "readonly/definitions.py:4", "kind=class")
    output = run(*args, "threshold=0", status=0)
    assert output.index("Calculator.double") < output.index("definitions.calculate")
    assert "staticmethod" in output
    run(*args, "threshold=1", status=1)
    data = json.loads(run(*args, "output.format=json", "output.max_differences=0", status=1))
    match = data["pairs"][0]
    assert match["found_by"] == [] and match["differences"] == []
    assert match["more_differences"] > 0
    assert match["members"] == [{
        "a": "readonly/definitions.py:20:definitions.Calculator.double",
        "b": "readonly/definitions.py:4:definitions.calculate",
        "distance": match["distance"],
    }]


def test_changed() -> None:
    """Filter published edges while retaining the complete index."""
    args = ("scan", "changed", "changed=[lines.py:25-25]", "min_nodes=1", "jobs=2", "output.format=json")
    data = json.loads(run(*args, status=1))
    assert data["stats"]["units"] == 3
    assert data["stats"]["measured_pairs"] == 3
    assert [(p["a"]["start"], p["b"]["start"]) for p in data["pairs"]] == [(4, 16), (16, 28)]
    assert data["groups"] == [["lines.py:4:lines.first", "lines.py:16:lines.second", "lines.py:28:lines.third"]]
    oversized = json.loads(run(*args, "max_nodes=1", status=0))
    assert not oversized["groups"] and len(oversized["not_measured"]) == 2


def test_protected_cache() -> None:
    """Reject a cache destination inside the project."""
    error = run("scan", "readonly", "cache_dir=readonly/cache", status=2)
    assert "cache_dir inside protected directory" in error


def test_explicit_reference_engine() -> None:
    """Reject inexact scaling without silently switching to Python."""
    args = ("compare", "renaming.py:4", "renaming.py:19", "name_weight=0.123456789")
    error = run(*args, status=2)
    assert "name_weight" in error and "ted.engine=python" in error
    report = json.loads(run(*args, "ted.engine=python", "output.format=json", status=1))
    assert report["parameters"]["ted"]["engine"] == "python"
    assert report["pairs"][0]["distance"] > 0
