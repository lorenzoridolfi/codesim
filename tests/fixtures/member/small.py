"""Define the class before adding a method."""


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
