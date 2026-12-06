"""Real multipart API and XLSX/ZIP parsing; Mongo is an in-memory test double."""

import base64
import io
import zipfile
from unittest.mock import AsyncMock

import mongomock
import openpyxl
import pytest
from fastapi import FastAPI, UploadFile
from fastapi.testclient import TestClient
from PIL import Image

from backend.auth import require_admin
from backend.routes import products_bulk as route

HEADER = ["name", "description", "price", "category", "image"]
ROW = ["Shirt", "Cotton shirt", 1200, "Men", "shirt.png"]


def workbook(rows=None, header=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEADER if header is None else header)
    for row in [ROW] if rows is None else rows:
        ws.append(row)
    data = io.BytesIO()
    wb.save(data)
    wb.close()
    return data.getvalue()


def png():
    out = io.BytesIO()
    Image.new("RGB", (2, 2), "blue").save(out, format="PNG")
    return out.getvalue()


def archive(entries=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in [("shirt.png", png())] if entries is None else entries:
            z.writestr(name, data)
    return out.getvalue()


@pytest.fixture
def api(monkeypatch):
    collection = mongomock.MongoClient().db.products
    monkeypatch.setattr(route, "products_collection", collection)
    app = FastAPI()
    app.include_router(route.write_router)
    app.dependency_overrides[require_admin] = lambda: "admin@example.test"
    with TestClient(app) as client:
        yield client, collection


def post(api, xlsx=None, images=None):
    return api[0].post(
        "/products/bulk-upload",
        files={
            "excel_file": ("catalog.xlsx", workbook() if xlsx is None else xlsx),
            "images_zip": ("images.zip", archive() if images is None else images),
        },
    )


def test_valid_nested_case_insensitive_match_persists_verified_image(api):
    res = post(api, images=archive([("nested/SHIRT.PNG", png())]))
    assert res.status_code == 200
    assert res.json()["inserted"] == 1
    doc = api[1].find_one()
    assert doc["price"] == 1200
    assert base64.b64decode(doc["image_data"]) == png()
    assert doc["image_content_type"] == "image/png"


@pytest.mark.parametrize("price", [-1, 1.5, True, "NaN", "Infinity", "twelve"])
def test_invalid_price_is_reported_and_not_persisted(api, price):
    row = ROW.copy()
    row[2] = price
    res = post(api, xlsx=workbook([row]))
    assert res.status_code == 200
    assert res.json()["inserted"] == 0
    assert res.json()["failed"] == 1
    assert res.json()["errors"][0]["row"] == 2
    assert api[1].count_documents({}) == 0


def test_valid_rows_survive_invalid_rows_with_correct_sheet_numbers(api):
    bad = ROW.copy()
    bad[2] = -10
    res = post(api, xlsx=workbook([[], bad, ROW]))
    assert res.json()["inserted"] == 1
    assert res.json()["errors"][0]["row"] == 3


def test_duplicate_casefolded_basename_rejected_before_writes(api):
    res = post(api, images=archive([("a/shirt.png", png()), ("b/SHIRT.PNG", png())]))
    assert res.status_code == 400
    assert api[1].count_documents({}) == 0


@pytest.mark.parametrize("xlsx,images", [(b"bad xlsx", None), (None, b"bad zip")])
def test_invalid_container_does_not_write(api, xlsx, images):
    res = post(api, xlsx=xlsx, images=images)
    assert res.status_code == 400
    assert api[1].count_documents({}) == 0


def test_duplicate_headers_rejected(api):
    res = post(api, xlsx=workbook(header=HEADER + ["price"]))
    assert res.status_code == 400
    assert api[1].count_documents({}) == 0


def test_html_disguised_as_image_is_reported(api):
    res = post(api, images=archive([("shirt.png", b"<script>alert(1)</script>")]))
    assert res.status_code == 200
    assert res.json()["inserted"] == 0
    assert res.json()["failed"] == 1


def test_declared_extension_must_match_image_bytes(api):
    row = ROW.copy()
    row[-1] = "shirt.jpg"
    res = post(api, xlsx=workbook([row]), images=archive([("shirt.jpg", png())]))
    assert res.json()["inserted"] == 0
    assert res.json()["failed"] == 1


@pytest.mark.parametrize("which", ["excel", "zip"])
def test_encoded_upload_limit_rejects_before_writes(api, monkeypatch, which):
    monkeypatch.setattr(route, "MAX_EXCEL_BYTES" if which == "excel" else "MAX_ZIP_BYTES", 10)
    res = post(api)
    assert res.status_code == 413
    assert api[1].count_documents({}) == 0


def test_row_limit_rejects_entire_request_even_after_valid_row(api, monkeypatch):
    from backend import bulk_import

    monkeypatch.setattr(bulk_import, "MAX_ROWS", 1)
    res = post(api, xlsx=workbook([ROW, ROW]))
    assert res.status_code == 413
    assert api[1].count_documents({}) == 0


def test_image_member_limit_rejects_even_unused_large_member(api):
    from backend.bulk_import import MAX_IMAGE_BYTES

    res = post(
        api, images=archive([("shirt.png", png()), ("unused.png", b"x" * (MAX_IMAGE_BYTES + 1))])
    )
    assert res.status_code == 413
    assert api[1].count_documents({}) == 0


def test_compression_ratio_rejects_image_zip_bomb(api):
    res = post(api, images=archive([("shirt.png", b"x" * 100000)]))
    assert res.status_code == 413
    assert api[1].count_documents({}) == 0


def test_member_count_limit_rejects_archive(api):
    from backend.bulk_import import MAX_MEMBERS

    res = post(api, images=archive([(f"{i}.png", b"x") for i in range(MAX_MEMBERS + 1)]))
    assert res.status_code == 413
    assert api[1].count_documents({}) == 0


def test_xlsx_expansion_is_checked_before_parser(api, monkeypatch):
    from backend import bulk_import

    monkeypatch.setattr(bulk_import, "MAX_EXPANDED_BYTES", 100)
    res = post(api)
    assert res.status_code == 413
    assert api[1].count_documents({}) == 0


def test_corrupt_crc_rejects_before_database_writes(api):
    data = png()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr("shirt.png", data)
    damaged = out.getvalue().replace(data, b"x" + data[1:], 1)
    res = post(api, images=damaged)
    assert res.status_code == 400
    assert api[1].count_documents({}) == 0


def test_malformed_worksheet_xml_is_client_error(api):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(workbook())) as original, zipfile.ZipFile(out, "w") as changed:
        for member in original.infolist():
            changed.writestr(
                member,
                b"<not-closed" if member.filename.endswith("sheet1.xml") else original.read(member),
            )
    assert post(api, xlsx=out.getvalue()).status_code == 400
    assert api[1].count_documents({}) == 0


