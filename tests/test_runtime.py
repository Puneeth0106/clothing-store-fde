"""Real app and isolated MongoDB checks, enabled only with an explicit test URI."""

import io
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not os.getenv("LUXE_TEST_MONGO_URI"), reason="Set LUXE_TEST_MONGO_URI for disposable MongoDB"
)


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    uri = os.environ["LUXE_TEST_MONGO_URI"]
    database = "luxe_test_" + uuid.uuid4().hex
    mongo = MongoClient(uri, serverSelectionTimeoutMS=3000)
    mongo.admin.command("ping")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {
        **os.environ,
        "MONGO_URI": uri,
        "MONGO_DATABASE": database,
        "MONGO_TIMEOUT_MS": "1000",
        "GROQ_API_KEY": "offline-test-placeholder",
        "PORTKEY_API_KEY": "",
        "LOGFIRE_TOKEN": "",
        "LOGFIRE_API_KEY": "",
        "GOOGLE_CLIENT_ID": "",
        "ONLINE_EVALS_ENABLED": "false",
        "LOGFIRE_IGNORE_NO_CONFIG": "1",
        "PYTHONPATH": str(ROOT),
    }
    # Use an unrelated cwd to catch static-path and implicit .env assumptions.
    scratch = tmp_path_factory.mktemp("runtime")
    with (scratch / "server.log").open("w+") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=scratch,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as http:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    try:
                        if http.get("/readyz").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    if process.poll() is not None:
                        break
                    time.sleep(0.1)
                else:
                    pytest.fail("Application did not become ready within 30 seconds")
                if process.poll() is not None:
                    log.seek(0)
                    pytest.fail(log.read())
                yield http, mongo[database]
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            # This generated database is the only database the test may delete.
            mongo.drop_database(database)
            mongo.close()


def test_full_app_static_config_and_provider_free_routes(store):
    http, _ = store
    assert http.get("/healthz").json() == {"status": "ok"}
    assert http.get("/readyz").json() == {"status": "ready"}
    assert "text/html" in http.get("/").headers["content-type"]
    assert http.get("/src/main.js").status_code == 200
    assert http.get("/config").json() == {"ingestion_base_url": ""}
    assert http.post("/chat", json={"message": " "}).json()["data"] is None
    assert http.post("/chat", json={"message": 123}).status_code == 422
    assert http.post("/auth/google", json={"credential": "unused"}).status_code == 503


def test_real_indexes_registration_login_and_overlong_password(store):
    http, db = store
    indexes = db.users.index_information()
    assert indexes["email_1"]["unique"]
    assert indexes["username_1"]["unique"]
    user = {
        "username": "shopper",
        "email": "shopper@example.test",
        "password": "safe-test-password",
    }
    assert http.post("/auth/register", json=user).status_code == 200
    assert http.post("/auth/register", json=user).status_code == 400
    stored = db.users.find_one({"email": user["email"]})
    assert stored["password_hash"] != user["password"]
    assert "password" not in stored
    assert (
        http.post(
            "/auth/login", json={"identifier": user["email"], "password": user["password"]}
        ).status_code
        == 200
    )
    for password in ("wrong", "x" * 73, "\U0001f600" * 19):
        assert (
            http.post(
                "/auth/login", json={"identifier": user["email"], "password": password}
            ).status_code
            == 401
        )


def test_real_import_catalog_and_image_round_trip(store):
    import zipfile

    import openpyxl
    from PIL import Image

    http, db = store
    db.users.insert_one({"email": "admin@example.test", "username": "admin", "is_admin": True})
    sheet = openpyxl.Workbook()
    sheet.active.append(["name", "description", "price", "category", "image"])
    sheet.active.append(["Runtime Shirt", "Cotton", 100, "men", "shirt.png"])
    excel = io.BytesIO()
    sheet.save(excel)
    sheet.close()
    image = io.BytesIO()
    Image.new("RGB", (2, 2), "blue").save(image, format="PNG")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("shirt.png", image.getvalue())
    files = {
        "excel_file": ("products.xlsx", excel.getvalue()),
        "images_zip": ("images.zip", archive.getvalue()),
    }
    assert http.post("/products/bulk-upload", files=files).status_code == 403
    response = http.post(
        "/products/bulk-upload", files=files, headers={"X-User-Email": "admin@example.test"}
    )
    assert response.status_code == 200
    assert response.json()["inserted"] == 1
    products = http.get("/products", params={"category": "men", "max_price": 100}).json()
    assert len(products) == 1 and products[0]["name"] == "Runtime Shirt"
    assert db.products.count_documents({}) == 1
    product_id = products[0]["id"]
    assert http.get(f"/products/{product_id}").json()["price"] == 100
    actual_image = http.get(f"/products/{product_id}/image")
    assert actual_image.content == image.getvalue()
    assert actual_image.headers["content-type"] == "image/png"
