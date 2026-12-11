from fastapi.testclient import TestClient
from whisperer import git_lifecycle, repo
from whisperer.api import app
from whisperer.contracts import ErrorCode, WhispererError


def test_fetch_compare_keeps_a_single_repo_and_preserves_evidence(remote):
    source, git, _ = remote
    with TestClient(app) as client:
        registration = client.post("/repos", json={"source": "https://github.com/example/demo"})
        identifier = registration.json()["repo_id"]
        path = f"/repos/{identifier}"
        baseline = client.post(
            path + "/snapshots", json={"repo_id": identifier, "build_vectors": False},
        ).json()["snapshot_id"]
        options = {"baseline_snapshot_id": baseline}
        assert client.post(path + "/fetch-compare", json=options).json()["status"] == "unchanged"

        source.write_text("def compute(x, y):\n    return x * y\n\ndef run():\n    return compute(3)\n")
        git("commit", "-am", "Require another argument")
        revision = git("rev-parse", "HEAD")
        result = client.post(path + "/fetch-compare", json=options)
        assert result.status_code == 200
        comparison = result.json()
        assert comparison["status"] == "compared"
        latest = comparison["current_snapshot_id"]
        report = client.get("/reports/" + comparison["report_id"]).json()
        assert report["repo_id"] == identifier
        assert report["base_snapshot_id"] == baseline
        assert report["current_snapshot_id"] == latest
        finding = next(item for item in report["findings"] if item["rule_id"] == "S03")
        assert finding["base_evidence"] and finding["current_evidence"]
        assert client.get("/snapshots/" + latest).json()["base_sha"] == revision
        assert "compute(x, y)" in client.get(
            f"/snapshots/{latest}/source", params={"path": "example.py", "start": 1, "end": 1},
        ).json()["text"]
        assert client.post(path + "/fetch-compare", json={
            "baseline_snapshot_id": latest,
        }).json()["status"] == "unchanged"
        other = client.post("/repos", json={
            "source": "https://github.com/example/other",
        }).json()["repo_id"]
        assert client.post(f"/repos/{other}/fetch-compare", json=options).status_code == 400


def test_git_activity_records_observed_ref_changes_and_recovers(remote, monkeypatch):
    source, git, remote_uri = remote
    list_refs = repo.list_public_refs
    monkeypatch.setattr(repo, "list_public_refs", lambda registered: list_refs(
        registered.model_copy(update={"canonical_path_or_url": remote_uri}),
    ))

    with TestClient(app) as client:
        identifier = client.post("/repos", json={
            "source": "https://github.com/example/demo",
        }).json()["repo_id"]
        path = f"/repos/{identifier}/git-lifecycle"
        initial = client.post(path, json={"action": "check"}).json()
        assert initial["events"] == []
        assert initial["last_checked_at"]
        assert "refs" not in initial
        git("branch", "feature")
        git("tag", "v1")
        source.write_text(source.read_text() + "\n# revision\n")
        git("commit", "-am", "Update main")

        def unavailable(_registered):
            raise WhispererError(ErrorCode.UNAVAILABLE, "Network unavailable")

        working = repo.list_public_refs
        monkeypatch.setattr(repo, "list_public_refs", unavailable)
        offline = client.post(path, json={"action": "check"}).json()
        assert offline["error"] == "Network unavailable"
        assert offline["last_checked_at"] == initial["last_checked_at"]
        assert offline["events"] == []

        monkeypatch.setattr(repo, "list_public_refs", working)
        assert client.post(path, json={"action": "watch"}).json()["enabled"]
        git_lifecycle.poll_watches()
        events = client.get(path).json()["events"]
        assert {(event["ref"], event["action"]) for event in events} == {
            ("refs/heads/feature", "created"), ("refs/heads/main", "updated"),
            ("refs/tags/v1", "created"),
        }
        assert client.get("/git-lifecycle").json()["unread"] == 3
        assert client.post(path, json={"action": "pause"}).json()["enabled"] is False
        assert client.post(path, json={"action": "read"}).json()["unread"] == 0
        git("branch", "-D", "feature")
        deleted = client.post(path, json={"action": "check"}).json()
        assert deleted["events"][0]["action"] == "deleted"
        assert deleted["unread"] == 1
        assert client.post(path, json={"action": "check"}).json()["unread"] == 1
