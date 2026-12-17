"""Select neighbors in row blocks and merge the two search directions."""

from dataclasses import dataclass
from heapq import nlargest

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix

from codesim.config import Settings
from codesim.units import Unit

type Pair = tuple[int, int]


@dataclass
class Candidate:
    """Keep both endpoints and the evidence for a candidate.

    Attributes:
        a: First unit in presentation order.
        b: Second unit in presentation order.
        wl_cosine: Structural similarity.
        found_by: Searches that independently retained the pair.
        embedding_cosine: Learned similarity when enabled.
    """

    a: Unit
    b: Unit
    wl_cosine: float
    found_by: list[str]
    embedding_cosine: float | None = None


def _eligible(a: Unit, b: Unit, threshold: float) -> bool:
    """Apply compatibility and the tree size lower bound.

    Args:
        a: Query unit.
        b: Possible neighbor.
        threshold: Maximum normalized distance.

    Returns:
        True if the pair can still qualify.
    """
    return a.compatible(b) and abs(a.nodes - b.nodes) / (a.nodes + b.nodes) <= threshold


def _neighbors(
    index: int, scores: NDArray[np.float64], units: list[Unit], settings: Settings
) -> list[int]:
    """Rank eligible cosine scores, breaking ties by identity order.

    Args:
        index: Query row.
        scores: Similarities to all indexed units.
        units: Units in identity order.
        settings: Neighborhood and size limits.

    Returns:
        Selected neighbor indices in decreasing similarity order.
    """
    candidates = (
        int(j) for j in np.flatnonzero(scores >= settings.candidates.min_cosine)
        if j != index and _eligible(units[index], units[j], settings.threshold)
    )
    return nlargest(settings.candidates.top_k, candidates, key=lambda j: (scores[j], -j))


type Dense = NDArray[np.float64]


def search(
    units: list[Unit], matrix: csr_matrix | Dense | None, settings: Settings
) -> dict[Pair, float]:
    """Merge both directions without retaining a full square product.

    Args:
        units: Definitions in identity order.
        matrix: Structural or learned vectors, or None for a disabled search.
        settings: Neighbor selection parameters.

    Returns:
        Unique ordered index pairs and their cosine scores.
    """
    found: dict[Pair, float] = {}
    if matrix is None:
        return found
    for start in range(0, len(units), 128):
        if isinstance(matrix, csr_matrix):
            block = (matrix[start:start + 128] @ matrix.T).toarray()
        else:
            block = matrix[start:start + 128] @ matrix.T
        np.clip(block, -1.0, 1.0, out=block)
        for i, scores in enumerate(block, start):
            for j in _neighbors(i, scores, units, settings):
                found[min(i, j), max(i, j)] = float(scores[j])
    return found


def select(
    units: list[Unit], matrix: csr_matrix, settings: Settings, direct: bool,
    embeddings: Dense | None = None,
) -> list[Candidate]:
    """Merge search results or compute scores for an explicit pair.

    Args:
        units: Indexed units or explicit endpoints in input order.
        matrix: Normalized structural vectors.
        settings: Candidate filters.
        direct: Bypass neighborhood selection.
        embeddings: Optional normalized encoder output.

    Returns:
        Each selected pair once with scores for every active search.
    """
    wl = {} if direct else search(units, matrix, settings)
    learned = {} if direct else search(units, embeddings, settings)
    indices = [(0, 1)] if direct else sorted(wl.keys() | learned.keys())
    result = []
    for i, j in indices:
        origins = [name for name, hits in (("wl", wl), ("embedding", learned)) if (i, j) in hits]
        cosine = wl.get((i, j))
        if cosine is None:
            cosine = min(1.0, float(matrix[i].multiply(matrix[j]).sum()))
        score = learned.get((i, j))
        if embeddings is not None and score is None:
            score = float(np.clip(embeddings[i] @ embeddings[j], -1, 1))
        result.append(Candidate(units[i], units[j], cosine, origins, score))
    return result
