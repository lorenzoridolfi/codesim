"""Recompute labeled pairs from source and evaluate the calibration grid."""

import json
from pathlib import Path

from codesim.classes import compare
from codesim.native import Engine
from codesim.normalize import analyze
from codesim.units import Unit

type Location = tuple[str, int]
type Pair = tuple[Location, Location]
type Judgment = tuple[Unit, Unit, bool]


def _location(value: object) -> Location:
    """Read the portion of a report endpoint used by a label.

    Args:
        value: Decoded endpoint from the report or labels.

    Returns:
        Relative file and one-based declaration line.

    Raises:
        TypeError: The endpoint is not an object.
        ValueError: The endpoint does not identify a source definition.
    """
    if not isinstance(value, dict):
        raise TypeError("Expected an endpoint with file and start")
    name, start = value.get("file"), value.get("start")
    if not isinstance(name, str) or not name or Path(name).is_absolute() or ".." in Path(name).parts:
        raise ValueError(f"Expected a scan-relative file: {name}")
    if not isinstance(start, int) or isinstance(start, bool) or start < 1:
        raise ValueError(f"{name}: invalid start line: {start}")
    return name, start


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


def _resolve(location: Location, files: dict[str, dict[int, Unit]]) -> Unit:
    """Parse each labeled file once in the original scan directory.

    Args:
        location: Source path and declaration line.
        files: Units previously extracted by file and starting line.

    Returns:
        The exact definition referenced in the report.

    Raises:
        ValueError: The file has a syntax error or the definition is missing.
    """
    name, start = location
    if name not in files:
        units, error = analyze(Path.cwd(), Path(name))
        if error:
            raise ValueError(f"{name}:{error}: syntax error")
        files[name] = {unit.start: unit for unit in units}
    if start not in files[name]:
        raise ValueError(f"No definition starting at {name}:{start}")
    return files[name][start]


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
    files: dict[str, dict[int, Unit]] = {}
    result = []
    with labels.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
                pair = _pair(row)
                if pair not in available:
                    raise ValueError(f"Pair {pair} missing from {report}")
                if not isinstance(row.get("same"), bool):
                    raise TypeError(f"Pair {pair} requires a boolean same")
                a, b = (_resolve(location, files) for location in pair)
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
