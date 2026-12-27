"""Render the app's favicon.svg into a multi-size Windows icon for the desktop executable.

usage: python packaging/make_icon.py OUT.ico      (needs: pip install pillow resvg-py)
"""

import io
import sys
from pathlib import Path

import resvg_py
from PIL import Image

SVG = Path(__file__).resolve().parent.parent / "mygentree" / "static" / "favicon.svg"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def make_icon(ico):
    """Write ``ico`` with each size rendered from the SVG (crisper than scaling one bitmap down)."""
    images = [Image.open(io.BytesIO(resvg_py.svg_to_bytes(svg_path=str(SVG), width=n, height=n))) for n in SIZES]
    images[-1].save(ico, sizes=[(n, n) for n in SIZES], append_images=images[:-1])
    return str(ico)


if __name__ == "__main__":
    make_icon(sys.argv[1])
