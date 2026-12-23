"""Test for the looper.rerun template variable."""

from pathlib import Path

import pytest

from looper.cli_pydantic import main

PIPELINE_NAME = "flagtest"
TEMPLATE = (
    "echo {sample.sample_name} rerun={looper.rerun}"
    "{% if looper.rerun is defined and looper.rerun %} --resume{% endif %}"
)


@pytest.fixture
def tiny_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Write a one-sample project whose command template prints looper.rerun.

    Returns:
        Path to the looper config file.
    """
    (tmp_path / "samples.csv").write_text("sample_name\nfrog\n")
    (tmp_path / "pep.yaml").write_text(
        "pep_version: 2.0.0\nsample_table: samples.csv\n"
    )
    (tmp_path / "piface.yaml").write_text(
        f"pipeline_name: {PIPELINE_NAME}\n"
        f"sample_interface:\n  command_template: >\n    {TEMPLATE}\n"
    )
    config = tmp_path / ".looper.yaml"
    config.write_text(
        "pep_config: pep.yaml\noutput_dir: out\npipeline_interfaces:\n  - piface.yaml\n"
    )
    monkeypatch.chdir(tmp_path)
    return config


def _submitted_command(config: Path, args: list[str]) -> str:
    """Dry-run a looper command and return the one submission script written."""
    main(test_args=[args[0], "--config", str(config), "--dry-run", *args[1:]])
    scripts = list((config.parent / "out" / "submission").glob("*.sub"))
    assert len(scripts) == 1
    return scripts[0].read_text()


def _add_failed_flag(config: Path) -> None:
    """Mark the sample as failed, the way a pipeline would."""
    sample_dir = config.parent / "out" / "results_pipeline" / "frog"
    sample_dir.mkdir(parents=True)
    (sample_dir / f"{PIPELINE_NAME}_frog_failed.flag").touch()


def test_rerun_is_true_only_under_looper_rerun(tiny_project: Path):
    script = _submitted_command(tiny_project, ["run"])
    assert "rerun=False" in script
    assert "--resume" not in script

    _add_failed_flag(tiny_project)
    script = _submitted_command(tiny_project, ["rerun"])
    assert "rerun=True --resume" in script
