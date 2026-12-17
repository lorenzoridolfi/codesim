"""Recompute labeled pairs from source and evaluate the calibration grid."""

import json
from pathlib import Path

from codesim.classes import compare
from codesim.native import Engine
from codesim.normalize import analyze
from codesim.units import Unit, unique

type Location = tuple[str, int, int]
type Pair = tuple[Location, Location]
type Files = dict[str, dict[int, list[Unit]]]
type Judgment = tuple[Unit, Unit, bool]


def _coordinate(value: object, label: str) -> int:
    """Validate one coordinate of a report endpoint.

    Args:
        value: Decoded line or column.
        label: Source location and coordinate name for diagnostics.

    Returns:
        A one-based integer.

    Raises:
        ValueError: The value is not a positive integer.
    """
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{label}: {value}")
    return value


def _location(value: object) -> Location:
    """Read the portion of a report endpoint used by a label.

    Args:
        value: Decoded endpoint from the report or labels.

    Returns:
        Relative file, declaration line and column (zero when omitted).

    Raises:
        TypeError: The endpoint is not an object.
        ValueError: The endpoint does not identify a source definition.
    """
    if not isinstance(value, dict):
        raise TypeError("Expected an endpoint with file and start")
    name = value.get("file")
    if not isinstance(name, str) or not name or Path(name).is_absolute() or ".." in Path(name).parts:
        raise ValueError(f"Expected a scan-relative file: {name}")
    start = _coordinate(value.get("start"), f"{name}: invalid start line")
    if "column" not in value:
        return name, start, 0
    column = _coordinate(value["column"], f"{name}:{start}: invalid column")
    return name, start, column


def _pair(value: object) -> Pair:
    """Canonicalize endpoints so labels may reverse the report order.

    Args:
        value: Decoded pair object.

    Returns:
        Locations in path and line order.

    Raises:
        TypeError: The pair or an endpoint is not an object.
        ValueError: The input lacks a valid pair.
    """
    if not isinstance(value, dict):
        raise TypeError("Expected a pair with a and b")
    a, b = _location(value.get("a")), _location(value.get("b"))
    return (a, b) if a <= b else (b, a)


def _reported(path: Path) -> set[Pair]:
    """Read the measured pairs available for labeling.

    Args:
        path: JSON report produced by scan.

    Returns:
        Set of unordered pairs identified by their locations.

    Raises:
        ValueError: The file does not contain a valid pair list.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("pairs"), list):
            raise TypeError("Expected a report with a pairs array")
        return {_pair(pair) for pair in data["pairs"]}
    except (TypeError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error


def _resolve(location: Location, files: Files) -> Unit:
    """Parse each labeled file once in the original scan directory.

    Args:
        location: Source path, declaration line and optional column.
        files: Units previously extracted by file and starting line.

    Returns:
        The exact definition referenced in the report.

    Raises:
        ValueError: The file is invalid or the definition is missing or ambiguous.
    """
    name, start, column = location
    if name not in files:
        units, error = analyze(Path.cwd(), Path(name))
        if error:
            raise ValueError(f"{name}:{error}: syntax error")
        files[name] = {}
        for unit in units:
            files[name].setdefault(unit.start, []).append(unit)
    matches = files[name].get(start, [])
    position = f"{name}:{start}"
    if column:
        matches = [u for u in matches if u.column == column]
        position += f":{column}"
    return unique(matches, position)


def _match(pair: Pair, available: set[Pair], files: Files, report: Path) -> tuple[Unit, Unit]:
    """Resolve exact identities only for the labeled files and lines.

    Args:
        pair: Canonically ordered locations from a label.
        available: Canonically ordered pairs from the scan.
        files: Definitions already parsed.
        report: Scan report path for diagnostics.

    Returns:
        Both labeled definitions when their identities match the report.

    Raises:
        ValueError: An endpoint is invalid or the report lacks the pair.
    """
    candidates = [
        (a, b) for a, b in available if a[:2] == pair[0][:2] and b[:2] == pair[1][:2]
    ]
    if candidates:
        left, right = (_resolve(loc, files) for loc in pair)
        expected = sorted((left.key, right.key))
        for a, b in candidates:
            if sorted((_resolve(a, files).key, _resolve(b, files).key)) == expected:
                return left, right
    raise ValueError(f"Pair {pair} missing from {report}")


def _judgments(report: Path, labels: Path, limit: int) -> list[Judgment]:
    """Join each labeled pair to the report and its source definitions.

    Args:
        report: Original scan report.
        labels: One pair and boolean judgment per line.
        limit: Maximum size allowed for exact distance.

    Returns:
        Resolved judgments ready for repeated measurement.

    Raises:
        ValueError: A label is invalid, absent from the report or unmeasurable.
    """
    available = _reported(report)
    files: Files = {}
    result = []
    with labels.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
                pair = _pair(row)
                if not isinstance(row.get("same"), bool):
                    raise TypeError(f"Pair {pair} requires a boolean same")
                a, b = _match(pair, available, files, report)
                if not a.compatible(b) or max(a.nodes, b.nodes) > limit:
                    raise ValueError(f"Incompatible pair or max_nodes exceeded: {pair}")
                result.append((a, b, row["same"]))
            except (OSError, TypeError, ValueError) as error:
                raise ValueError(f"{labels}:{number}: {error}") from error
    if not result:
        raise ValueError(f"{labels}: expected at least one labeled pair")
    return result


def _ratio(hits: int, total: int) -> str:
    """Format a metric without treating an undefined ratio as zero.

    Args:
        hits: True positives.
        total: Predicted or actual positives.

    Returns:
        Decimal metric or an explicit undefined marker.
    """
    return f"{hits / total:.6f}" if total else "undefined"


def calibrate(report: Path, labels: Path, limit: int, engine: Engine) -> None:
    """Print precision, recall and the first eligible maximum-recall setting.

    Args:
        report: JSON report relative to the original scan directory.
        labels: JSON Lines file with judgments for reported pairs.
        limit: Maximum normalized node count per measured unit.
        engine: Distance backend shared across the grid.
    """
    judgments = _judgments(report, labels, limit)
    positives = sum(same for _, _, same in judgments)
    best_hits = 0
    choice = None
    print("name_weight threshold precision recall")
    for weight in (0.0, 0.25, 0.5, 0.75, 1.0):
        distances = [
            (compare(a, b, weight, engine=engine).distance, same) for a, b, same in judgments
        ]
        for step in range(1, 11):
            threshold = step / 20
            predicted = [same for distance, same in distances if distance <= threshold]
            hits = sum(predicted)
            print(f"{weight:.2f} {threshold:.2f}", _ratio(hits, len(predicted)), _ratio(hits, positives))
            if hits > best_hits and hits / len(predicted) >= 0.8:
                best_hits = hits
                choice = weight, threshold
    if choice:
        print(f"name_weight: {choice[0]}\nthreshold: {choice[1]}")
