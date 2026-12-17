"""Define two operations in their original order."""


class Counter:
    """Count individual steps."""

    def up(self, x: int) -> int:
        """Advance one step.

        Args:
            x: Current count.

        Returns:
            Incremented count.
        """
        return x + 1

    def down(self, x: int) -> int:
        """Go back one step.

        Args:
            x: Current count.

        Returns:
            Decremented count.
        """
        return x - 1
