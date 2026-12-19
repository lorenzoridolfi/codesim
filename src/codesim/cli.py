"""Dispatch codesim commands and report failures at the command line."""

import os
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

from codesim.cache import Cache, open_cache
from codesim.calibrate import calibrate
from codesim.candidates import Candidate, Dense, select
from codesim.classes import compare
from codesim.config import Settings, UniXcoder, load, show
from codesim.discover import discover
from codesim.native import Engine
from codesim.normalize import AnalysisTimings, analyze
from codesim.report import Report, publish
from codesim.ted import EditTimings, Measurement
from codesim.units import Unit, unique
from codesim.wl import vectors

if sys.platform in {"darwin", "linux"}:
    import resource


def _stage(enabled: bool, name: str, start: float, details: str = "") -> None:
    """Write an elapsed wall time without mixing diagnostics into the report.

    Args:
        enabled: Whether profiling is active.
        name: Stage that has just finished.
        start: Monotonic start time of this stage.
        details: Counts or progress information.
    """
    if enabled:
        print(f"codesim {name}: wall={perf_counter() - start:.4f}s {details}".rstrip(),
              file=sys.stderr, flush=True)


def _scan(
    root: Path, settings: Settings, report: Report, timings: AnalysisTimings | None = None
) -> list[Unit]:
    """Index valid files and record syntax errors without interrupting the scan.

    Args:
        root: Scan directory.
        settings: File and unit filters.
        report: Destination for file counts and parse failures.
        timings: Optional file analysis counters.

    Returns:
        Eligible units in identity order.
    """
    start = perf_counter()
    paths = discover(root, settings.exclude, settings.language)
    _stage(settings.profile, "discovery", start, f"files={len(paths)}")
    start = perf_counter()
    report.stats.files = len(paths)
    index: list[Unit] = []
    for path in paths:
        units, error = analyze(root, path, timings)
        if error:
            report.skipped_files.append((path.as_posix(), error))
        index.extend(
            unit for unit in units
            if settings.kind in ("all", unit.kind)
            and unit.nodes >= settings.min_nodes
        )
    index.sort(key=lambda unit: unit.key)
    _stage(settings.profile, "index", start, f"units={len(index)}")
    return index


def _position(arg: str) -> tuple[Path, int, int | None]:
    """Parse numeric suffixes from the right, retaining colons in paths.

    Args:
        arg: FILE:LINE or FILE:LINE:COLUMN.

    Returns:
        Relative path, one-based line and optional character column.

    Raises:
        ValueError: The path or coordinates are invalid.
    """
    name, _, number = arg.rpartition(":")
    prefix, _, line = name.rpartition(":")
    column = None
    if prefix and line.isdecimal() and number.isdecimal():
        name, number, column = prefix, line, int(number)
    if not name or not number.isdecimal() or int(number) < 1 or column == 0:
        raise ValueError(f"Expected FILE:LINE or FILE:LINE:COLUMN: {arg}")
    return Path(os.path.relpath(Path(name).resolve())), int(number), column


def _offset(source: bytes, line: int, column: int) -> int:
    """Translate a public position into the parser's byte coordinates.

    Args:
        source: Original UTF-8 file.
        line: One-based line.
        column: One-based Unicode character column.

    Returns:
        Byte offset of the requested character.

    Raises:
        ValueError: The position is outside the source.
    """
    rows = source.split(b"\n", line)
    if line > len(rows):
        raise ValueError(f"Invalid line: {line}")
    text = rows[line - 1].removesuffix(b"\r").decode()
    if column > len(text):
        raise ValueError(f"Invalid column: {line}:{column}")
    return sum(len(row) + 1 for row in rows[:line - 1]) + len(text[:column - 1].encode())


