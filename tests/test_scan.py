"""Exercise read-only commands against real source files."""

import json
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from codesim.calibrate import _match, _pair, _resolve
from codesim.normalize import analyze

FIXTURES = Path(__file__).parent / "fixtures"
WORK = FIXTURES.parents[1] / "tmp"
PROGRAM = Path(sys.executable).with_name("codesim")
ECMA = FIXTURES / "ecmascript"
SMALL = ("min_nodes=1", "candidates.min_cosine=0", "threshold=1", "jobs=1", "output.format=json")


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


@contextmanager
def project(scenario: str) -> Iterator[Path]:
    """Isolate scan inputs from the repository's ignore rule for tmp.

    Args:
        scenario: Human-readable name of the temporary project.

    Yields:
        Empty Git working tree under the project scratch directory.
    """
    WORK.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=WORK, prefix=f"{scenario}-") as directory:
        root = Path(directory)
        subprocess.run(["git", "init", "--quiet"], cwd=root, check=True)
        yield root


def test_syntax() -> None:
    """Continue analyzing other files after reporting the first invalid line."""
    with project("syntax-error-scan") as root:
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


def test_empty_encoder_index() -> None:
    """Keep UniXcoder selected when the language filter leaves an empty index."""
    args = ("scan", "readonly", "language=typescript", "jobs=1", "output.format=json")
    data = json.loads(run(*args, status=0))
    assert data["parameters"]["embedding"]["model"] == "microsoft/unixcoder-base"
    assert data["stats"]["files"] == 0 and data["pairs"] == []


@pytest.mark.parametrize(("file", "line", "columns"), [
    ("variables.js", 1, (7, 25)), ("variables.js", 2, (7, 25)), ("exports.cjs", 1, (13, 33)),
])
def test_columns(file: str, line: int, columns: tuple[int, int]) -> None:
    """Select sibling definitions by Unicode columns and preserve their identities.

    Args:
        file: File in the position fixtures.
        line: Ambiguous start line.
        columns: Expected public columns.
    """
    root = ECMA / "positions"
    position = f"{file}:{line}"
    left, right = (f"{position}:{col}" for col in columns)
    error = run("compare", position, right, status=2, cwd=root)
    assert left in error and right in error
    text = run("compare", right, left, "threshold=1", status=1, cwd=root)
    assert text.index(right) < text.index(left)
    data = json.loads(run("compare", left, right, *SMALL, status=1, cwd=root))
    pair = data["pairs"][0]
    assert (pair["a"]["column"], pair["b"]["column"]) == columns
    assert [ref.rsplit(":", 1)[0] for ref in data["groups"][0]] == [left, right]
    name = (root / file).relative_to(Path.cwd()).as_posix()
    pair["a"]["file"] = pair["b"]["file"] = name
    start, end = _match(_pair({"a": pair["b"], "b": pair["a"]}), {_pair(pair)}, {}, Path("scan.json"))
    assert (start.column, end.column) == columns
    with pytest.raises(ValueError, match="Ambiguous"):
        _resolve((name, line, 0), {})


def test_export_positions() -> None:
    """Anchor direct exports at the expression, even across line breaks."""
    path = ECMA / "positions/exports.cjs"
    name = path.relative_to(Path.cwd()).as_posix()
    units, error = analyze(ECMA, Path("positions/exports.cjs"))
    assert not error
    assert [(unit.start, unit.column) for unit in units] == [(1, 13), (1, 33), (2, 18), (4, 3)]
    assert _resolve((name, 2, 0), {}).column == 18
    assert _resolve((name, 4, 3), {}).name == "exports.next"
    default, = analyze(ECMA, Path("positions/default.mts"))[0]
    assert (default.name, default.column) == ("default.default", 16)
    run("compare", "positions/default.mts:1:16", "positions/exports.cjs:2:18", cwd=ECMA, status=1)


