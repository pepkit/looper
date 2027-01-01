"""Test that an HTTP API request reaches looper."""

import pytest
from fastapi.testclient import TestClient

from looper.api import stdout_redirects


@pytest.fixture
def client():
    from looper.api.main import app

    yield TestClient(app)
    stdout_redirects.disable_proxy()


@pytest.fixture
def looper_config(tmp_path):
    """A 3-sample project whose config sets a limit of 2."""
    (tmp_path / "samples.csv").write_text("sample_name\na\nb\nc\n")
    (tmp_path / "pep.yaml").write_text(
        "pep_version: 2.1.0\nsample_table: samples.csv\n"
    )
    (tmp_path / "piface.yaml").write_text(
        "pipeline_name: demo\n"
        "sample_interface:\n"
        "  command_template: echo {sample.sample_name}\n"
    )
    config = tmp_path / "looper.yaml"
    config.write_text(
        "pep_config: pep.yaml\noutput_dir: out\n"
        "pipeline_interfaces: [piface.yaml]\ncli:\n  run:\n    limit: 2\n"
    )
    return config


def _job(client, body):
    response = client.post("/", json=body)
    assert response.status_code == 202, response.text
    return client.get(f"/status/{response.json()['job_id']}").json()


@pytest.mark.parametrize("options, n_samples", [({}, 2), ({"limit": 1}, 1)])
def test_request_runs_its_command(client, looper_config, options, n_samples):
    body = {"run": {"config": str(looper_config), "dry_run": True, **options}}
    job = _job(client, body)
    assert job["status"] == "completed", job
    scripts = list((looper_config.parent / "out" / "submission").glob("*.sub"))
    assert len(scripts) == n_samples


def test_failed_run_is_reported(client, tmp_path):
    job = _job(client, {"run": {"config": str(tmp_path / "missing.yaml")}})
    assert job["status"] == "failed"


@pytest.mark.parametrize("body", [{}, {"run": {"limt": 1}}, {"run": {}, "check": {}}])
def test_unclear_requests_are_rejected(client, body):
    assert client.post("/", json=body).status_code == 422
