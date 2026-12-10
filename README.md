# LUXE Clothing Store FDE

Academy clothing-store application with a JavaScript storefront, FastAPI backend,
MongoDB catalog and a Pydantic AI shopping assistant. This checkout starts from
the supplied FINAL INTEGRATION source. See [source attribution](SOURCE_ATTRIBUTION.md)
and the retained [upstream README](docs/UPSTREAM_README.md).

## Bounded product imports

Bulk product import now bounds encoded uploads and archive expansion, rejects
ambiguous image filenames, validates image content and prices, and closes uploads
and workbooks on success or failure. Invalid product rows are reported individually;
structural/size failures reject the whole request before database writes.

![LUXE application and tested bulk ingestion](docs/images/architecture.png)

The diagram shows the import, guarded chat and application boundaries. Unit tests
use controlled services; runtime CI uses disposable MongoDB. Live models and
browser interactions remain unverified.

## Offline checks

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-test.txt
export GROQ_API_KEY=offline-test-placeholder
export MONGO_URI=mongodb://127.0.0.1:27017
export LOGFIRE_IGNORE_NO_CONFIG=1
python -m pytest -q
ruff check backend/bulk_import.py backend/routes/products_bulk.py backend/chatbot/agent.py backend/chatbot/pipeline.py backend/chatbot/guardrails.py backend/routes/chatbot.py tests
```

Tests run real multipart HTTP requests and real XLSX/ZIP/image parsing. MongoDB is
replaced with mongomock; no model providers or remote database are contacted.
The default suite skips three real-app tests unless `LUXE_TEST_MONGO_URI` is set.
It does not verify MongoDB transaction behavior.
The CI definition repeats these checks on Python 3.11/3.12; hosted results are recorded in the pull request.

## Guarded shopping assistant

Chat now blocks on unavailable guards, malformed verdicts and guard deadlines,
and discards both reply and products when output screening fails. Product search
validates category and whole nonnegative price bounds before querying the catalog.
The actual Pydantic AI tool loop is exercised with a controlled model and mongomock,
including retries, escaped keywords and separate concurrent requests. See the
[chat contract](docs/CHAT_BEHAVIOR.md) for deadlines, coverage and limits.

## Full application

The supplied app uses `python main.py` after installing `requirements.txt` and
configuring a local `.env` from `.env.example`. It needs MongoDB and Groq/optional
Portkey credentials. CI installs the full production dependency set, checks the real app with disposable
MongoDB and builds/runs the container. Read the [delivery handoff](docs/DELIVERY_HANDOFF.md)
for reproduction and validation limits. Live models, Logfire export, Google login,
browser behavior and deployment remain unverified.
No configured environment files are part of this checkout.

## Runtime checks

`GET /healthz` checks process liveness. `GET /readyz` pings MongoDB and returns
503 with a generic response during a database outage. Startup creates account
indexes before serving. MongoDB selection/connect/socket timeouts default to
5000 ms; override with `MONGO_TIMEOUT_MS` (100 through 30000).

For a disposable local MongoDB, run:

```bash
LUXE_TEST_MONGO_URI=mongodb://127.0.0.1:27017 python -m pytest -q tests/test_runtime.py
bash scripts/container_smoke.sh
```

The integration suite creates a random `luxe_test_*` database, starts Uvicorn from
an unrelated directory, checks real indexes, account login and import/catalog/image
round trips, then stops the server and drops only that generated database. Use a
test MongoDB account with create/drop rights. The container script requires Docker
and removes its own containers/network after testing, including failure paths.

## Limits and next work

See [import contract](docs/BULK_IMPORT.md), the [three-work-date plan](docs/DELIVERY_PLAN.md). The supplied admin gate trusts
a client-provided email header. This is a prototype, not secure authentication.
Account/cart/order isolation and client-supplied order prices require separate work.
Do not deploy it to untrusted users based on the local import tests.

Database inserts are not transactional or idempotent. A MongoDB failure can leave
partial writes, and retries can create duplicate products. Limits apply after
multipart parsing and do not replace server request/concurrency limits. Readiness only measures MongoDB connectivity; it does not establish provider
availability or authentication security.
