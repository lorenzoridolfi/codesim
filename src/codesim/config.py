"""Compose and validate Hydra settings for all four commands."""

import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from hydra import compose, initialize_config_dir
from hydra.core.config_store import ConfigStore
from hydra.errors import HydraException
from omegaconf import DictConfig, OmegaConf, open_dict
from omegaconf.errors import OmegaConfBaseException
from yaml import YAMLError


@dataclass
class TED:
    """Select the tree edit distance implementation.

    Attributes:
        engine: Native Rust engine or the Python reference implementation.
    """

    engine: str


@dataclass
class WL:
    """Configure Weisfeiler–Lehman features.

    Attributes:
        iterations: Refinement rounds after initial labeling.
        dimensions_log2: Base-two logarithm of the number of columns.
    """

    iterations: int
    dimensions_log2: int


@dataclass
class Candidates:
    """Limit the neighbors retained by each search.

    Attributes:
        top_k: Maximum neighbors per unit and search.
        min_cosine: Inclusive lower bound on similarity.
    """

    top_k: int
    min_cosine: float


@dataclass
class Output:
    """Control the report format and length.

    Attributes:
        format: Output representation, text or json.
        max_differences: Maximum edit groups displayed per pair.
    """

    format: str
    max_differences: int


@dataclass
class NoEmbedding:
    """Select structural search alone."""


@dataclass
class UniXcoder(NoEmbedding):
    """Configure the default encoder.

    Attributes:
        model: Model and tokenizer identifier.
        batch_size: Maximum number of texts encoded together.
        device: Explicit CPU, MPS or automatic device selection.
        max_tokens: Total sequence length including special tokens.
    """

    model: str
    batch_size: int
    device: str
    max_tokens: int


@dataclass
class Settings:
    """Hold the effective settings for one invocation.

    Attributes:
        name_weight: Weight given to local identifier spelling.
        threshold: Largest distance eligible for publication in a scan.
        kind: Indexed category or all.
        language: Language to discover or all.
        min_nodes: Minimum tree size for indexing.
        max_nodes: Maximum tree size for exact measurement.
        ted: Tree edit distance engine.
        wl: Structural vector parameters.
        candidates: Neighbor selection limits.
        embedding: Selected encoder configuration.
        changed: Files and line ranges restricting publication.
        exclude: Relative glob patterns for discovery.
        jobs: Worker processes, with zero selecting all CPU cores.
        profile: Print stage and worker timings to standard error.
        cache_dir: External directory for vectors and model files.
        output: Report format and difference limit.
    """

    name_weight: float
    threshold: float
    kind: str
    language: str
    min_nodes: int
    max_nodes: int
    ted: TED
    wl: WL
    candidates: Candidates
    embedding: NoEmbedding
    changed: list[str]
    exclude: list[str]
    jobs: int
    profile: bool
    cache_dir: str
    output: Output

    def validate(self) -> None:
        """Check option domains and ranges after composition.

        Raises:
            ValueError: The named key contains an invalid value.
        """
        checks = {
            "name_weight": 0 <= self.name_weight <= 1,
            "threshold": 0 <= self.threshold <= 1,
            "kind": self.kind in {"all", "function", "method", "class"},
            "language": self.language in {"all", "python", "javascript", "typescript"},
            "min_nodes": self.min_nodes >= 0,
            "max_nodes": self.max_nodes >= 0,
            "ted.engine": self.ted.engine in {"rust", "python"},
            "wl.iterations": self.wl.iterations >= 0,
            "wl.dimensions_log2": 0 <= self.wl.dimensions_log2 < 63,
            "candidates.top_k": self.candidates.top_k >= 0,
            "candidates.min_cosine": -1 <= self.candidates.min_cosine <= 1,
            "jobs": self.jobs >= 0,
            "cache_dir": bool(self.cache_dir),
            "output.format": self.output.format in {"json", "text"},
            "output.max_differences": self.output.max_differences >= 0,
        }
        if isinstance(self.embedding, UniXcoder):
            checks.update({
                "embedding.device": self.embedding.device in {"auto", "cpu", "mps"},
                "embedding.model": bool(self.embedding.model),
                "embedding.batch_size": self.embedding.batch_size > 0,
                "embedding.max_tokens": 4 <= self.embedding.max_tokens <= 512,
            })
        for key, valid in checks.items():
            if not valid:
                raise ValueError(f"Invalid value for {key}")


