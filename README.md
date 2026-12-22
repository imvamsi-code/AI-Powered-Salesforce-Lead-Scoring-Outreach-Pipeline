# Salesforce AI Lead Scoring & Outreach

Review incoming leads, compare conversion scores, and open a proposed email on the Salesforce activity timeline. A Hot score creates a Task for human review. No email is sent.

```mermaid
flowchart LR
  SF[Salesforce v66.0 or JSON] -->|SOQL sync| API[FastAPI]
  Hook[Lead webhook] --> API
  API --> DB[(Companies and leads)]
  DB --> ML[Logistic regression]
  ML -->|History| DB
  ML -->|Score and tier| SF
  ML -->|Hot| G[Gemini or local template]
  G -->|Draft| DB
  G -->|Task via WhoId| SF
  API --> Logs[(Sync logs)]
  UI[Dashboard and Swagger] --> API
```

## Run on macOS

Use Homebrew and Python 3.11 or newer. From the extracted repository root run

```bash
brew install python@3.12
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
python -m ml.train_model
python -m pytest -q
```

In VS Code use Python → Select Interpreter → .venv/bin/python. The example environment enables local mocks and SQLite. For PostgreSQL instead, run the following once in the same shell before launching the server.

```bash
brew install postgresql@16
brew services start postgresql@16
"$(brew --prefix postgresql@16)/bin/createdb" lead_scoring
export DATABASE_URL=postgresql+psycopg2:///lead_scoring
```

The export overrides .env for this shell. To persist it, replace DATABASE_URL in .env. Tables are created at startup. Use a fresh database for each mode.

```bash
python -m uvicorn app.main:app --reload
```

Open the [dashboard](http://127.0.0.1:8000/) or [Swagger UI](http://127.0.0.1:8000/docs). In a second terminal run

```bash
base=http://127.0.0.1:8000
curl -fsS "$base/health"
curl -fsS -X POST "$base/api/leads/sync"
curl -fsS "$base/api/leads?tier=Hot"
curl -fsS "$base/api/leads/1"
curl -fsS "$base/api/sync-logs?limit=10"
curl -fsS -X POST "$base/webhooks/salesforce/lead" \
  -H 'Content-Type: application/json' \
  -H "X-Webhook-Secret: ${WEBHOOK_SECRET:-}" \
  -d '{"Id":"00Q999999999999","FirstName":"Ari","LastName":"Smith","Company":"TestCo","WebsiteVisits__c":32,"EmailOpens__c":16}'
```

If WEBHOOK_SECRET is configured, export the matching value in the second shell. Repeat with both activity counts set to zero to see a score change. Id, LastName and Company are required. Optional omitted fields retain prior values. Mock writes modify mock_data/sample_leads.json including Task records. Keep real contact data out of this file. For a clean demo use a fresh extraction and database.

## Model and evaluation

Training creates 5,000 synthetic examples with a fixed seed and a stratified 80/20 split. A column transformer standardizes numeric inputs and one-hot encodes source, industry and title seniority. Logistic regression estimates conversion probability. The rounded percentage determines Hot (70–100), Warm (40–69) or Cold (0–39).

| Holdout metric | Example run |
| --- | ---: |
| ROC-AUC | 0.827 |
| Precision | 0.740 |
| Recall | 0.667 |
| F1 | 0.701 |

At a 0.5 decision threshold the confusion matrix was [[500, 95], [135, 270]] with actual classes in rows and negative first. Synthetic results demonstrate the pipeline only. Validate on historical outcomes and calibrate thresholds before business use. Train locally to match your scikit-learn version. Load only trusted joblib files. Restart after training to reload the cached artifact.

## Connect a Salesforce sandbox

1. In Setup open External Client App Manager and create an External Client App. Enable OAuth, select the API scope (Manage user data via APIs), and enable Client Credentials Flow. If a callback URL is required enter an approved HTTPS URL. This flow does not redirect a browser.
2. In the app policies configure the client credentials Run As integration user. Grant API access, Lead read/edit, Task create, and field permissions, including Description read/write for fallback. Assign app access as required by your org.
3. Set MOCK_SALESFORCE=false, SF_DOMAIN to the full HTTPS My Domain origin without a trailing slash, and SF_CLIENT_ID and SF_CLIENT_SECRET to the consumer key and secret in .env. Restart. The client exchanges credentials at /services/oauth2/token and retries once on HTTP 401.
4. Prefer a Number field and a Text or picklist field accepting Hot, Warm, Cold. Put their API names in SF_SCORE_FIELD and SF_TIER_FIELD. Missing configuration or INVALID_FIELD uses a trailing score line in Description. Concurrent edits to Description can race. Permission errors appear in sync logs.
5. The standard SOQL query reads up to 50 leads per sync. It omits engagement and company enrichment. Send Industry, NumberOfEmployees, WebsiteVisits__c and EmailOpens__c by webhook or extend FIELDS in app/services/salesforce_client.py after verifying field availability. New leads default to Unknown industry and zero missing numeric inputs. This biases live scores downward.
6. For event delivery configure a record-triggered Flow with an HTTP callout or Apex to POST the flat JSON shown above to an HTTPS endpoint. Use a named credential with X-Webhook-Secret. Trigger only on creation or input changes to avoid write-back loops.

## Enable Gemini

Set MOCK_GEMINI=false, GEMINI_API_KEY and an available structured-output GEMINI_MODEL in .env. Restart. Only enable this with permission to transmit lead name, role, company, industry and activity counts to Google. Pydantic validates the returned subject and body. Review drafts for accuracy.

## Reliability and limits

- Use one Uvicorn worker. Each step commits progress. Unchanged scoring inputs and model version reuse the latest score. Successful writes are skipped. Failed tasks reuse the saved draft on retry. A changed Hot score can produce another Task. A remote success followed by a lost response can duplicate a Task. Use an external unique ID and durable job queue before scaling.
- Companies match by exact name. The dashboard shows the most recent historical draft even if the lead later cools. Sync logs store event names and sanitized failures. Check the failed count on batch responses. Inspect lead details for history.
- Keep this demo on localhost. Protect dashboard and API routes with authentication, TLS and rate limits before exposing them. Set a strong webhook secret. Keep .env private. Use migrations for schema updates in persistent deployments.
- Tests use a temporary SQLite file and a copy of mock data. To test PostgreSQL set TEST_DATABASE_URL to an empty disposable database. Tests write records there. Salesforce HTTP responses are simulated.
