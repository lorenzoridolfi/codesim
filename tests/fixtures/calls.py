"""Call two different services with the same structure."""

class Repository(set[str]):
    """Store keys."""

    def save(self, key: str) -> None:
        """Store one key.

        Args:
            key: Identifier to retain.
        """
        self.add(key)


class Cache(set[str]):
    """Cache keys."""

    def delete(self, key: str) -> None:
        """Remove an existing key.

        Args:
            key: Identifier to discard.
        """
        self.discard(key)


repository = Repository()
cache = Cache()


def persist(x: str) -> None:
    """Write a key to the repository.

    Args:
        x: Key to persist.
    """
    repository.save(x)


def evict(x: str) -> None:
    """Remove a key from the cache.

    Args:
        x: Key to evict.
    """
    cache.delete(x)
