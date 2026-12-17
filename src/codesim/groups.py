"""Build connected components from published edges."""

from collections import defaultdict
from collections.abc import Iterable

from codesim.candidates import Candidate
from codesim.units import Key


def components(pairs: Iterable[Candidate]) -> list[list[str]]:
    """Group connected identities in path, line and name order.

    Args:
        pairs: Measured pairs retained for publication.

    Returns:
        Ordered lists of unit references, one per connected component.
    """
    neighbors: defaultdict[Key, set[Key]] = defaultdict(set)
    names = {}
    for pair in pairs:
        a, b = pair.a, pair.b
        neighbors[a.key].add(b.key)
        neighbors[b.key].add(a.key)
        names[a.key], names[b.key] = a.reference, b.reference
    groups = []
    seen: set[Key] = set()
    for start in sorted(neighbors):
        if start in seen:
            continue
        pending = {start}
        group = set()
        while pending:
            item = pending.pop()
            group.add(item)
            pending.update(neighbors[item] - group)
        seen.update(group)
        groups.append([names[item] for item in sorted(group)])
    return groups
