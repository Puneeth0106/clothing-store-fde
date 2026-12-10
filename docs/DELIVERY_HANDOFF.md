# Delivery handoff

Three segments cover bounded product imports, guarded shopping behavior and full
application/runtime verification. This remains an Academy prototype. Source
attribution is retained in SOURCE_ATTRIBUTION.md; the supplied README's MIT claim
has no accompanying license/copyright file, so no license grant is invented here.

## Verification layers

- Unit/API tests use real HTTP parsing, XLSX, ZIP, Pillow, bcrypt and a controlled
  Pydantic AI model. Database operations use mongomock. Guards fail closed on
  malformed verdicts, provider errors and timeouts.
- Runtime tests install the full production requirements and launch the real
  Uvicorn application from an unrelated working directory. An explicitly selected
  disposable MongoDB receives a random database. Tests cover index creation,
  registration/login, overlong-password rejection, admin import gating, actual
  spreadsheet insertion, catalog reads and exact image bytes. No model is called.
- Container checks build the production image, verify UID 10001 and absence of
  Git, tests and configured environment files, then run it against MongoDB 7.
  Actual HTTP probes cover static assets, configuration, empty catalog/chat,
  disabled Google login and malformed chat. Stopping MongoDB must produce generic
  503 readiness while liveness stays healthy. Containers/network are cleaned up.
- GitHub runs the default suite on Python 3.11/3.12, real MongoDB runtime tests on
  Python 3.12, and actual container checks. Consult the PR and main workflow runs
  for exact outcomes rather than treating a workflow definition as a passing run.

## Run and reproduce

Install `requirements.txt` for the application or `requirements-test.txt` for all
runtime dependencies and test tools. Copy `.env.example` to a local `.env` and
configure MongoDB and Groq/optional Portkey. Run `python main.py`, or run
`uvicorn main:app --app-dir /path/to/checkout` from another directory. Environment
files are read from the working directory; the frontend path is source-relative.

`MONGO_DATABASE` defaults to `ecommerce_db`. `MONGO_TIMEOUT_MS` bounds individual
server selection, connect and socket operations, not an entire multi-operation
request. Index creation happens in a worker thread during startup. Startup fails
before serving if indexes cannot be created; shutdown closes the Mongo client.
Readiness pings MongoDB only, while liveness has no service dependencies.

```bash
export GROQ_API_KEY=offline-test-placeholder
export LOGFIRE_IGNORE_NO_CONFIG=1
python -m pytest -q
LUXE_TEST_MONGO_URI=mongodb://127.0.0.1:27017 python -m pytest -q tests/test_runtime.py
bash scripts/container_smoke.sh
```

Only the runtime suite's randomly named `luxe_test_*` database is dropped. Use a
disposable test database service and never a production connection. Container
checks create their own MongoDB instance without publishing its database port.
The runtime image copies only the application, frontend and dependency file;
secrets, tests, archives and local history are outside that image context.
Most runtime dependencies remain unpinned, so successful resolution is a current
compatibility check, not a reproducible lock or a future compatibility promise.
Pydantic AI and Pydantic Evals share the supplied 2.79.0 version. FastAPI is
pinned to 0.165.2 because Logfire 6.2.0 crashes when newer FastAPI versions call
its dependency wrapper with no HTTP request during lifespan setup. A full-router
lifespan regression covers this even when MongoDB integration is skipped.
FastAPI's [release notes](https://fastapi.tiangolo.com/release-notes/#01660) document
the lifespan dependency change in 0.166.0. Upgrade this pair only after the full
runtime/container checks pass.

## Limits that remain

- Admin access trusts a client email header. Login issues no authenticated session.
  Account/cart/order isolation is not secure and order prices come from clients.
  This is unsuitable for an untrusted public deployment without separate work.
- Bulk inserts are not atomic or idempotent. Partial writes and retry duplicates
  remain possible. Upload bounds run after multipart parsing and need separate
  proxy/request/concurrency limits.
- Single-product/avatar uploads are not covered by the bounded bulk-image parser.
- Product metadata is not output-screened. Guard checks apply to reply text.
  Cancelled coroutine deadlines may leave blocking database threads running.
- No live Groq, Portkey, Google identity verification, Logfire export, online judge,
  browser UI or cloud deployment is established by these checks. Tests deliberately
  avoid those integrations and do not evaluate real model quality.
- MongoDB tests use one disposable server, not replica-set transactions,
  distributed failure recovery or production load.

After the third verified work date, hand off this stage and leave any unused PR
slot unused. Move to the next queued project on the following run.
