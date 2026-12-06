# Bulk product import contract

`POST /products/bulk-upload` accepts an XLSX workbook and ZIP of images. Required
header names are name, description, price, category and image, case-insensitive.
Size and color remain optional comma-separated values. Image references match
case-insensitive basenames; folders are ignored. Ambiguous basenames reject the
request. The importer never extracts archive members to disk.

Limits:

| Boundary | Limit |
| --- | --- |
| Encoded XLSX | 4 MiB |
| Encoded image ZIP | 16 MiB |
| Expanded archive, independently per file | 32 MiB |
| ZIP entries, including directories | 256 |
| Image member | 2 MiB |
| Referenced image bytes, including repeated references | 32 MiB |
| Image dimensions | 4 million pixels |
| Workbook rows after header, including blank rows | 500 |
| Workbook columns | 32 |
| Compression ratio per member | 200:1 |
| Required text fields | 1 to 5000 characters |
| Price | Whole integer, 0 through 2147483647 |

Bool, fractional, negative and nonfinite prices are row errors. Supported images
are JPEG, PNG, GIF and WebP. Pillow verifies the image and its declared extension;
animated images and unknown formats are row errors. This is not malware scanning.
Archive CRC failures, encrypted ZIPs, invalid containers, duplicate headers and
missing required columns reject the request. Size limits return 413; structural
errors return 400. Row errors return the original worksheet row number, with valid
rows still eligible for insertion. Completely invalid rows cause no DB call.
The JSON `/products/bulk` path now rejects empty batches and more than 500 products.

Parsing and insertion run in a worker thread; uploads close in the route's finally
block, workbooks close in the parser's finally block, and ZIP handles use context
managers. All parsing completes before any database insert. This does not make
`insert_many` atomic. Partial database writes, concurrent calls and repeated
imports need separate reconciliation/idempotency work.

Uploaded files are already multipart-parsed when route limits run. Parser memory,
server request bodies, thread capacity and process concurrency are separate limits.
The tests exercise isolated routes with a controlled admin dependency, plus a
missing-header denial case. Header trust itself remains a known security gap.

References used for API behavior: [FastAPI UploadFile](https://fastapi.tiangolo.com/tutorial/request-files/)
and [Pillow Image verification](https://pillow.readthedocs.io/en/stable/reference/Image.html).
