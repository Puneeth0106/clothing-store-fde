"""Bounded workbook/image parsing, independent of MongoDB and model providers."""

import base64
import io
import warnings
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
from xml.etree.ElementTree import ParseError

import openpyxl
from PIL import Image, UnidentifiedImageError

MAX_EXCEL_BYTES = 4 * 1024 * 1024
MAX_ZIP_BYTES = 16 * 1024 * 1024
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_EXPANDED_BYTES = 32 * 1024 * 1024
MAX_MEMBERS = 256
MAX_ROWS = 500
MAX_COLUMNS = 32
MAX_IMAGE_PIXELS = 4_000_000
REQUIRED = ("name", "description", "price", "category", "image")
FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".gif": "GIF",
}
MIME = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}


class ImportRejected(ValueError):
    def __init__(self, detail, status_code=400):
        super().__init__(detail)
        self.status_code = status_code


def check_archive(archive, member_limit=MAX_EXPANDED_BYTES):
    members = archive.infolist()
    if len(members) > MAX_MEMBERS:
        raise ImportRejected("Archive has too many entries", 413)
    total = 0
    for info in members:
        if info.flag_bits & 1:
            raise ImportRejected("Encrypted archives are not supported")
        total += info.file_size
        if info.file_size > member_limit or total > MAX_EXPANDED_BYTES:
            raise ImportRejected("Archive expansion exceeds the import limit", 413)
        if info.file_size > 200 * max(1, info.compress_size):
            raise ImportRejected("Archive compression ratio exceeds the import limit", 413)
    return members


def image_payload(archive, member):
    suffix = PurePosixPath(member.filename).suffix.lower()
    expected = FORMATS.get(suffix)
    if expected is None:
        raise ValueError("Image must be JPEG, PNG, GIF or WebP")
    with archive.open(member) as stream:
        data = stream.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ImportRejected("Image exceeds the import limit", 413)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format != expected:
                    raise ValueError("Image content does not match its filename")
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValueError("Image dimensions exceed the import limit")
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Animated images are not supported")
                image.verify()
    except (
        UnidentifiedImageError,
        OSError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise ValueError("Image content is invalid") from None
    return base64.b64encode(data).decode("ascii"), MIME[expected]


def price_value(raw):
    try:
        if isinstance(raw, bool):
            raise ValueError
        value = Decimal(str(raw))
        if not value.is_finite() or value < 0 or value != value.to_integral_value():
            raise ValueError
        if value > 2**31 - 1:
            raise ValueError
        return int(value)
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        raise ValueError("Price must be a nonnegative whole number within 32-bit range") from None


def parse_products(excel_bytes, zip_bytes):
    """Validate completely before the caller performs any database writes.

    Structural/limit failures reject the request. Individual invalid product
    rows are reported and skipped, preserving valid rows as the original API did.
    """
    if len(excel_bytes) > MAX_EXCEL_BYTES or len(zip_bytes) > MAX_ZIP_BYTES:
        raise ImportRejected("Upload exceeds the import limit", 413)
    workbook = None
    try:
        with zipfile.ZipFile(io.BytesIO(excel_bytes)) as xlsx:
            check_archive(xlsx)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as images:
            members = check_archive(images, MAX_IMAGE_BYTES)
            lookup = {}
            for member in members:
                if member.is_dir():
                    continue
                basename = PurePosixPath(member.filename).name.casefold()
                if basename in lookup:
                    raise ImportRejected("Duplicate image filename in archive")
                lookup[basename] = member

            workbook = openpyxl.load_workbook(
                io.BytesIO(excel_bytes), read_only=True, data_only=True
            )
            sheet = workbook.active
            if sheet is None:
                raise ImportRejected("Workbook has no active sheet")
            # Ignore untrusted declared dimensions. Actual rows are bounded below.
            sheet.reset_dimensions()
            rows = sheet.iter_rows(values_only=True)
            header = [str(h).strip().lower() if h is not None else "" for h in next(rows, ())]
            if len(header) > MAX_COLUMNS:
                raise ImportRejected("Workbook has too many columns", 413)
            present = [h for h in header if h]
            if len(set(present)) != len(present):
                raise ImportRejected("Duplicate workbook column")
            if any(name not in header for name in REQUIRED):
                raise ImportRejected("Workbook is missing required columns: " + ", ".join(REQUIRED))
            products, errors = [], []
            retained_image_bytes = 0
            for row_num, row in enumerate(rows, 2):
                if row_num > MAX_ROWS + 1:
                    raise ImportRejected("Workbook has too many rows", 413)
                if len(row) > MAX_COLUMNS:
                    raise ImportRejected("Workbook has too many columns", 413)
                if all(cell is None for cell in row):
                    continue
                data = dict(zip(header, row))
                try:
                    for name in ("name", "description", "category", "image"):
                        value = str(data.get(name) or "").strip()
                        if not value or len(value) > 5000:
                            raise ValueError("Required fields must contain 1 to 5000 characters")
                        data[name] = value
                    price = price_value(data.get("price"))
                    member = lookup.get(data["image"].casefold())
                    if member is None:
                        raise ValueError("Matching image not found in archive")
                    retained_image_bytes += member.file_size
                    if retained_image_bytes > MAX_EXPANDED_BYTES:
                        raise ImportRejected("Referenced images exceed the import limit", 413)
                    encoded, content_type = image_payload(images, member)
                    products.append(
                        {
                            "name": data["name"],
                            "description": data["description"],
                            "price": price,
                            "category": data["category"],
                            "size": [
                                v.strip()
                                for v in str(data.get("size") or "M,L").split(",")
                                if v.strip()
                            ],
                            "color": [
                                v.strip()
                                for v in str(data.get("color") or "Black").split(",")
                                if v.strip()
                            ],
                            "image_data": encoded,
                            "image_content_type": content_type,
                        }
                    )
                except ImportRejected:
                    raise
                except ValueError as exc:
                    errors.append({"row": row_num, "reason": str(exc)})
            return products, errors
    except ImportRejected:
        raise
    except (
        ParseError,
        zipfile.BadZipFile,
        OSError,
        KeyError,
        ValueError,
        EOFError,
        RuntimeError,
        NotImplementedError,
    ):
        raise ImportRejected("Could not read workbook or image archive") from None
    finally:
        if workbook is not None:
            workbook.close()
