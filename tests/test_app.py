import os
import json
import tempfile
from pathlib import Path
import httpx

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    DATABASE_URL=os.getenv("TEST_DATABASE_URL", "sqlite:///" + tmp.name + "/test.db"),
    MOCK_SALESFORCE="true",
    MOCK_GEMINI="true",
    WEBHOOK_SECRET="",
)
from fastapi.testclient import TestClient
from app.main import app
from app import config
from app.services.salesforce_client import crm, SalesforceClient


def test_flow(monkeypatch):
    path = Path(tmp.name) / "leads.json"
    rows = json.loads(config.MOCK_FILE.read_text())[:25]
    for row in rows:
        row.pop("Tasks", None)
    path.write_text(json.dumps(rows))
    monkeypatch.setattr(config, "MOCK_FILE", path)
    with TestClient(app) as client:
        assert client.get("/health").is_success
        assert client.get("/").is_success
        assert client.get("/docs").is_success
        sync = "/api/leads/sync"
        result = client.post(sync).json()
        assert result["failed"] == 0, result
        hot = client.get("/api/leads?tier=Hot").json()
        assert hot and all(x["draft"]["status"] == "Synced" for x in hot)
        assert client.post(sync).json()["failed"] == 0
        assert sum(
            len(x.get("Tasks", [])) for x in json.loads(path.read_text())
        ) == len(hot)
        detail = client.get("/api/leads/" + str(hot[0]["id"])).json()
        assert len(detail["scores"]) == 1 and detail["logs"]
        url = "/webhooks/salesforce/lead"
        monkeypatch.setattr(config, "WEBHOOK_SECRET", "test-only")
        data = dict(
            Id="00Q999999999999",
            LastName="Smith",
            Company="TestCo",
            WebsiteVisits__c=32,
            EmailOpens__c=16,
        )
        assert client.post(url, json=data).status_code == 401
        client.headers.update({"X-Webhook-Secret": config.WEBHOOK_SECRET})
        with monkeypatch.context() as m:

            def fail(*args):
                raise TimeoutError()

            m.setattr(crm, "create_outreach_task", fail)
            assert client.post(url, json=data).status_code == 502
            assert client.get("/api/sync-logs").json()[0]["status"] == "Failed"
        response = client.post(url, json=data).json()
        assert response["tier"] == "Hot"
        data.update(WebsiteVisits__c=0, EmailOpens__c=0)
        assert client.post(url, json=data).json()["tier"] == "Cold"
        assert (
            len(client.get(f"/api/leads/{response['lead_id']}").json()["scores"]) == 2
        )
        path.write_text(json.dumps([{}, data]))
        assert client.post(sync).json()["failed"] == 1


def test_oauth(monkeypatch):
    monkeypatch.setattr(config, "MOCK_SALESFORCE", False)
    for key in ["SF_CLIENT_ID", "SF_CLIENT_SECRET", "SF_SCORE_FIELD", "SF_TIER_FIELD"]:
        monkeypatch.setenv(key, "test")
    calls = []

    def handler(req):
        calls.append(req)
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "mock"})
        if len(calls) == 2:
            return httpx.Response(401)
        if req.url.path.endswith("/query"):
            return httpx.Response(200, json={"records": []})
        if req.method == "GET":
            return httpx.Response(200, json={"Description": "Original"})
        if req.method == "PATCH" and b"Description" not in req.content:
            return httpx.Response(400, json=[{"errorCode": "INVALID_FIELD"}])
        return httpx.Response(204)

    client = SalesforceClient()
    client.domain = "https://example.invalid"
    client.http = httpx.Client(transport=httpx.MockTransport(handler))
    assert client.fetch_leads() == []
    client.update_lead_score("abc", 90, "Hot")
    assert (
        len(calls) == 7
        and json.loads(calls[-1].content)["Description"]
        == "Original\n[AI score] 90/100 Hot"
    )