def _innermost(units: list[Unit], line: int, offset: int | None, arg: str) -> Unit:
    """Select the only innermost definition covering a line or point.

    Args:
        units: All definitions in the file, before scan filters.
        line: Requested source line.
        offset: Byte position if a column was supplied.
        arg: Original location for diagnostics.

    Returns:
        The leaf of the matching containment chain.

    Raises:
        ValueError: The selection is empty or spans multiple branches.
    """
    if offset is None:
        matches = [u for u in units if u.start <= line <= u.end]
    else:
        matches = [u for u in units if u.span[0] <= offset < u.span[1]]
    parents = {span for u in matches for span in u.ancestors}
    return unique([u for u in matches if u.span not in parents], arg)


def _targets(
    args: list[str], report: Report, timings: AnalysisTimings | None = None
) -> list[Unit]:
    """Resolve each FILE:LINE[:COLUMN] to its innermost enclosing definition.

    Args:
        args: Two locations in display order.
        report: Destination for the distinct file count.
        timings: Optional file analysis counters.

    Returns:
        Units at positions A and B.

    Raises:
        ValueError: Invalid location, syntax error or incompatible pair.
    """
    files: dict[Path, tuple[bytes, list[Unit]]] = {}
    targets = []
    for arg in args:
        path, line, column = _position(arg)
        if path not in files:
            source = path.read_bytes()
            units, error = analyze(Path.cwd(), path, timings, source=source)
            if error:
                raise ValueError(f"{path}:{error}: syntax error")
            files[path] = source, units
        source, units = files[path]
        offset = None if column is None else _offset(source, line, column)
        targets.append(_innermost(units, line, offset, arg))
    if not targets[0].compatible(targets[1]):
        raise ValueError(f"Incompatible or nested units: {args}")
    report.stats.files = len(files)
    return targets


type PairResult = tuple[Measurement, EditTimings | None]


def _measure(
    pair: Candidate, weight: float, threshold: float, limit: int, profile: bool, engine: Engine
) -> PairResult:
    """Measure one candidate and prepare its explanation for publication.

    Args:
        pair: Selected pair in presentation order.
        weight: Local spelling weight.
        threshold: Maximum distance needing an explanation.
        limit: Maximum number of edit groups to return.
        profile: Measure worker times and peak memory.
        engine: Selected backend carrying this pair's input trees.

    Returns:
        Measurement ready to publish and the optional worker breakdown.
    """
    timings = EditTimings() if profile else None
    start = perf_counter() if profile else 0.0
    result = compare(pair.a, pair.b, weight, threshold, timings, engine).for_report(limit)
    if timings:
        timings.seconds = perf_counter() - start
        if sys.platform in {"darwin", "linux"}:
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            timings.peak_mib = peak / (1024**2 if sys.platform == "darwin" else 1024)
    return result, timings


def _pair_size(pair: Candidate) -> str:
    """Describe the two trees involved in a measurement.

    Args:
        pair: Candidate in presentation order.

    Returns:
        Both references and normalized node counts.
    """
    return f"{pair.a.reference} x {pair.b.reference} nodes={pair.a.nodes}x{pair.b.nodes}"


def _breakdown(name: str, records: list[EditTimings]) -> None:
    """Report cumulative worker seconds separately from coordinator wall time.

    Args:
        name: Pair category and size range, or the overall total.
        records: Completed measurements in the category.
    """
    total = EditTimings()
    for record in records:
        total.seconds += record.seconds
        total.indexing += record.indexing
        total.apted += record.apted
        total.calls += record.calls
        total.repeated += record.repeated
        total.repeats += record.repeats
        total.mapping += record.mapping
        total.mappings += record.mappings
        total.assignment += record.assignment
        total.matrix += record.matrix
    print(
        f"codesim {name}: pairs={len(records)} worker={total.seconds:.4f}s"
        f" indexing={total.indexing:.4f}s apted={total.apted:.4f}s calls={total.calls}"
        f" of_which_repeated={total.repeated:.4f}s repeats={total.repeats}"
        f" mapping={total.mapping:.4f}s mappings={total.mappings}"
        f" assignment={total.assignment:.6f}s matrix_inclusive={total.matrix:.4f}s",
        file=sys.stderr,
    )


