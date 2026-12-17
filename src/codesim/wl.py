"""Build sparse Weisfeiler–Lehman vectors and weight them across a corpus."""

import json
import math
from collections import Counter, defaultdict
from hashlib import blake2b

import numpy as np
from scipy.sparse import csr_matrix

from codesim.cache import Cache
from codesim.config import Settings
from codesim.units import Node, Unit

type Features = dict[int, float]


def _digest(*parts: bytes) -> bytes:
    """Frame each component before hashing.

    Args:
        *parts: Components in hash input order.

    Returns:
        A stable eight-byte label.
    """
    result = blake2b(digest_size=8)
    for part in parts:
        result.update(len(part).to_bytes(8))
        result.update(part)
    return result.digest()


def _labels(nodes: list[Node], iterations: int) -> Counter[bytes]:
    """Count all labels, including the initial state and each refinement round.

    Args:
        nodes: Nodes of a complete normalized tree.
        iterations: Number of simultaneous label updates.

    Returns:
        Label frequencies before reducing the hash dimension.
    """
    labels = {
        n: _digest(n.kind.encode(), b"local" if n.spelling else n.value.encode())
        for n in nodes
    }
    counts = Counter(labels.values())
    for _ in range(iterations):
        labels = {
            n: _digest(labels[n], *sorted(labels[c] for c in n.children))
            for n in nodes
        }
        counts.update(labels.values())
    return counts


def features(tree: Node, settings: Settings) -> Features:
    """Apply term frequency and spelling weights before merging collisions.

    Args:
        tree: Complete normalized unit tree.
        settings: WL parameters and spelling weight.

    Returns:
        Sublinear term frequencies by column, independent of the corpus.
    """
    nodes = list(tree.walk())
    counts = _labels(nodes, settings.wl.iterations)
    names = Counter(
        _digest(b"spelling", n.spelling.encode())
        for n in nodes if settings.name_weight and n.spelling
    )
    vector: defaultdict[int, float] = defaultdict(float)
    for terms, weight in ((counts, 1.0), (names, settings.name_weight)):
        for label, count in terms.items():
            column = int.from_bytes(label) % (1 << settings.wl.dimensions_log2)
            vector[column] += weight * (1 + math.log(count))
    return dict(vector)


def _row(unit: Unit, settings: Settings, cache: Cache | None) -> Features:
    """Identify the ordered tree by labels and arity, independent of position.

    Args:
        unit: Definition being indexed.
        settings: Parameters that contribute to the vector key.
        cache: Persistent storage or None for direct calculation.

    Returns:
        Sublinear frequencies before corpus weighting.
    """
    if cache is None:
        return features(unit.tree, settings)
    digest = blake2b()
    params = settings.name_weight, settings.wl.iterations, settings.wl.dimensions_log2
    digest.update(json.dumps(params).encode())
    for node in unit.tree.walk():
        spelling = node.spelling if settings.name_weight else ""
        digest.update(json.dumps((node.kind, node.value, spelling, len(node.children))).encode())
    key = f"wl:{digest.hexdigest()}"
    stored = cache.read(key)
    if stored is not None:
        return {int(index): value for index, value in json.loads(stored).items()}
    result = features(unit.tree, settings)
    cache.write(key, result)
    return result


def vectors(units: list[Unit], settings: Settings, cache: Cache | None = None) -> csr_matrix:
    """Recompute inverse document frequency and L2-normalize each row.

    Args:
        units: Corpus in index order.
        settings: Vectorization settings.
        cache: Storage for individual unit features.

    Returns:
        Sparse matrix with one unit-length row per definition.
    """
    rows = [_row(unit, settings, cache) for unit in units]
    df = Counter(index for row in rows for index in row)
    indices: list[int] = []
    values: list[float] = []
    offsets = [0]
    for row in rows:
        weighted = np.array([
            count * (1 + math.log((1 + len(rows)) / (1 + df[index])))
            for index, count in row.items()
        ])
        indices.extend(row)
        values.extend(weighted / np.linalg.norm(weighted))
        offsets.append(len(indices))
    return csr_matrix(
        (values, indices, offsets), shape=(len(rows), 1 << settings.wl.dimensions_log2)
    )
