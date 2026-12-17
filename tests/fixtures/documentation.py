"""Vary comments and documentation without changing the computation."""


def first() -> int:
    """Provide the initial count.

    Returns:
        One item.
    """
    return 1  # Starting count.


def second() -> int:
    # This comment precedes the docstring.
    """Provide the multiplicative identity.

    Returns:
        The integer one.
    """
    return 1
