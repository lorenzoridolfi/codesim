"""Encode prepared source with UniXcoder and reuse unchanged embeddings."""

import json
from collections.abc import Iterator
from hashlib import blake2b
from itertools import batched

import numpy as np
import torch
from transformers import RobertaModel, RobertaTokenizer

from codesim.cache import Cache
from codesim.candidates import Dense
from codesim.config import UniXcoder
from codesim.units import Unit


def _tokens(tokenizer: RobertaTokenizer, source: str, limit: int) -> tuple[list[int], bool]:
    """Reserve four positions for the encoder-only input format.

    Args:
        tokenizer: Tokenizer distributed with the model.
        source: Unit text with local names replaced.
        limit: Maximum length including special tokens.

    Returns:
        Token IDs and whether any content was discarded.

    Raises:
        TypeError: The tokenizer returned a scalar for a sequence of tokens.
    """
    content = tokenizer.tokenize(source)
    tokens = ["<s>", "<encoder-only>", "</s>", *content[:limit - 4], "</s>"]
    ids = tokenizer.convert_tokens_to_ids(tokens)
    if isinstance(ids, int):
        raise TypeError("Expected a sequence of token IDs")
    return ids, len(content) > limit - 4


def _encode(
    texts: list[str], settings: UniXcoder, cache: Cache, device: str
) -> Iterator[tuple[list[float], bool]]:
    """Run bidirectional attention and pool only unpadded tokens.

    Args:
        texts: Prepared inputs missing from the cache.
        settings: Model and batching parameters.
        cache: Owner of the external model directory.
        device: Available inference device.

    Yields:
        Unit-length vectors and truncation flags in input order.
    """
    tokenizer = RobertaTokenizer.from_pretrained(settings.model, cache_dir=cache.model_path)
    model = RobertaModel.from_pretrained(
        settings.model, cache_dir=cache.model_path, is_decoder=False
    ).to(device)
    model.eval()
    for batch in batched(texts, settings.batch_size):
        rows = [_tokens(tokenizer, text, settings.max_tokens) for text in batch]
        width = max(len(ids) for ids, _ in rows)
        pad = tokenizer.pad_token_id
        ids = torch.tensor(
            [row + [pad] * (width - len(row)) for row, _ in rows], device=device
        )
        mask = ids.ne(pad)
        with torch.inference_mode():
            hidden = model(input_ids=ids, attention_mask=mask).last_hidden_state
            pooled = (hidden * mask.unsqueeze(-1)).sum(1) / mask.sum(1, keepdim=True)
            vectors = torch.nn.functional.normalize(pooled, dim=1).cpu().tolist()
        for vector, (_, truncated) in zip(vectors, rows, strict=True):
            yield vector, truncated


def vectors(units: list[Unit], settings: UniXcoder, cache: Cache) -> Dense:
    """Collect cached and newly encoded rows in the original unit order.

    Args:
        units: Definitions to annotate with truncation flags.
        settings: Active UniXcoder group.
        cache: Persistent vector and model storage.

    Returns:
        Dense matrix of normalized embeddings.

    Raises:
        ValueError: MPS was explicitly selected but is unavailable.
    """
    device = settings.device
    if device == "auto":
        device = "mps" if torch.backends.mps.is_available() else "cpu"
    if device == "mps" and not torch.backends.mps.is_available():
        raise ValueError("embedding.device=mps is unavailable")

    keys = []
    missing: dict[str, str] = {}
    results: dict[str, tuple[list[float], bool]] = {}
    for unit in units:
        digest = blake2b(unit.text.encode()).hexdigest()
        key = f"embedding:{settings.model}:{settings.max_tokens}:{digest}"
        keys.append(key)
        stored = cache.read(key)
        if stored is None:
            missing[key] = unit.text
        else:
            results[key] = json.loads(stored)
    if missing:
        encoded = _encode(list(missing.values()), settings, cache, device)
        for key, result in zip(missing, encoded, strict=True):
            results[key] = result
            cache.write(key, result)
    rows = []
    for unit, key in zip(units, keys, strict=True):
        row, unit.truncated = results[key]
        rows.append(row)
    return np.asarray(rows, dtype=np.float64)
