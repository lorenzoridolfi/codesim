"""Include a nested definition in its enclosing tree."""


def outer(x: int) -> int:
    """Delegate to the nested function.

    Args:
        x: Signed input.

    Returns:
        Input magnitude.
    """
    def inner(x: int) -> int:
        """Compute a magnitude.

        Args:
            x: Integer to normalize.

        Returns:
            Absolute value.
        """
        return abs(x)

    return inner(x)
