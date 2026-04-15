#!/usr/bin/env python3
"""
Logo processor: takes a local image/SVG file, auto-crops, resizes to target
dimensions on a square canvas, and saves as an optimised PNG.

This script handles the PROCESSING side — it expects the logo to already be
downloaded to a local file. The extraction/download is handled by the skill's
strategy cascade.

Supports: PNG, JPG, WebP, SVG, GIF, BMP, TIFF, and any format Pillow can open.

Usage:
    python process_logo.py <input_file> <site_url> [options]

Examples:
    python process_logo.py /tmp/logo.png "https://www.betandplay.com" --output-dir /outputs/
    python process_logo.py /tmp/logo.svg "https://www.rocketspin.com" --bg dark
    python process_logo.py /tmp/logo.jpg "https://www.voxcasino.com" --source-format jpg
"""

import argparse
import io
import os
import sys
from urllib.parse import urlparse

# Auto-install dependencies
for pkg, import_name in [("Pillow", "PIL"), ("cairosvg", "cairosvg"), ("requests", "requests")]:
    try:
        __import__(import_name)
    except ImportError:
        os.system(f"{sys.executable} -m pip install {pkg} --break-system-packages -q")

from PIL import Image, ImageChops
import cairosvg


def load_image(path: str) -> tuple[Image.Image, str]:
    """
    Load an image from a local file path. Returns (image, source_type).
    source_type is 'svg', 'jpg', or 'png' — used for downstream optimisation decisions.
    """
    ext = os.path.splitext(path)[1].lower()

    if ext == '.svg':
        # Render SVG at very high resolution for crisp downscaling.
        # SVGs rendered at low resolution look blurry when fitted into 250x250.
        with open(path, 'r') as f:
            svg_content = f.read()

        # Parse viewBox to get aspect ratio for smart sizing
        import re
        vb_match = re.search(r'viewBox="([^"]+)"', svg_content)
        if vb_match:
            parts = vb_match.group(1).split()
            vb_w, vb_h = float(parts[2]), float(parts[3])
        else:
            w_match = re.search(r'width="(\d+)"', svg_content)
            h_match = re.search(r'height="(\d+)"', svg_content)
            vb_w = float(w_match.group(1)) if w_match else 100
            vb_h = float(h_match.group(1)) if h_match else 100

        # Render at ~5000px on the longest side for maximum quality
        scale = 5000 / max(vb_w, vb_h)
        render_w = int(vb_w * scale)
        render_h = int(vb_h * scale)

        png_data = cairosvg.svg2png(
            bytestring=svg_content.encode('utf-8'),
            output_width=render_w,
            output_height=render_h
        )
        img = Image.open(io.BytesIO(png_data)).convert('RGBA')
        print(f"SVG rendered at {render_w}x{render_h} (from {vb_w}x{vb_h} viewBox)")
        return img, 'svg'

    else:
        img = Image.open(path)
        source_type = 'jpg' if ext in ('.jpg', '.jpeg') else 'png'
        print(f"Loaded: {img.size[0]}x{img.size[1]}, mode={img.mode}, format={img.format}")
        return img, source_type


def detect_background(img: Image.Image) -> tuple:
    """
    Detect the background colour of a logo image.
    Samples corners and returns the most common colour.
    For RGBA images with transparency, returns None (needs explicit bg).
    """
    if img.mode == 'RGBA':
        # Check if corners are transparent
        corners = [
            img.getpixel((2, 2)),
            img.getpixel((img.width - 3, 2)),
            img.getpixel((2, img.height - 3)),
            img.getpixel((img.width - 3, img.height - 3)),
        ]
        # If most corners are transparent, the logo needs a background
        transparent_count = sum(1 for c in corners if c[3] < 128)
        if transparent_count >= 3:
            return None  # transparent — caller must decide bg colour
        # Otherwise use the non-transparent corner colour
        opaque = [c[:3] for c in corners if c[3] >= 128]
        return opaque[0] if opaque else None

    # RGB image — sample corners
    corners = [
        img.getpixel((2, 2)),
        img.getpixel((img.width - 3, 2)),
        img.getpixel((2, img.height - 3)),
        img.getpixel((img.width - 3, img.height - 3)),
    ]
    # Return most common corner colour
    from collections import Counter
    return Counter(corners).most_common(1)[0][0]


def is_light_colour(rgb: tuple) -> bool:
    """Check if a colour is light (luminance > 128)."""
    r, g, b = rgb[:3]
    return (0.299 * r + 0.587 * g + 0.114 * b) > 128


def composite_onto_background(img: Image.Image, bg_color: tuple) -> Image.Image:
    """Composite an RGBA image onto a solid background colour."""
    if img.mode != 'RGBA':
        return img.convert('RGB')
    background = Image.new('RGBA', img.size, (*bg_color, 255))
    composited = Image.alpha_composite(background, img)
    return composited.convert('RGB')