def _profile_pairs(records: list[tuple[Candidate, EditTimings]]) -> None:
    """Identify expensive size ranges and the slowest measured pair.

    Args:
        records: Per-pair timings returned by the workers.
    """
    if not records:
        return
    buckets: defaultdict[tuple[str, int], list[EditTimings]] = defaultdict(list)
    bands = ("1-100", "101-300", "301-1000", "1001+")
    for pair, timing in records:
        kind = "class" if pair.a.kind == "class" else "function/method"
        size = max(pair.a.nodes, pair.b.nodes)
        band = sum(size > limit for limit in (100, 300, 1000))
        buckets[kind, band].append(timing)
    for (kind, band), entries in sorted(buckets.items()):
        _breakdown(f"{kind} nodes={bands[band]}", entries)
    _breakdown("total", [t for _, t in records])
    slowest, duration = max(records, key=lambda item: item[1].seconds)
    print(f"codesim slowest: {duration.seconds:.4f}s {_pair_size(slowest)}", file=sys.stderr)
    peaks = [t.peak_mib for _, t in records if t.peak_mib is not None]
    if peaks:
        print(f"codesim highest process peak RSS: {max(peaks):.1f} MiB", file=sys.stderr)


def _changed(entries: list[str], root: Path) -> dict[str, list[tuple[int, int]]]:
    """Interpret paths and ranges relative to the scan root.

    Args:
        entries: Paths optionally followed by a colon and a line range.
        root: Directory for resolving relative paths.

    Returns:
        Inclusive ranges grouped by relative path.

    Raises:
        ValueError: Invalid path or range.
    """
    ranges: dict[str, list[tuple[int, int]]] = {}
    for entry in entries:
        path, separator, interval = entry.rpartition(":")
        first, last = 1, sys.maxsize
        if separator:
            start, dash, end = interval.partition("-")
            if not dash or not start.isdecimal() or not end.isdecimal() or not 1 <= int(start) <= int(end):
                raise ValueError(f"changed: invalid range: {entry}")
            first, last = int(start), int(end)
        else:
            path = entry
        if not path:
            raise ValueError(f"changed: invalid file: {entry}")
        name = Path(os.path.relpath(root / path, root)).as_posix()
        ranges.setdefault(name, []).append((first, last))
    return ranges


def _touches(pair: Candidate, ranges: dict[str, list[tuple[int, int]]]) -> bool:
    """Check whether a change touches a pair.

    Args:
        pair: Selected candidate.
        ranges: Inclusive line ranges by path.

    Returns:
        True when either endpoint overlaps a range.
    """
    return any(
        first <= unit.end and unit.start <= last
        for unit in (pair.a, pair.b) for first, last in ranges.get(unit.file, [])
    )


def _worker_count(jobs: int, count: int) -> int:
    """Limit the requested worker count to the available comparisons.

    Args:
        jobs: Configured worker count or zero for automatic selection.
        count: Number of pairs to measure.

    Returns:
        Number of processes to start.

    Raises:
        ValueError: Automatic worker selection cannot determine the CPU count.
    """
    workers = jobs or os.cpu_count()
    if workers is None:
        raise ValueError("Cannot determine CPU count; specify jobs explicitly")
    return min(workers, count)


def _measure_scan(
    pairs: list[Candidate], settings: Settings, engine: Engine
) -> Iterator[tuple[Candidate, PairResult]]:
    """Keep at most one running and one queued comparison per worker.

    Args:
        pairs: Size-eligible scan candidates, scheduled largest first.
        settings: Process count, costs and publication limits.
        engine: Backend sharing a single dictionary across the scan.

    Yields:
        Each completed candidate with its measurement and optional timings.
    """
    count = len(pairs)
    workers = _worker_count(settings.jobs, count)
    pairs.sort(key=lambda pair: pair.a.nodes * pair.b.nodes)
    pending: dict[Future[PairResult], Candidate] = {}
    start = perf_counter()
    last_update = start
    if settings.profile:
        print(
            f"codesim measurement: workers={workers} pairs={count} first={_pair_size(pairs[-1])}",
            file=sys.stderr, flush=True,
        )
    with ProcessPoolExecutor(max_workers=workers) as pool:
        while pairs or pending:
            while pairs and len(pending) < 2 * workers:
                pair = pairs.pop()
                future = pool.submit(
                    _measure, pair, settings.name_weight, settings.threshold,
                    settings.output.max_differences, settings.profile, engine.pair(pair.a, pair.b),
                )
                pending[future] = pair
            done, _ = wait(pending, timeout=5 if settings.profile else None, return_when=FIRST_COMPLETED)
            for finished in done:
                yield pending.pop(finished), finished.result()
            if settings.profile and perf_counter() - last_update >= 5:
                last_update = perf_counter()
                completed = count - len(pending) - len(pairs)
                _stage(True, "progress", start, f"completed={completed}/{count}")


