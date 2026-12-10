"""A bounded clone must never publish a partial checkout."""

import subprocess

import pytest
from whisperer import repo
from whisperer.contracts import ErrorCode, WhispererError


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
