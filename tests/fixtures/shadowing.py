"""Contrast a shadowed parameter with a separately named local."""


def repeat(x: list[int]) -> list[int]:
    """Copy the input with a shadowed parameter.

    Args:
        x: Input values.

    Returns:
        Values in their original order.
    """
    return [x for x in x]


def split(x: list[int]) -> list[int]:
    """Copy the input with a distinct iteration variable.

    Args:
        x: Input values.

    Returns:
        A new list of the same values.
    """
    return [y for y in x]
