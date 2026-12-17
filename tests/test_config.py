"""Exercise Hydra layers through the installed entry point."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from omegaconf import OmegaConf

CONFIG = Path(__file__).parent / "fixtures/config"
PROGRAM = Path(sys.executable).with_name("codesim")


def run_config(directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Inspect settings from the directory with the local layer.

    Args:
        directory: Working directory for show-config.
        *args: Hydra overrides.

    Returns:
        Completed process with captured output and status.
    """
    return subprocess.run(
        [PROGRAM, "show-config", *args], cwd=directory, capture_output=True, text=True, check=False
    )


def test_package_defaults() -> None:
    """Show the searched path and use package defaults without a local layer."""
    result = run_config(CONFIG)
    assert result.returncode == 0, result.stderr
    assert ".codesim/config.yaml (absent)" in result.stdout
    config = OmegaConf.create(result.stdout)
    assert config.threshold == 0.3
    assert config.language == "all"
    assert config.embedding.model == "microsoft/unixcoder-base"


def test_language() -> None:
    """Apply and validate the scan language at each configuration layer."""
    work = CONFIG.parents[2] / "tmp"
    work.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=work, prefix="language-selection-") as directory:
        root = Path(directory)
        local = root / ".codesim"
        local.mkdir()
        (local / "config.yaml").write_text("language: javascript\n")
        assert OmegaConf.create(run_config(root).stdout).language == "javascript"
        override = run_config(root, "language=typescript")
        assert OmegaConf.create(override.stdout).language == "typescript"
        invalid = run_config(root, "language=tsx")
        assert invalid.returncode == 2 and "language" in invalid.stderr


@pytest.mark.parametrize(("args", "value"), [((), 0.2), (("threshold=0.1",), 0.1)])
def test_precedence(args: tuple[str, ...], value: float) -> None:
    """Override only the selected values in each later layer.

    Args:
        args: Command line overrides.
        value: Expected threshold after composition.
    """
    result = run_config(CONFIG / "threshold", *args)
    assert result.returncode == 0, result.stderr
    config = OmegaConf.create(result.stdout)
    assert config.threshold == value
    assert config.wl.iterations == 3


def test_local_group() -> None:
    """Allow an explicit structural-only run over a project using UniXcoder."""
    result = run_config(CONFIG / "model")
    assert result.returncode == 0, result.stderr
    assert OmegaConf.create(result.stdout).embedding.model == "microsoft/unixcoder-base"
    disabled = run_config(CONFIG / "model", "embedding=none")
    assert disabled.returncode == 0, disabled.stderr
    assert OmegaConf.create(disabled.stdout).embedding == {}


@pytest.mark.parametrize(("directory", "key"), [("unknown-key", "thresholdd"), ("wrong-type", "threshold")])
def test_invalid_config(directory: str, key: str) -> None:
    """Reject invalid local settings even when overridden on the command line.

    Args:
        directory: Fixture containing the invalid setting.
        key: Expected key in the diagnostic.
    """
    result = run_config(CONFIG / directory, "threshold=0.1")
    assert result.returncode == 2, result.stderr
    assert ".codesim/config.yaml" in result.stderr
    assert key in result.stderr
