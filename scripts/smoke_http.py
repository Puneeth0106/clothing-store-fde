"""Provider-free checks against an already running application."""

import json
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

base = sys.argv[1].rstrip("/")


def request(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(base + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=3) as response:
            return response.status, response.read()
    except HTTPError as response:
        return response.code, response.read()


deadline = time.monotonic() + 40
while True:
    try:
        if request("/readyz")[0] == 200:
            break
    except (URLError, TimeoutError):
        pass
    if time.monotonic() >= deadline:
        raise RuntimeError("Application did not become ready")
    time.sleep(0.25)

assert request("/healthz") == (200, b'{"status":"ok"}')
assert request("/readyz") == (200, b'{"status":"ready"}')
assert request("/")[0] == 200
assert request("/src/main.js")[0] == 200
assert json.loads(request("/config")[1]) == {"ingestion_base_url": ""}
assert json.loads(request("/products")[1]) == []
assert json.loads(request("/chat", {"message": " "})[1])["data"] is None
assert request("/chat", {"message": 123})[0] == 422
assert request("/auth/google", {"credential": "unused"})[0] == 503
print("Container HTTP, static assets, database readiness and provider-free routes passed")
