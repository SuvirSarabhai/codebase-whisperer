import os
from time import time

import pytest
from fastapi.testclient import TestClient
from whisperer import public_workspace, repo
from whisperer.api import app

PUBLIC_PROXY = {"X-Whisperer-Public": "1"}


@pytest.fixture
def guest_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("WHISPERER_PUBLIC_MODE", "1")
    monkeypatch.setenv("WHISPERER_GUEST_ROOT", str(tmp_path / "guests"))
    monkeypatch.setattr(repo, "MANAGED_ROOT", tmp_path / "private")
    return tmp_path


def test_public_analysis_isolated_from_other_guests_and_private_workspace(
    guest_storage, remote, monkeypatch,
):
    # The controlled remote fixture supplies Git objects and never executes target code.
    monkeypatch.setattr(repo, "MANAGED_ROOT", guest_storage / "private")
    source, git, _ = remote
    url = "https://whisperer.test"
    with (
        TestClient(app, base_url=url, headers=PUBLIC_PROXY) as first,
        TestClient(app, base_url=url, headers=PUBLIC_PROXY) as second,
    ):
        opened = first.get("/workspace")
        assert opened.status_code == 200
        assert opened.json()["public"] and not opened.json()["root"]
        assert all(option in opened.headers["Set-Cookie"] for option in (
            "HttpOnly", "Secure", "SameSite=lax", "Path=/",
        ))
        assert second.get("/workspace").json()["repositories"] == []
        assert first.cookies.get(public_workspace.COOKIE) != second.cookies.get(
            public_workspace.COOKIE
        )
        assert first.post("/repos", json={"source": str(source.parent)}).status_code == 400
        registered = first.post("/repos", json={"source": "https://github.com/example/demo"})
        identifier = registered.json()["repo_id"]
        base_path = f"/repos/{identifier}"
        capture = first.post(base_path + "/snapshots", json={"repo_id": identifier})
        assert capture.status_code == 201 and capture.json()["manifest"] == []
        baseline = capture.json()["snapshot_id"]
        assert not first.get(f"/snapshots/{baseline}").json()["retrieval_ready"]
        source.write_text("def compute(x, y):\n    return x * y\n\ndef run():\n    return compute(3)\n")
        git("commit", "-am", "Require another argument")
        comparison = first.post(base_path + "/fetch-compare", json={
            "baseline_snapshot_id": baseline,
        })
        assert comparison.status_code == 200
        report = comparison.json()["report_id"]
        assert first.get("/reports/" + report).json()["findings"][0]["rule_id"] == "S03"
        assert second.get("/workspace").json()["repositories"] == []
        assert second.get(base_path).status_code == 404
        assert second.get(f"/snapshots/{baseline}").status_code == 404
        assert second.get(f"/snapshots/{baseline}/source", params={
            "path": "example.py", "start": 1, "end": 1,
        }).status_code == 404
        assert second.get("/reports/" + report).status_code == 404
        assert first.post("/ask", json={}).status_code == 403
        assert first.post("/settings", json={}).status_code == 403
        assert first.delete(base_path).status_code == 403
        monkeypatch.setattr(public_workspace, "MAX_SNAPSHOTS", 2)
        assert first.post(base_path + "/snapshots", json={"repo_id": identifier}).status_code == 409
        monkeypatch.setattr(public_workspace, "MAX_REPOS", 1)
        assert first.post("/repos", json={"source": "https://github.com/example/other"}).status_code == 409
        assert not (guest_storage / "private").exists()


def test_public_mode_requires_isolation_and_limits_workspaces(guest_storage, monkeypatch):
    monkeypatch.setattr(public_workspace, "MAX_WORKSPACES", 1)
    with (
        TestClient(app, base_url="https://whisperer.test", headers=PUBLIC_PROXY) as first,
        TestClient(app, base_url="https://whisperer.test", headers=PUBLIC_PROXY) as second,
        TestClient(app) as direct,
    ):
        assert direct.get("/workspace").status_code == 503
        assert second.post("/repos", json={}).status_code == 401
        assert first.get("/workspace").status_code == 200
        identifier = first.cookies.get(public_workspace.COOKIE)
        assert second.get("/workspace").status_code == 429
        marker = guest_storage / "guests" / identifier / ".created"
        expired = time() - public_workspace.SESSION_AGE - 1
        os.utime(marker, (expired, expired))
        assert second.get("/workspace").status_code == 200
        assert not marker.exists()
        assert first.post("/repos", json={}).status_code == 401
