"""Shared look for the profile SVG cards: Poppins, embedded so GitHub can draw it."""
import base64
from pathlib import Path

FONT = "Poppins, sans-serif"
MONO = "Consolas, 'Courier New', monospace"
FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
WEIGHTS = (
    ("Poppins-Regular.ttf", 400),
    ("Poppins-SemiBold.ttf", 600),
    ("Poppins-Bold.ttf", 700),
)


def font_face_css():
    parts = []
    for name, weight in WEIGHTS:
        data = base64.b64encode((FONT_DIR / name).read_bytes()).decode("ascii")
        parts.append(
            "@font-face{font-family:Poppins;font-style:normal;font-weight:%d;"
            "src:url(data:font/ttf;base64,%s) format('truetype');}" % (weight, data)
        )
    return "".join(parts)
