"""Publish ordered analysis results as text or JSON."""

import json
from dataclasses import asdict, dataclass, field

from codesim.candidates import Candidate
from codesim.config import Settings, Sources
from codesim.groups import components
from codesim.ted import Measurement
from codesim.units import Lines, Unit


@dataclass
class Stats:
    """Record counts before publication filters.

    Attributes:
        files: Discovered files including syntax errors.
        units: Indexed definitions.
        candidate_pairs: Unique pairs before the maximum size check.
        measured_pairs: Pairs measured exactly.
        seconds: Elapsed analysis time.
    """

    files: int = 0
    units: int = 0
    candidate_pairs: int = 0
    measured_pairs: int = 0
    seconds: float = 0.0


@dataclass
class Report:
    """Collect results and omissions for a single run.

    Attributes:
        stats: Analysis counts and elapsed time.
        skipped_files: Paths with the first invalid source line.
        pairs: Published candidates and their measurements.
        not_measured: Published pairs exceeding the size limit.
        groups: Connected components of the published pairs.
    """

    stats: Stats = field(default_factory=Stats)
    skipped_files: list[tuple[str, int]] = field(default_factory=list)
    pairs: list[tuple[Candidate, Measurement]] = field(default_factory=list)
    not_measured: list[Candidate] = field(default_factory=list)
    groups: list[list[str]] = field(default_factory=list)

    def order(self) -> None:
        """Order results independently of worker completion order."""
        self.pairs.sort(key=lambda p: (p[1].distance, p[0].a.key, p[0].b.key))
        self.not_measured.sort(key=lambda p: (p.a.key, p.b.key))
        self.skipped_files.sort()
        self.groups = components(pair for pair, _ in self.pairs)


def _location(unit: Unit) -> str:
    """Format an endpoint for the text report.

    Args:
        unit: Definition to locate.

    Returns:
        File, lines, qualified name and any token truncation indicator.
    """
    flag = " (truncated)" if unit.truncated else ""
    return f"{unit.location}-{unit.end}  {unit.name}{flag}"


def _range(lines: Lines) -> str:
    """Format an inclusive range.

    Args:
        lines: First and last line numbers.

    Returns:
        One number or two numbers separated by a dash.
    """
    return str(lines[0]) if lines[0] == lines[1] else f"{lines[0]}-{lines[1]}"


def _text_pair(pair: Candidate, result: Measurement) -> None:
    """Print a measured pair and the evidence for its distance.

    Args:
        pair: Endpoints and search origins.
        result: Distance and explanations for this pair.
    """
    print(f"{result.distance:.6g}  {_location(pair.a)}\n       {_location(pair.b)}")
    for change in result.differences:
        print(
            f"  - lines {_range(change.a_lines)} in A, {_range(change.b_lines)} in B: "
            f"{change.change} — {change.summary}"
        )
    if result.more_differences:
        print(f"  + {result.more_differences} more differences")
    if pair.a.kind == "class":
        for member in result.members:
            score = f"{member.distance:.6g}" if member.distance is not None else "unmatched"
            print(f"  {member.a or '—'} / {member.b or '—'}: {score}")
    if pair.found_by:
        print("  found by:", ", ".join(pair.found_by))


def text(report: Report) -> None:
    """Print changes by distance and identify omitted results.

    Args:
        report: Ordered analysis results.
    """
    for pair, result in report.pairs:
        _text_pair(pair, result)
    for index, group in enumerate(report.groups, 1):
        print(f"Group {index} ({len(group)} units): {', '.join(group)}")
    for pair in report.not_measured:
        scores = f"wl={pair.wl_cosine:.6g}"
        if pair.embedding_cosine is not None:
            scores += f" embedding={pair.embedding_cosine:.6g}"
        print(f"not_measured  {_location(pair.a)}  {_location(pair.b)}  {scores}")
    for path, line in report.skipped_files:
        print(f"skipped_files  {path}:{line}")


def _endpoint(unit: Unit) -> dict[str, object]:
    """Serialize the public fields of an endpoint.

    Args:
        unit: Unit referenced by the pair.

    Returns:
        Identity, location, category, size and truncation flag.
    """
    return {
        "file": unit.file, "start": unit.start, "end": unit.end,
        **({"column": unit.column} if unit.show_column else {}),
        "name": unit.name, "kind": unit.kind, "nodes": unit.nodes,
        "truncated": unit.truncated,
    }


def _candidate(pair: Candidate) -> dict[str, object]:
    """Describe a pair independently of exact measurement.

    Args:
        pair: Candidate from the active searches.

    Returns:
        Both endpoints and available cosine scores.
    """
    return {
        "a": _endpoint(pair.a), "b": _endpoint(pair.b),
        "wl_cosine": pair.wl_cosine, "embedding_cosine": pair.embedding_cosine,
    }


def _measured(pair: Candidate, result: Measurement) -> dict[str, object]:
    """Serialize the selected differences and all member matches.

    Args:
        pair: Candidate with search evidence.
        result: Exact measurement.

    Returns:
        JSON fields for a measured pair.
    """
    return {
        **_candidate(pair), "distance": result.distance, "found_by": pair.found_by,
        "truncated": pair.a.truncated or pair.b.truncated,
        "differences": [asdict(change) for change in result.differences],
        "more_differences": result.more_differences,
        "members": [asdict(member) for member in result.members],
    }


def publish(report: Report, settings: Settings, sources: Sources) -> None:
    """Write the ordered report to standard output.

    Args:
        report: Published results and omissions.
        settings: Effective parameters including the output format.
        sources: Configuration sources for the JSON report.
    """
    if settings.output.format == "text":
        text(report)
        return
    data = {
        "tool": "codesim", "version": "0.1.0-alpha", "parameters": asdict(settings),
        "config_sources": asdict(sources), "stats": asdict(report.stats),
        "skipped_files": [{"file": name, "line": line} for name, line in report.skipped_files],
        "pairs": [_measured(pair, result) for pair, result in report.pairs],
        "not_measured": [_candidate(pair) for pair in report.not_measured],
        "groups": report.groups,
    }
    print(json.dumps(data, ensure_ascii=False, allow_nan=False))
