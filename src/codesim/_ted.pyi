"""Native operations on postorder kind, value, spelling and parent columns."""

type Columns = tuple[list[int], list[int], list[int], list[int]]
type Mapping = list[tuple[int | None, int | None]]

def distance(a: Columns, b: Columns, weight: float) -> float:
    """Compute the raw cost without recovering an edit mapping.

    Args:
        a: Source columns.
        b: Target columns.
        weight: Contribution of local spelling.

    Returns:
        Edit cost in units of one insertion.

    Raises:
        ValueError: Invalid tree, unsupported weight or failed computation.
    """

def distance_with_mapping(a: Columns, b: Columns, weight: float) -> tuple[float, Mapping]:
    """Recover optimal edits using zero-based indices and None for a missing node.

    Args:
        a: Source columns.
        b: Target columns.
        weight: Contribution of local spelling.

    Returns:
        Raw distance and edit pairs in postorder coordinates.

    Raises:
        ValueError: Invalid tree, unsupported weight or failed computation.
    """

def measure(
    a: Columns, b: Columns, weight: float, size: int, threshold: float
) -> tuple[float, Mapping, float | None]:
    """Recover edits only when the normalized cost qualifies.

    Args:
        a: Source columns.
        b: Target columns.
        weight: Contribution of local spelling.
        size: Divisor used for the threshold comparison.
        threshold: Inclusive limit on normalized distance.

    Returns:
        Raw distance, edit pairs and mapping seconds, or None for skipped recovery.

    Raises:
        ValueError: Invalid input, unsupported precision or failed computation.
    """
