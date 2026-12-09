# LUXE Clothing Store FDE

Academy clothing-store application with a JavaScript storefront, FastAPI backend,
MongoDB catalog and a Pydantic AI shopping assistant. This checkout starts from
the supplied FINAL INTEGRATION source. See [source attribution](SOURCE_ATTRIBUTION.md)
and the retained [upstream README](docs/UPSTREAM_README.md).

## Day 1 delivery

Bulk product import now bounds encoded uploads and archive expansion, rejects
ambiguous image filenames, validates image content and prices, and closes uploads
and workbooks on success or failure. Invalid product rows are reported individually;
structural/size failures reject the whole request before database writes.

![LUXE application and tested bulk ingestion](docs/images/architecture.png)

The diagram distinguishes the tested import boundary from the supplied storefront,
shopping agent and external services. It does not claim live-service validation.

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
These checks do not start the entire store or verify MongoDB transaction behavior.
The CI definition repeats these checks on Python 3.11/3.12; hosted results are recorded in the pull request.

## Day 2 delivery

Chat now blocks on unavailable guards, malformed verdicts and guard deadlines,
and discards both reply and products when output screening fails. Product search
validates category and whole nonnegative price bounds before querying the catalog.
The actual Pydantic AI tool loop is exercised with a controlled model and mongomock,
including retries, escaped keywords and separate concurrent requests. See the
[chat contract](docs/CHAT_BEHAVIOR.md) for deadlines, coverage and limits.

## Full application

The supplied app uses `python main.py` after installing `requirements.txt` and
configuring a local `.env` from `.env.example`. It needs MongoDB and Groq/optional
Portkey credentials. Full dependency resolution, startup, live models, Logfire,
Google login, browser behavior, cloud build and deployment have not been verified.
No configured environment files are part of this checkout.

## Limits and next work

See [import contract](docs/BULK_IMPORT.md), the [three-work-date plan](docs/DELIVERY_PLAN.md). The supplied admin gate trusts
a client-provided email header. This is a prototype, not secure authentication.
Account/cart/order isolation and client-supplied order prices require separate work.
Do not deploy it to untrusted users based on the local import tests.

Database inserts are not transactional or idempotent. A MongoDB failure can leave
partial writes, and retries can create duplicate products. Limits apply after
multipart parsing and do not replace server request/concurrency limits. Remaining
full-runtime integration work belongs to the third distinct work date.
