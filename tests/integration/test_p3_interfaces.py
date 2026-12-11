"""Exercise the local API and the MCP tools over a real stdio connection."""

import asyncio
import json
import subprocess
import sys

from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from whisperer.api import app


def test_api_and_mcp_share_snapshots_and_reports(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "sample.py"
    source.write_text(
        "def compute(x):\n    return x\n\n\ndef run():\n    return compute(1)\n"
    )
    for args in (["init"], ["add", "sample.py"], ["commit", "-m", "test fixture"]):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.test",
                *args,
            ],
            check=True,
            capture_output=True,
        )

    with TestClient(app) as client:
        repository = client.post("/repos", json={"source": str(tmp_path)})
        assert repository.status_code == 201
        repo_id = repository.json()["repo_id"]

        def build(mode):
            response = client.post(
                f"/repos/{repo_id}/snapshots",
                json={"repo_id": repo_id, "mode": mode, "build_vectors": False},
            )
            assert response.status_code == 201
            return response.json()["snapshot_id"]

        base = build("base")
        source.write_text(
            "def compute(x, y):\n    return x + y\n\n\ndef run():\n    return compute(1)\n"
        )
        current = build("worktree")
        assert client.get(f"/snapshots/{current}").json()["status"] == "ready"
        search_args = {
            "snapshot_id": current,
            "query": "compute",
            "mode": "keyword",
            "k": 5,
        }
        search = client.post("/search", json=search_args)
        assert search.status_code == 200 and search.json()["chunk_ids"]
        first_hit = search.json()["chunk_ids"][0]
        hit = client.get(f"/snapshots/{current}/evidence", params={"ids": first_hit})
        assert hit.status_code == 200 and hit.json()["items"][0]["path"] == "sample.py"
        for count, status in ((20, 200), (21, 422)):
            boundary = client.get(
                f"/snapshots/{current}/evidence", params={"ids": ",".join([first_hit] * count)}
            )
            assert boundary.status_code == status
            if count == 20:
                assert len(boundary.json()["items"]) == 20
        cross_snapshot = client.get(
            f"/snapshots/{base}/evidence", params={"ids": first_hit}
        )
        assert cross_snapshot.json()["items"] == []
        explorer = client.get(
            f"/snapshots/{current}/explorer", params={"path": "sample.py"}
        )
        assert any(
            item["qualified_name"] == "sample.compute"
            for item in explorer.json()["symbols"]
        )
        assert (
            client.get(
                f"/snapshots/{current}/explorer", params={"path": "../sample.py"}
            ).status_code
            == 404
        )
        captured = client.get(
            f"/snapshots/{current}/source",
            params={"path": "sample.py", "start": 1, "end": 1},
        )
        assert captured.json()["text"].strip() == "def compute(x, y):"
        response = client.post(
            "/analyze",
            json={
                "repo_id": repo_id,
                "base_snapshot_id": base,
                "current_snapshot_id": current,
            },
        )
        assert response.status_code == 200
        report_id = response.json()["report_id"]
        report = client.get(f"/reports/{report_id}").json()
        assert any(finding["rule_id"] == "S03" for finding in report["findings"])
        for endpoint, label in ((f"/snapshots/{current}", "Broken caller"),
                                (f"/reports/{report_id}", "Signature regression")):
            assert client.post(endpoint + "/label", json={"label": label}).status_code == 200
            assert client.post(endpoint + "/label", json={"label": "x" * 81}).status_code == 422
        assert client.get(f"/snapshots/{current}").json()["label"] == "Broken caller"
        assert client.get(f"/reports/{report_id}").json() == report
        catalog = client.get("/workspace").json()
        assert catalog["repositories"][0]["repo_id"] == repo_id
        assert current in {item["snapshot_id"] for item in catalog["snapshots"]}
        assert report_id in {item["report_id"] for item in catalog["reports"]}
        named = next(item for item in catalog["reports"] if item["report_id"] == report_id)
        assert named["label"] == "Signature regression"
        assert client.post(f"/reports/{report_id}/label", json={"label": ""}).json() == {"label": ""}

    async def check_stdio():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "whisperer.mcp_server"],
            cwd=str(tmp_path),
        )
        async with (
            asyncio.timeout(30),
            stdio_client(params) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert {tool.name for tool in tools} == {
                "search_code",
                "impact_of_change",
                "get_change_report",
            }
            assert all(tool.annotations.read_only_hint for tool in tools)

            async def call(name, args):
                result = await session.call_tool(name, args)
                assert not result.is_error, result.content
                return result.structured_content or json.loads(result.content[0].text)

            hits = await call("search_code", search_args)
            assert hits["chunk_ids"] == search.json()["chunk_ids"]
            definition = next(
                item
                for item in hits["evidence"]
                if item["qualified_name"] == "sample.compute"
            )
            impact = await call(
                "impact_of_change",
                {"snapshot_id": current, "symbol_id": definition["symbol_id"]},
            )
            assert any(
                path["path"] == ["sample.compute", "sample.run"] and path["evidence"]
                for path in impact["impact_paths"]
            )
            assert await call("get_change_report", {"report_id": report_id}) == report
            invalid_id = await session.call_tool(
                "get_change_report", {"report_id": "../sample"}
            )
            assert invalid_id.is_error

    asyncio.run(check_stdio())
