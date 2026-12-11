import json

import httpx
import pytest
from fastapi.testclient import TestClient
from whisperer import qa, repo
from whisperer.api import app


def test_provider_preferences_persist_and_never_return_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr(repo, "MANAGED_ROOT", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-private-value")
    with TestClient(app) as client:
        result = client.get("/settings").json()
        assert result["providers"]["anthropic"]["configured"]
        assert "synthetic-private-value" not in json.dumps(result)
        preferences = {"provider": "anthropic", "model_id": "claude-custom", "max_output_tokens": 300}
        assert client.post("/settings", json=preferences).status_code == 200
        saved = client.get("/settings").json()
        assert all(saved[key] == value for key, value in preferences.items())
        for invalid in (127, 8193):
            assert client.post(
                "/settings", json={**preferences, "max_output_tokens": invalid}
            ).status_code == 422
        assert client.post("/settings", json={**preferences, "api_key": "example"}).status_code == 422


@pytest.mark.parametrize(
    ("provider", "host", "budget_field"),
    [
        ("anthropic", "api.anthropic.com", "max_tokens"),
        ("openai", "api.openai.com", "max_completion_tokens"),
        ("xai", "api.x.ai", "max_completion_tokens"),
        ("nim", "integrate.api.nvidia.com", "max_tokens"),
        ("groq", "api.groq.com", "max_tokens"),
        ("gemini", "generativelanguage.googleapis.com", "maxOutputTokens"),
    ],
)
def test_generation_provider_receives_selected_model_and_limit(
    monkeypatch, provider, host, budget_field
):
    key_name = qa.provider_catalog()[provider][0]
    monkeypatch.setenv(key_name, "synthetic-test-key")
    if provider in {"nim", "groq", "gemini"}:
        monkeypatch.setattr(qa, "NIM_API_KEY" if provider == "nim" else key_name, "test-key")
    monkeypatch.setattr(qa, "NIM_BASE_URL", "https://integrate.api.nvidia.com/v1")
    text = '{"status":"insufficient_evidence","answer":"","citations":[]}'

    def respond(request):
        assert request.url.host == host
        payload = json.loads(request.content)
        if provider == "gemini":
            assert "/models/custom-model:" in request.url.path
            assert payload["generationConfig"][budget_field] == 400
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})
        assert payload["model"] == "custom-model"
        assert payload[budget_field] == 400
        if provider == "anthropic":
            return httpx.Response(200, json={"content": [{"type": "text", "text": text}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

    fake_client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(qa.httpx, "Client", lambda **_: fake_client)
    item = qa.Chunk(
        snapshot_id="snap_1111111111111111", path="demo.py", start_line=1, end_line=1,
        content_hash="a" * 64, text="pass",
    )
    settings = qa.GenerationSettings(provider=provider, model_id="custom-model", max_output_tokens=400)
    answer = qa.generate_answer([item], "Who committed this?", provider, settings)
    assert answer.status == qa.QAStatus.INSUFFICIENT_EVIDENCE
