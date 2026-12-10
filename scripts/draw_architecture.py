"""Draw the implementation-grounded application map with Pillow."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT = next(
    p
    for p in [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    if Path(p).exists()
)
image = Image.new("RGB", (1600, 910), "#f4f7fc")
draw = ImageDraw.Draw(image)


def text(xy, value, size=22, color="#22354d"):
    draw.multiline_text(xy, value, font=ImageFont.truetype(FONT, size), fill=color, spacing=8)


def box(x, y, w, h, label, body, number, tested=False):
    draw.rounded_rectangle(
        (x, y, x + w, y + h),
        radius=18,
        fill="#e9f8ef" if tested else "white",
        outline="#bfd0e4",
        width=2,
    )
    draw.ellipse((x + 18, y + 18, x + 52, y + 52), fill="#247a4a" if tested else "#315c90")
    text((x + 29, y + 22), str(number), 20, "white")
    text((x + 65, y + 23), label, 25)
    text((x + 20, y + 75), body, 21)


def arrow(x, y, end):
    draw.line((x, y, end, y), fill="#52739b", width=4)
    draw.polygon([(end, y), (end - 12, y - 7), (end - 12, y + 7)], fill="#52739b")


text((50, 28), "LUXE | Clothing Store FDE", 38)
text((50, 85), "Bounded imports, guarded shopping agent and runtime integration", 23)
box(
    50,
    150,
    400,
    185,
    "Storefront",
    "Vanilla JavaScript\nCatalog, cart, account, admin\nShopping chat widget",
    1,
)
box(
    600,
    150,
    400,
    185,
    "FastAPI application",
    "Store and account routes\nBulk import and chat endpoints\nStatic frontend serving",
    2,
)
box(
    1150,
    150,
    400,
    185,
    "MongoDB",
    "Products, users, carts, orders\nDisposable MongoDB CI\nUnit tests use mongomock",
    3,
)
arrow(450, 240, 600)
arrow(1000, 240, 1150)
box(
    50,
    410,
    700,
    220,
    "Bulk import boundary",
    (
        "Bounded XLSX + ZIP reads and expansion\n"
        "Header, price and image validation\n"
        "Parse all rows before database insert\n"
        "Real HTTP/parser tests; controlled database"
    ),
    4,
    True,
)
box(
    850,
    410,
    700,
    220,
    "Guarded shopping assistant",
    (
        "Input guards > Pydantic AI > output guard\n"
        "Catalog search tool, up to 8 products\n"
        "Groq directly or optional Portkey gateway\n"
        "Controlled tool-loop tests; live models unverified"
    ),
    5,
    True,
)
box(
    50,
    700,
    1500,
    175,
    "Delivery boundary",
    (
        "Three work dates. Python checks, MongoDB integration and container CI.\n"
        "Admin identity trusts an email header. Inserts are not atomic or idempotent.\n"
        "Source credit retained; original license scope unresolved. No deployment claim."
    ),
    6,
)
image.save(ROOT / "docs/images/architecture.png")