def _evaluate(
    pairs: list[Candidate], settings: Settings, direct: bool, report: Report, engine: Engine
) -> None:
    """Separate oversized units before scheduling eligible pairs.

    Args:
        pairs: Unique search candidates.
        settings: Size limits and measurement parameters.
        direct: Keep an explicit pair even above the threshold.
        report: Accumulator for measurements, omissions and counts.
        engine: Distance backend selected before indexing.
    """
    report.stats.candidate_pairs = len(pairs)
    tasks = []
    for pair in pairs:
        if max(pair.a.nodes, pair.b.nodes) > settings.max_nodes:
            report.not_measured.append(pair)
        else:
            tasks.append(pair)
    report.stats.measured_pairs = len(tasks)
    if not tasks:
        return
    if direct:
        result, timings = _measure(
            tasks[0], settings.name_weight, 1.0, settings.output.max_differences, settings.profile, engine
        )
        if timings:
            _profile_pairs([(tasks[0], timings)])
        report.pairs.append((tasks[0], result))
        return
    records = []
    for candidate, (measurement, timings) in _measure_scan(tasks, settings, engine):
        if timings:
            records.append((candidate, timings))
        if measurement.distance <= settings.threshold:
            report.pairs.append((candidate, measurement))
    _profile_pairs(records)


def _embeddings(
    families: dict[str, list[Unit]], settings: UniXcoder, cache: Cache
) -> dict[str, Dense]:
    """Load the encoder in the coordinator when its group is selected.

    Args:
        families: Nonempty corpora in index order.
        settings: Selected model and device.
        cache: External vector and model storage.

    Returns:
        Embeddings aligned with each family's structural vectors.

    Raises:
        ImportError: The encoder dependencies could not be imported.
        ValueError: Model loading or inference failed.
    """
    from codesim.embed import vectors as encode

    try:
        return {key: encode(units, settings, cache) for key, units in families.items()}
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        raise ValueError(f"embedding.model={settings.model}: {error}") from error


def _candidates(
    units: list[Unit], root: Path, direct: bool, settings: Settings
) -> list[Candidate]:
    """Run enabled searches while the external cache is open.

    Args:
        units: All indexed definitions or two explicit endpoints.
        root: Scan directory or working directory for explicit paths.
        direct: Bypass neighbor selection for an explicit pair.
        settings: Effective search and cache parameters.

    Returns:
        Unique pairs ready for measurement.

    Raises:
        ValueError: The selected encoder is unavailable.
    """
    protected = {Path(u.file).resolve().parent for u in units} if direct else {root}
    families: dict[str, list[Unit]] = defaultdict(list)
    for unit in units:
        families[unit.family].append(unit)
    with open_cache(Path(settings.cache_dir), protected) as cache:
        learned = {}
        if isinstance(settings.embedding, UniXcoder):
            start = perf_counter()
            try:
                learned = _embeddings(families, settings.embedding, cache)
            except ImportError as error:
                raise ValueError(f"Cannot load UniXcoder dependencies: {error}") from error
            _stage(settings.profile, "embedding vectors", start)
        start = perf_counter()
        matrices = {key: vectors(group, settings, cache) for key, group in families.items()}
        _stage(settings.profile, "WL vectors", start)
        start = perf_counter()
        pairs = [
            pair for key, group in families.items()
            for pair in select(group, matrices[key], settings, direct, learned.get(key))
        ]
        _stage(settings.profile, "candidate search", start, f"pairs={len(pairs)}")
        return pairs


