"""Provide two units exceeding the configured maximum size."""


def first(x: int) -> int:
    """Advance a counter.

    Args:
        x: Initial count.

    Returns:
        Next count.
    """
    return x + 1


def second(x: int) -> int:
    """Advance a counter twice.

    Args:
        x: Initial count.

    Returns:
        Count after both steps.
    """
    return x + 2
