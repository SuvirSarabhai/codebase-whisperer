import subprocess

import pytest
from whisperer import repo


@pytest.fixture
def remote(tmp_path, monkeypatch):
    monkeypatch.setattr(repo, "MANAGED_ROOT", tmp_path / "storage")
    monkeypatch.setattr("whisperer.api.poll_watches", lambda: None)
    checkout = tmp_path / "upstream"
    checkout.mkdir()
    source = checkout / "example.py"

    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", *args],
            cwd=checkout, capture_output=True, check=True, text=True,
        ).stdout.strip()

    git("init", "-b", "main")
    source.write_text("def compute(x):\n    return x * 2\n\ndef run():\n    return compute(3)\n")
    git("add", "example.py")
    git("commit", "-m", "Baseline")
    clone = repo._clone_public
    monkeypatch.setattr(
        repo, "_clone_public", lambda _, path, ref: clone(checkout.as_uri(), path, ref)
    )
    return source, git, checkout.as_uri()
