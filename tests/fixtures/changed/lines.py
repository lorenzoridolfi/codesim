"""Select a line inside one of three compatible definitions."""


def first(x: int) -> int:
    """Advance one position.

    Args:
        x: Previous position.

    Returns:
        Next position.
    """
    return x + 1


def second(y: int) -> int:
    """Advance two positions.

    Args:
        y: Previous position.

    Returns:
        Position after two steps.
    """
    return y + 2


def third(z: int) -> int:
    """Advance three positions.

    Args:
        z: Previous position.

    Returns:
        Position after three steps.
    """
    return z + 3