def test_field_selection() -> None:
    """Distinguish callable fields from the classes that initialize them."""
    file = "positions/members.cts"
    data = json.loads(run("compare", f"{file}:1:17", f"{file}:2:15", *SMALL, cwd=ECMA, status=1))
    pair = data["pairs"][0]
    assert pair["a"]["kind"] == pair["b"]["kind"] == "method"
    assert pair["a"]["name"] == "members.Counter.a" and pair["b"]["name"] == "members.Other.a"


def test_scan_positions() -> None:
    """Preserve columns in scans before and after applying the changed filter."""
    data = json.loads(run("scan", "positions", "changed=[exports.cjs:1-1]", *SMALL, cwd=ECMA, status=1))
    assert any(
        p["a"]["file"] == p["b"]["file"] == "exports.cjs"
        and p["a"]["start"] == p["b"]["start"] == 1
        and (p["a"]["column"], p["b"]["column"]) == (13, 33)
        for p in data["pairs"]
    )


def test_unsupported_declarations_and_syntax() -> None:
    """Exclude declaration files and continue past invalid implementations."""
    with project("typescript-syntax") as root:
        for suffix in ("ts", "mts", "cts"):
            (root / f"types.d.{suffix}").write_text("declare function f(): void;")
        (root / "bad.ts").write_text("// invalid\nfunction invalid( {")
        (root / "ok.js").write_text("function f() {}")
        data = json.loads(run("scan", ".", *SMALL, cwd=root, status=0))
        assert data["stats"]["files"] == 2 and data["stats"]["units"] == 1
        assert data["skipped_files"] == [{"file": "bad.ts", "line": 2}]
        error = run("compare", "types.d.ts:1", "ok.js:1", cwd=root, status=2)
        assert "Unsupported language" in error


def test_mixed_search() -> None:
    """Keep Python scores stable and find pairs across both ECMAScript grammars."""
    with project("mixed-search") as root:
        for name in ("calls.py", "statement.py", "renaming.py"):
            (root / name).write_bytes((FIXTURES / name).read_bytes())
        baseline = json.loads(run("scan", ".", *SMALL, status=1, cwd=root))
        for name in ("pricing.js", "cart.ts", "card.jsx", "card.tsx"):
            (root / name).write_bytes((ECMA / name).read_bytes())
        data = json.loads(run("scan", ".", *SMALL, status=1, cwd=root))
        python = []
        equal = set()
        for p in data["pairs"]:
            a, b = p["a"]["file"], p["b"]["file"]
            assert a.endswith(".py") == b.endswith(".py")
            if a.endswith(".py"):
                python.append(p)
            elif p["distance"] == 0:
                equal.add((a, b))
        assert python == baseline["pairs"] and python
        assert {("cart.ts", "pricing.js"), ("card.jsx", "card.tsx")} <= equal


@pytest.mark.parametrize("target", ["ecmascript/cart.ts:3", "ecmascript/pricing.js:1"])
def test_incompatible_families(target: str) -> None:
    """Reject explicit cross-family comparisons before the searches.

    Args:
        target: JavaScript or TypeScript definition paired with Python.
    """
    error = run("compare", target, "renaming.py:4", status=2)
    assert "Incompatible" in error and target in error and "renaming.py:4" in error


@pytest.mark.parametrize(("language", "suffixes"), [
    ("javascript", {".js", ".mjs", ".cjs", ".jsx"}),
    ("typescript", {".ts", ".mts", ".cts", ".tsx"}),
])
def test_language_filter(language: str, suffixes: set[str]) -> None:
    """Restrict discovery without filtering direct comparison targets.

    Args:
        language: Language selected for scanning.
        suffixes: Extensions included by the adapter.
    """
    option = f"language={language}"
    data = json.loads(run("scan", ".", option, *SMALL, status=1, cwd=ECMA))
    assert data["parameters"]["language"] == language
    files = {p[side]["file"] for p in data["pairs"] for side in ("a", "b")}
    assert {Path(f).suffix for f in files} == suffixes
    output = run("compare", "cart.ts:3", "pricing.js:1", option, cwd=ECMA, status=1)
    assert "cart.calculateTotal" in output and "pricing.totalPrice" in output