def test_empty_workbook_reports_missing_columns(api):
    res = post(api, xlsx=workbook(rows=[], header=[]))
    assert res.status_code == 400


def test_all_row_errors_do_not_call_database(api, monkeypatch):
    from unittest.mock import Mock

    insert = Mock(side_effect=AssertionError("Must not insert invalid rows"))
    monkeypatch.setattr(route.products_collection, "insert_many", insert)
    assert post(api, xlsx=workbook([["", "", 1, "", ""]])).json()["failed"] == 1
    insert.assert_not_called()


def test_missing_admin_header_is_denied_before_import(monkeypatch):
    from backend import auth

    monkeypatch.setattr(auth, "users_collection", mongomock.MongoClient().db.users)
    app = FastAPI()
    app.include_router(route.write_router)
    with TestClient(app) as client:
        assert (
            client.post(
                "/products/bulk-upload",
                files={
                    "excel_file": ("a.xlsx", workbook()),
                    "images_zip": ("a.zip", archive()),
                },
            ).status_code
            == 403
        )


def test_empty_json_bulk_is_client_error(api):
    assert api[0].post("/products/bulk", json=[]).status_code == 400
    assert api[1].count_documents({}) == 0


def test_bounded_reader_never_requests_unlimited_bytes():
    import asyncio

    upload = UploadFile(io.BytesIO(b"12345"), filename="file")
    read = AsyncMock(wraps=upload.read)
    upload.read = read
    assert asyncio.run(route.read_bounded(upload, 5)) == b"12345"
    read.assert_awaited_once_with(6)


def test_workbook_closes_after_success_and_header_failure(monkeypatch):
    from unittest.mock import Mock

    from backend import bulk_import

    real_load = bulk_import.openpyxl.load_workbook
    opened = []

    def load(*args, **kwargs):
        wb = real_load(*args, **kwargs)
        wb.close = Mock(wraps=wb.close)
        opened.append(wb)
        return wb

    monkeypatch.setattr(bulk_import.openpyxl, "load_workbook", load)
    bulk_import.parse_products(workbook(), archive())
    with pytest.raises(bulk_import.ImportRejected):
        bulk_import.parse_products(workbook(header=["wrong"]), archive())
    assert len(opened) == 2
    for wb in opened:
        wb.close.assert_called_once()


def test_pixel_budget_reports_invalid_row(api, monkeypatch):
    from backend import bulk_import

    monkeypatch.setattr(bulk_import, "MAX_IMAGE_PIXELS", 1)
    res = post(api)
    assert res.json()["inserted"] == 0
    assert res.json()["failed"] == 1


def test_uploads_closed_when_first_file_exceeds_limit(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    monkeypatch.setattr(route, "MAX_EXCEL_BYTES", 2)
    excel = UploadFile(io.BytesIO(b"123"), filename="a.xlsx")
    images = UploadFile(io.BytesIO(b"456"), filename="a.zip")
    with pytest.raises(HTTPException) as error:
        asyncio.run(route.bulk_upload_products(excel, images, "admin@example.test"))
    assert error.value.status_code == 413
    assert excel.file.closed and images.file.closed
