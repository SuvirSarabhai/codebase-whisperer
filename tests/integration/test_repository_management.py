import subprocess
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from fastapi.testclient import TestClient
from whisperer import repo, service
from whisperer.api import app


def test_index_conflict_and_release(tmp_path, monkeypatch):
    monkeypatch.setattr(repo, "MANAGED_ROOT", tmp_path)
    started = Event()
    finish = Event()

    def blocked_build(request):
        started.set()
        assert finish.wait(10)
        raise service.WhispererError(service.ErrorCode.UNPROCESSABLE, "Test index failure")

    monkeypatch.setattr(service, "_build_index", blocked_build)
    first = "repo_" + "1" * 16
    second = "repo_" + "2" * 16
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as workers:
        index = workers.submit(client.post, f"/repos/{first}/snapshots", json={"repo_id": first})
        try:
            assert started.wait(10)
            assert client.get("/indexing").json() == {"busy": True, "repo_id": first}
            # CLI builds live in another process, where there is no active in-memory ID.
            monkeypatch.setattr(service, "_indexing_repo", None)
            assert client.get("/indexing").json() == {"busy": True, "repo_id": None}
            for identifier in (first, second):
                conflict = client.post(f"/repos/{identifier}/snapshots", json={"repo_id": identifier})
                assert conflict.status_code == 409
                assert "Wait for it to finish" in conflict.json()["message"]
            assert client.delete(f"/repos/{second}").status_code == 409
        finally:
            finish.set()
        assert index.result(timeout=10).status_code == 422
        assert client.get("/indexing").json() == {"busy": False, "repo_id": None}
        assert client.post(f"/repos/{second}/snapshots", json={"repo_id": second}).status_code == 422


def test_remove_repository_keeps_checkout_and_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(repo, "MANAGED_ROOT", tmp_path / "storage")
    checkout = tmp_path / "demo"
    checkout.mkdir()
    source = checkout / "demo.py"
    source.write_text("answer = 42\n", encoding="utf-8")
    for args in (["init"], ["add", "demo.py"], ["commit", "-m", "fixture"]):
        subprocess.run(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", *args],
            cwd=checkout, capture_output=True, check=True,
        )
    with TestClient(app) as client:
        registration = client.post("/repos", json={"source": str(checkout)})
        assert registration.status_code == 201
        identifier = registration.json()["repo_id"]
        builds = client.post(
            f"/repos/{identifier}/snapshots",
            json={"repo_id": identifier, "mode": "base", "build_vectors": False},
        )
        assert builds.status_code == 201
        snapshot = builds.json()["snapshot_id"]
        assert client.delete(f"/repos/{identifier}").json()["status"] == "removed"
        assert client.get(f"/repos/{identifier}").status_code == 404
        assert client.delete(f"/repos/{identifier}").status_code == 404
        assert client.delete("/repos/invalid").status_code == 400
        assert client.get("/workspace").json()["repositories"] == []
        assert client.get(f"/snapshots/{snapshot}").status_code == 200
        assert source.read_text(encoding="utf-8") == "answer = 42\n"
