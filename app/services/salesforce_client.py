import json
import os
import re
from uuid import uuid4

import httpx

from app import config

API = "/services/data/v66.0"
FIELDS = (
    "Id, FirstName, LastName, Email, Company, Title, LeadSource, Status, AnnualRevenue"
)


class SalesforceClient:
    def __init__(self) -> None:
        self.token = ""
        self.domain = os.getenv("SF_DOMAIN", "").rstrip("/")
        self.instance = self.domain
        self.http = httpx.Client(timeout=20)

    def _authenticate(self) -> None:
        if not self.domain.startswith("https://"):
            raise ValueError("Set HTTPS SF_DOMAIN")
        response = self.http.post(
            self.domain + "/services/oauth2/token",
            data=dict(
                grant_type="client_credentials",
                client_id=os.environ["SF_CLIENT_ID"],
                client_secret=os.environ["SF_CLIENT_SECRET"],
            ),
        )
        response.raise_for_status()
        data = response.json()
        self.instance = data.get("instance_url", self.domain)
        self.token = data["access_token"]

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        for attempt in range(2):
            if not self.token:
                self._authenticate()
            response = self.http.request(
                method,
                self.instance + API + path,
                headers={"Authorization": "Bearer " + self.token},
                **kwargs,
            )
            if response.status_code == 401 and attempt == 0:
                self.token = ""
                continue
            response.raise_for_status()
            return response
        raise RuntimeError("Authentication failed")

    def _rows(self) -> list[dict]:
        return json.loads(config.MOCK_FILE.read_text())

    def _write(self, lead_id: str, changes: dict, task: bool = False) -> None:
        rows = self._rows()
        row = next((r for r in rows if r["Id"] == lead_id), None)
        if row is None:
            row = {"Id": lead_id}
            rows.append(row)
        if task:
            row.setdefault("Tasks", []).append(changes)
        else:
            row.update(changes)
        tmp = config.MOCK_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, indent=2))
        tmp.replace(config.MOCK_FILE)

    def mirror_webhook(self, payload: dict) -> None:
        if config.MOCK_SALESFORCE:
            self._write(payload["Id"], payload)

    def fetch_leads(self, limit: int = 50) -> list[dict]:
        if not 1 <= limit <= 2000:
            raise ValueError("Invalid limit")
        if config.MOCK_SALESFORCE:
            return self._rows()[:limit]
        query = f"SELECT {FIELDS} FROM Lead LIMIT {int(limit)}"
        return self._request("GET", "/query", params={"q": query}).json()["records"]

    def update_lead_score(self, sf_lead_id: str, score: int, tier: str) -> None:
        if config.MOCK_SALESFORCE:
            self._write(sf_lead_id, {"Score": score, "Tier": tier})
            return
        path = "/sobjects/Lead/" + sf_lead_id
        a, b = os.getenv("SF_SCORE_FIELD"), os.getenv("SF_TIER_FIELD")
        if a and b:
            try:
                self._request("PATCH", path, json={a: score, b: tier})
                return
            except httpx.HTTPStatusError as exc:
                r = exc.response
                if r.status_code != 400 or r.json()[0]["errorCode"] != "INVALID_FIELD":
                    raise
        old = (
            self._request("GET", path, params={"fields": "Description"})
            .json()
            .get("Description")
            or ""
        )
        notes = re.sub(r"\n?\[AI score\] \d+/100 (Hot|Warm|Cold)$", "", old)
        new = (notes + "\n" if notes else "") + f"[AI score] {score}/100 {tier}"
        if new != old:
            self._request("PATCH", path, json={"Description": new})

    def create_outreach_task(self, sf_lead_id: str, subject: str, body: str) -> str:
        task = dict(
            WhoId=sf_lead_id, Subject=subject, Description=body, Status="Not Started"
        )
        if config.MOCK_SALESFORCE:
            task["Id"] = "00T" + uuid4().hex[:12]
            self._write(sf_lead_id, task, True)
            return task["Id"]
        return self._request("POST", "/sobjects/Task/", json=task).json()["id"]


crm = SalesforceClient()