def _run(args: list[str], direct: bool, settings: Settings) -> Report:
    """Coordinate extraction, search, measurement and ordering.

    Args:
        args: Scan path or two explicit locations.
        direct: Select direct comparison.
        settings: Validated invocation parameters.

    Returns:
        Ordered report with elapsed time and analysis counts.
    """
    start = perf_counter()
    engine = Engine(settings.ted.engine)
    report = Report()
    root = Path.cwd() if direct else Path(args[0]).resolve()
    ranges = {} if direct else _changed(settings.changed, root)
    analysis = AnalysisTimings() if settings.profile else None
    units = _targets(args, report, analysis) if direct else _scan(root, settings, report, analysis)
    if analysis:
        print(
            f"codesim analysis: parsing={analysis.parsing:.4f}s"
            f" normalization={analysis.normalization:.4f}s",
            file=sys.stderr, flush=True,
        )
    report.stats.units = len(units)
    pairs = _candidates(units, root, direct, settings)
    measure_start = perf_counter()
    _evaluate(pairs, settings, direct, report, engine)
    _stage(settings.profile, "measurement", measure_start,
           f"measured={report.stats.measured_pairs} oversized={len(report.not_measured)}")
    group_start = perf_counter()
    if ranges:
        _filter_changed(report, ranges)
    report.order()
    _stage(settings.profile, "filter+groups", group_start, f"reported={len(report.pairs)}")
    report.stats.seconds = perf_counter() - start
    return report


def _filter_changed(report: Report, ranges: dict[str, list[tuple[int, int]]]) -> None:
    """Restrict published results while keeping the full measurement counts.

    Args:
        report: Results before grouping.
        ranges: Nonempty selection of files and inclusive line ranges.
    """
    report.pairs = [(p, m) for p, m in report.pairs if _touches(p, ranges)]
    report.not_measured = [p for p in report.not_measured if _touches(p, ranges)]


def main() -> int:
    """Show help or version information, or run the selected command.

    Returns:
        One for an eligible match, zero for other successes and two for errors.
    """
    try:
        commands = {
            "show-config": (),
            "compare": ("FILE:LINE", "FILE:LINE"),
            "scan": ("PATH",),
            "calibrate": ("REPORT.json", "LABELS.jsonl"),
        }
        help_requested = sys.argv[1:] in (["-h"], ["--help"])
        if help_requested or sys.argv[1:] in (["-v"], ["--version"]):
            print(f"codesim {version('codesim')}")
            if help_requested:
                print("\nUsage:")
                for command, positionals in commands.items():
                    print("  codesim", command, *positionals, "[OVERRIDE ...]")
                print("  codesim -h | --help")
                print("  codesim -v | --version")
            return 0
        if len(sys.argv) < 2 or sys.argv[1] not in commands:
            raise ValueError(f"Usage: codesim {' | '.join(commands)}")
        command = sys.argv[1]
        count = len(commands[command])
        args = sys.argv[2:2 + count]
        if len(args) != count:
            raise ValueError(f"{command}: expected {count} positional arguments")
        start = perf_counter()
        settings, sources = load(sys.argv[2 + count:])
        if command == "show-config":
            print(show(settings, sources), end="")
            return 0
        if command == "calibrate":
            calibrate(Path(args[0]), Path(args[1]), settings.max_nodes, Engine(settings.ted.engine))
            return 0
        _stage(settings.profile, "configuration", start)
        report = _run(args, command == "compare", settings)
        publish_start = perf_counter()
        publish(report, settings, sources)
        _stage(settings.profile, "report", publish_start)
        _stage(settings.profile, "command", start)
        return int(any(m.distance <= settings.threshold for _, m in report.pairs))
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"codesim: {error}", file=sys.stderr)
        return 2