@dataclass
class Sources:
    """Record where the effective options came from.

    Attributes:
        local: Local configuration path, or None if absent.
        overrides: Original arguments in application order.
        package: Whether package defaults were loaded.
    """

    local: str | None
    overrides: list[str]
    package: bool = True


def _cache_dir() -> str:
    """Locate the user cache without creating directories.

    Returns:
        Path to codesim within the platform cache directory.
    """
    if sys.platform == "darwin":
        root = Path.home() / "Library/Caches"
    elif os.name == "nt":
        root = Path(os.environ["LOCALAPPDATA"])
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return str(root / "codesim")


def _register_local(store: ConfigStore, path: Path) -> None:
    """Register the partial local layer separately from the primary config.yaml.

    Args:
        store: Hydra configuration registry.
        path: Local YAML file to interpret in memory.

    Raises:
        TypeError: The file does not contain a mapping at the root.
    """
    local = OmegaConf.load(path)
    if not isinstance(local, DictConfig):
        raise TypeError("Expected a mapping at the YAML root")
    for option in local.get("defaults", []):
        if isinstance(option, DictConfig) and "override embedding" in option:
            option["override /embedding"] = option.pop("override embedding")
    store.store(group="codesim_local", name="config", node=local)


def _typed(store: ConfigStore, args: list[str]) -> Settings:
    """Validate the composed options against the selected schema.

    Args:
        store: Registry of structured configuration schemas.
        args: Search paths and overrides for this composition.

    Returns:
        Resolved settings with the active embedding variant.

    Raises:
        TypeError: The schema failed to produce a settings instance.
        ValueError: An option is outside its allowed range.
    """
    raw = compose(config_name="config", overrides=args, return_hydra_config=True)
    group = raw.hydra.runtime.choices.embedding
    with open_dict(raw):
        del raw["hydra"]
    schema = store.load("codesim_schema.yaml").node
    schema.embedding = store.load(f"codesim_{group}.yaml").node
    result = OmegaConf.to_object(OmegaConf.merge(schema, raw))
    if not isinstance(result, Settings):
        raise TypeError("Invalid configuration schema")
    result.validate()
    return result


def load(overrides: list[str]) -> tuple[Settings, Sources]:
    """Compose package, working directory and command line layers in that order.

    Args:
        overrides: Hydra arguments in input order.

    Returns:
        Effective parameters and their sources.

    Raises:
        ValueError: The local layer or command line arguments are invalid.
    """
    path = Path.cwd() / ".codesim/config.yaml"
    sources = Sources(str(path) if path.exists() else None, overrides)
    store = ConfigStore.instance()
    store.store(name="codesim_schema", node=Settings)
    store.store(name="codesim_none", node=NoEmbedding)
    store.store(name="codesim_unixcoder", node=UniXcoder)
    OmegaConf.register_new_resolver("codesim_cache", _cache_dir, replace=True)
    search = []
    if path.parent.is_dir():
        search.append(f'hydra.searchpath=["{path.parent.as_uri()}"]')
    with initialize_config_dir(config_dir=str(Path(__file__).with_name("conf")), version_base="1.3"):
        origin = "overrides"
        try:
            if sources.local:
                origin = sources.local
                _register_local(store, path)
                local = _typed(store, search)
                if not overrides:
                    return local, sources
                origin = "overrides"
            return _typed(store, search + overrides), sources
        except (HydraException, OmegaConfBaseException, YAMLError, ValueError, TypeError) as error:
            raise ValueError(f"{origin}: {error}") from error
        finally:
            store.repo.pop("codesim_local", None)


def show(settings: Settings, sources: Sources) -> str:
    """Display the values used by the command.

    Args:
        settings: Composed settings.
        sources: Layers found at startup.

    Returns:
        YAML document with source information in comments.
    """
    path = Path.cwd() / ".codesim/config.yaml"
    local = sources.local or f"{path} (absent)"
    args = " ".join(sources.overrides) or "absent"
    return (
        f"# package: present\n# local: {local}\n# overrides: {args}\n"
        + OmegaConf.to_yaml(asdict(settings))
    )