def auto_crop(img: Image.Image, bg_color: tuple, padding: int = 10) -> Image.Image:
    """Remove excess background space around the logo content."""
    bg = Image.new('RGB', img.size, bg_color)
    diff = ImageChops.difference(img.convert('RGB') if img.mode != 'RGB' else img, bg).convert('L')
    bbox = diff.getbbox()

    if bbox is None:
        print("Warning: could not detect content bounds, returning original")
        return img

    left = max(0, bbox[0] - padding)
    top = max(0, bbox[1] - padding)
    right = min(img.width, bbox[2] + padding)
    bottom = min(img.height, bbox[3] + padding)

    cropped = img.crop((left, top, right, bottom))
    print(f"Auto-cropped: {img.size[0]}x{img.size[1]} → {cropped.size[0]}x{cropped.size[1]}")
    return cropped


def fit_to_canvas(img: Image.Image, target_w: int, target_h: int, bg_color: tuple, margin: int = 15) -> Image.Image:
    """Resize image to fit within target dimensions, centered on a canvas."""
    # Ensure RGB
    if img.mode == 'RGBA':
        img = composite_onto_background(img, bg_color)
    elif img.mode != 'RGB':
        img = img.convert('RGB')

    canvas = Image.new('RGB', (target_w, target_h), bg_color)

    usable_w = target_w - 2 * margin
    usable_h = target_h - 2 * margin
    scale = min(usable_w / img.width, usable_h / img.height)

    new_w = int(img.width * scale)
    new_h = int(img.height * scale)

    resized = img.resize((new_w, new_h), Image.LANCZOS)
    x_off = (target_w - new_w) // 2
    y_off = (target_h - new_h) // 2
    canvas.paste(resized, (x_off, y_off))

    print(f"Canvas: {target_w}x{target_h}, logo: {new_w}x{new_h} at ({x_off}, {y_off})")
    return canvas


def smart_save(canvas: Image.Image, output_path: str, source_type: str):
    """
    Save the final image as optimised PNG.

    Always saves full RGB — quantization tends to make text and edges look
    grainy, even when cleaning up JPEG artifacts. The file size difference
    (typically 10-15 KB vs 8-12 KB) isn't worth the quality loss.
    """
    canvas.save(output_path, 'PNG', optimize=True)

    file_size = os.path.getsize(output_path)
    print(f"\nSaved: {output_path}")
    print(f"File size: {file_size:,} bytes ({file_size / 1024:.1f} KB)")
    return output_path


def generate_filename(site_url: str) -> str:
    """
    Generate filename from site URL: betandplay.png, vox-casino.png, etc.
    Simple slug — no dimensions in the name. The user renames these a lot
    so keeping them short and clean matters.
    """
    domain = urlparse(site_url).netloc.replace('www.', '')
    parts = domain.split('.')
    # Handle multi-part TLDs: .co.uk, .com.au, etc.
    if len(parts) >= 3 and parts[-1] in ('uk', 'au', 'nz', 'za', 'br', 'jp'):
        slug = '.'.join(parts[:-2])
    elif len(parts) >= 2:
        slug = '.'.join(parts[:-1])
    else:
        slug = domain
    slug = slug.replace('.', '-')
    return f"{slug}.png"


def main():
    parser = argparse.ArgumentParser(description="Process a logo image into a web-optimised square PNG")
    parser.add_argument("input_file", help="Path to the local image/SVG file")
    parser.add_argument("site_url", help="The website the logo belongs to (for naming)")
    parser.add_argument("--size", default="250x250", help="Target size as WxH (default: 250x250)")
    parser.add_argument("--output-dir", default=".", help="Directory to save the output file")
    parser.add_argument("--bg", default="auto", help="Background: 'auto', 'dark', 'light', 'white', 'black', or R,G,B")
    parser.add_argument("--source-format", default="auto", choices=["auto", "svg", "jpg", "png"],
                        help="Source format hint for optimisation (default: auto-detect from extension)")

    args = parser.parse_args()

    # Parse size
    width, height = map(int, args.size.lower().split('x'))
    print(f"Target: {width}x{height}")

    # Load image
    img, source_type = load_image(args.input_file)
    if args.source_format != 'auto':
        source_type = args.source_format

    # Determine background colour
    if args.bg == 'auto':
        detected_bg = detect_background(img)
        if detected_bg is None:
            # Transparent logo — need to decide. Most casino logos are designed for dark backgrounds.
            bg_color = (20, 20, 35)
            print(f"Transparent logo — using dark background: {bg_color}")
        else:
            bg_color = detected_bg
            print(f"Detected background: {bg_color}")
    elif args.bg == 'dark':
        bg_color = (20, 20, 35)
    elif args.bg == 'light' or args.bg == 'white':
        bg_color = (255, 255, 255)
    elif args.bg == 'black':
        bg_color = (0, 0, 0)
    elif ',' in args.bg:
        bg_color = tuple(int(x) for x in args.bg.split(','))
    else:
        bg_color = (20, 20, 35)

    # Composite transparency onto background
    if img.mode == 'RGBA':
        composited = composite_onto_background(img, bg_color)
    else:
        composited = img.convert('RGB')

    # Auto-crop
    cropped = auto_crop(composited, bg_color, padding=8)

    # Fit to canvas
    canvas = fit_to_canvas(cropped, width, height, bg_color, margin=15)

    # Generate filename and save
    filename = generate_filename(args.site_url)
    output_path = os.path.join(args.output_dir, filename)
    smart_save(canvas, output_path, source_type)

    return output_path


if __name__ == "__main__":
    main()
