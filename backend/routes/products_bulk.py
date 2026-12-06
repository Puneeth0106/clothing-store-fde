"""Bulk product routes with bounded Excel/image ingestion."""

import logfire
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from ..auth import require_admin
from ..bulk_import import (
    MAX_EXCEL_BYTES,
    MAX_ROWS,
    MAX_ZIP_BYTES,
    ImportRejected,
    parse_products,
)
from ..database import products_collection
from ..models import Product

read_router = APIRouter(prefix="/products", tags=["Products"])
write_router = APIRouter(prefix="/products", tags=["Products"])


@write_router.post("/bulk")
def add_multiple_products(products_list: list[Product], admin_email: str = Depends(require_admin)):
    if not products_list or len(products_list) > MAX_ROWS:
        raise HTTPException(status_code=400, detail=f"Provide 1 to {MAX_ROWS} products")
    products_collection.insert_many([product.model_dump() for product in products_list])
    return {"message": "Multiple products added successfully"}


async def read_bounded(upload: UploadFile, limit: int) -> bytes:
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail="Upload exceeds the import limit")
    return data


@write_router.post("/bulk-upload")
async def bulk_upload_products(
    excel_file: UploadFile = File(...),
    images_zip: UploadFile = File(...),
    admin_email: str = Depends(require_admin),
):
    """Skip invalid rows; reject ambiguous/oversized archives before any DB writes."""
    try:
        excel_bytes = await read_bounded(excel_file, MAX_EXCEL_BYTES)
        zip_bytes = await read_bounded(images_zip, MAX_ZIP_BYTES)
        try:
            products, errors = await run_in_threadpool(parse_products, excel_bytes, zip_bytes)
        except ImportRejected as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from None
        if products:
            await run_in_threadpool(products_collection.insert_many, products)
        logfire.info(
            "Bulk product import: {inserted} inserted, {failed} failed",
            inserted=len(products),
            failed=len(errors),
        )
        return {
            "message": f"{len(products)} product(s) added successfully.",
            "inserted": len(products),
            "failed": len(errors),
            "errors": errors,
        }
    finally:
        await excel_file.close()
        await images_zip.close()
