"""Compare a function and a method with the same body."""


def calculate(x: int) -> int:
    """Double the input.

    Args:
        x: Original value.

    Returns:
        Twice the supplied value.
    """
    return 2 * x


class Calculator:
    """Expose the same calculation as a static method."""

    @staticmethod
    def double(x: int) -> int:
        """Multiply by two.

        Args:
            x: Operand.

        Returns:
            Doubled operand.
        """
        return 2 * x
