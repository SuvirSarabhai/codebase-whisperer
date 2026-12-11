"""A bounded clone must never publish a partial checkout."""

import subprocess

import pytest
from whisperer import repo
from whisperer.contracts import ErrorCode, SnapshotMode, WhispererError


def test_managed_clone_enforces_disk_limit(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "fixture.py").write_text("answer = 42\n")
    for args in (("init",), ("add", "."), ("commit", "-m", "fixture")):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.test",
                *args,
            ],
            cwd=source,
            check=True,
            capture_output=True,
        )
    destination = tmp_path / "managed" / "repo"
    monkeypatch.setattr(repo, "MAX_CLONE_SIZE", 1)
    with pytest.raises(WhispererError) as error:
        repo._clone_public(source.as_uri(), destination)
    assert error.value.code == ErrorCode.UNPROCESSABLE
    assert not destination.exists()
    assert list(destination.parent.iterdir()) == []

    monkeypatch.setattr(repo, "MAX_CLONE_SIZE", 1024 * 1024)
    repo._clone_public(source.as_uri(), destination)
    assert (destination / ".git").is_dir()
    assert not (destination / "fixture.py").exists()

    subprocess.run(["git", "branch", "demo-feature"], cwd=source, check=True)
    branch_checkout = destination.with_name("branch-checkout")
    repo._clone_public(source.as_uri(), branch_checkout, "demo-feature")
    assert repo.describe_ref(branch_checkout, "HEAD") == "demo-feature"
    monkeypatch.setattr(repo, "MANAGED_ROOT", tmp_path / "records")
    snapshot, manifest, _ = repo.capture_snapshot(branch_checkout, "demo-feature", SnapshotMode.BASE)
    assert snapshot.mode == SnapshotMode.BASE
    assert [entry.relative_path for entry in manifest] == ["fixture.py"]
    branches = subprocess.check_output(
        ["git", "branch", "--list", "--format=%(refname:short)"], cwd=branch_checkout, text=True
    )
    assert branches.strip() == "demo-feature"
