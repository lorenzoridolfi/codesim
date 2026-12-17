"""Define the class after adding a method."""


class Store:
    """Store one integer.

    Attributes:
        value: Current stored integer.
    """

    def __init__(self, value: int) -> None:
        """Initialize the store.

        Args:
            value: Initial integer.
        """
        self.value = value

    def read(self) -> int:
        """Read the store.

        Returns:
            The current integer.
        """
        return self.value

    def reset(self) -> None:
        """Reset the stored integer to zero."""
        self.value = 0
