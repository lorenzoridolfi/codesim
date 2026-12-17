"""Insert a single statement between equivalent operations."""


def original(x: int) -> int:
    """Compute the successor of a magnitude.

    Args:
        x: Signed input.

    Returns:
        Absolute value plus one.
    """
    y = abs(x)
    return y + 1


def changed(x: int) -> int:
    """Print the intermediate magnitude.

    Args:
        x: Signed input.

    Returns:
        Successor of the printed value.
    """
    y = abs(x)
    print(y)
    return y + 1
