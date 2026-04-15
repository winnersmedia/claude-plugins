#!/usr/bin/env python3
"""
Logo Extractor Web App
A Flask web app that extracts casino logos from URLs and produces
web-optimised 250×250 PNGs.

Usage:
    python app.py
    → Open http://localhost:5000 in your browser

Strategies (in order):
    1. Direct fetch — look for logo in page HTML
    2. LCB.org fallback — search for the casino on lcb.org
    3. Google favicon API — last resort (icon only, not full logo)
"""

import io
import os
import re
import sys
import json
import time
import shutil
import tempfile
import traceback
from urllib.parse import urlparse, quote_plus
from collections import Counter

# ── Auto-install dependencies ──────────────────────────────────────────────
for pkg, import_name in [
    ("flask", "flask"), ("Pillow", "PIL"), ("cairosvg", "cairosvg"),
    ("requests", "requests"), ("beautifulsoup4", "bs4"),
]:
    try:
        __import__(import_name)
    except ImportError:
        os.system(f"{sys.executable} -m pip install {pkg} --break-system-packages -q")

from flask import Flask, request, jsonify, send_file, render_template_string
from PIL import Image, ImageChops
from bs4 import BeautifulSoup
import cairosvg
import requests as http_requests

app = Flask(__name__)

# ── Configuration ──────────────────────────────────────────────────────────
OUTPUT_DIR = os.environ.get("LOGO_OUTPUT_DIR", os.path.join(os.path.dirname(__file__), "logos"))
os.makedirs(OUTPUT_DIR, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
TIMEOUT = 15


# ═══════════════════════════════════════════════════════════════════════════
# IMAGE PROCESSING (from process_logo.py)
# ═══════════════════════════════════════════════════════════════════════════

def load_image(path: str) -> tuple:
    """Load image from local file. Returns (image, source_type)."""
    ext = os.path.splitext(path)[1].lower()

    if ext == ".svg":
        with open(path, "r") as f:
            svg_content = f.read()

        vb_match = re.search(r'viewBox="([^"]+)"', svg_content)
        if vb_match:
            parts = vb_match.group(1).split()
            vb_w, vb_h = float(parts[2]), float(parts[3])
        else:
            w_match = re.search(r'width="(\d+)"', svg_content)
            h_match = re.search(r'height="(\d+)"', svg_content)
            vb_w = float(w_match.group(1)) if w_match else 100
            vb_h = float(h_match.group(1)) if h_match else 100

        scale = 5000 / max(vb_w, vb_h)
        render_w = int(vb_w * scale)
        render_h = int(vb_h * scale)

        png_data = cairosvg.svg2png(
            bytestring=svg_content.encode("utf-8"),
            output_width=render_w,
            output_height=render_h,
        )
        img = Image.open(io.BytesIO(png_data)).convert("RGBA")
        return img, "svg"
    else:
        img = Image.open(path)
        source_type = "jpg" if ext in (".jpg", ".jpeg") else "png"
        return img, source_type


def detect_background(img: Image.Image):
    """Detect background colour from corner pixels."""
    if img.mode == "RGBA":
        corners = [
            img.getpixel((2, 2)),
            img.getpixel((img.width - 3, 2)),
            img.getpixel((2, img.height - 3)),
            img.getpixel((img.width - 3, img.height - 3)),
        ]
        transparent_count = sum(1 for c in corners if c[3] < 128)
        if transparent_count >= 3:
            return None
        opaque = [c[:3] for c in corners if c[3] >= 128]
        return opaque[0] if opaque else None

    corners = [
        img.getpixel((2, 2)),
        img.getpixel((img.width - 3, 2)),
        img.getpixel((2, img.height - 3)),
        img.getpixel((img.width - 3, img.height - 3)),
    ]
    return Counter(corners).most_common(1)[0][0]


def composite_onto_background(img: Image.Image, bg_color: tuple) -> Image.Image:
    if img.mode != "RGBA":
        return img.convert("RGB")
    background = Image.new("RGBA", img.size, (*bg_color, 255))
    composited = Image.alpha_composite(background, img)
    return composited.convert("RGB")


def auto_crop(img: Image.Image, bg_color: tuple, padding: int = 10) -> Image.Image:
    bg = Image.new("RGB", img.size, bg_color)
    diff = ImageChops.difference(
        img.convert("RGB") if img.mode != "RGB" else img, bg
    ).convert("L")
    bbox = diff.getbbox()
    if bbox is None:
        return img
    left = max(0, bbox[0] - padding)
    top = max(0, bbox[1] - padding)
    right = min(img.width, bbox[2] + padding)
    bottom = min(img.height, bbox[3] + padding)
    return img.crop((left, top, right, bottom))


def fit_to_canvas(img: Image.Image, target_w: int, target_h: int,
                  bg_color: tuple, margin: int = 15) -> Image.Image:
    if img.mode == "RGBA":
        img = composite_onto_background(img, bg_color)
    elif img.mode != "RGB":
        img = img.convert("RGB")

    canvas = Image.new("RGB", (target_w, target_h), bg_color)
    usable_w = target_w - 2 * margin
    usable_h = target_h - 2 * margin
    scale = min(usable_w / img.width, usable_h / img.height)
    new_w = int(img.width * scale)
    new_h = int(img.height * scale)
    resized = img.resize((new_w, new_h), Image.LANCZOS)
    x_off = (target_w - new_w) // 2
    y_off = (target_h - new_h) // 2
    canvas.paste(resized, (x_off, y_off))
    return canvas


def generate_filename(site_url: str) -> str:
    domain = urlparse(site_url).netloc.replace("www.", "")
    parts = domain.split(".")
    if len(parts) >= 3 and parts[-1] in ("uk", "au", "nz", "za", "br", "jp"):
        slug = ".".join(parts[:-2])
    elif len(parts) >= 2:
        slug = ".".join(parts[:-1])
    else:
        slug = domain
    slug = slug.replace(".", "-")
    return f"{slug}.png"


def process_logo(source_path: str, site_url: str, bg_override: str = "auto",
                 target_size: tuple = (250, 250)) -> str:
    """
    Process a downloaded logo source into a 250×250 PNG.
    Returns the output file path.
    """
    img, source_type = load_image(source_path)

    # Background colour
    if bg_override == "auto":
        detected_bg = detect_background(img)
        bg_color = detected_bg if detected_bg else (20, 20, 35)
    elif bg_override == "dark":
        bg_color = (20, 20, 35)
    elif bg_override in ("light", "white"):
        bg_color = (255, 255, 255)
    elif "," in bg_override:
        bg_color = tuple(int(x) for x in bg_override.split(","))
    else:
        bg_color = (20, 20, 35)

    # Composite transparency
    if img.mode == "RGBA":
        composited = composite_onto_background(img, bg_color)
    else:
        composited = img.convert("RGB")

    # Crop and fit
    cropped = auto_crop(composited, bg_color, padding=8)
    canvas = fit_to_canvas(cropped, target_size[0], target_size[1], bg_color, margin=15)

    # Save
    filename = generate_filename(site_url)
    output_path = os.path.join(OUTPUT_DIR, filename)
    canvas.save(output_path, "PNG", optimize=True)

    file_size = os.path.getsize(output_path)
    return output_path, filename, file_size


# ═══════════════════════════════════════════════════════════════════════════
# LOGO EXTRACTION STRATEGIES
# ═══════════════════════════════════════════════════════════════════════════

def normalise_url(url: str) -> str:
    """Ensure URL has a scheme."""
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def find_logo_in_html(html: str, base_url: str) -> list:
    """
    Parse HTML and return candidate logo URLs, ranked by confidence.
    """
    soup = BeautifulSoup(html, "html.parser")
    candidates = []
    parsed = urlparse(base_url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    def resolve(src):
        if not src:
            return None
        if src.startswith("data:"):
            return None
        if src.startswith("//"):
            return "https:" + src
        if src.startswith("/"):
            return base + src
        if src.startswith("http"):
            return src
        return base + "/" + src

    # 1. <img> tags with logo indicators
    for img in soup.find_all("img"):
        src = img.get("src", "")
        alt = img.get("alt", "").lower()
        cls = " ".join(img.get("class", [])).lower()
        parent_cls = " ".join(img.parent.get("class", [])).lower() if img.parent else ""

        score = 0
        if "logo" in src.lower():
            score += 10
        if "logo" in alt:
            score += 8
        if "logo" in cls:
            score += 8
        if "logo" in parent_cls:
            score += 5
        if "brand" in cls or "brand" in parent_cls:
            score += 4
        if "header" in parent_cls:
            score += 3
        # Penalise tiny images (likely icons)
        width = img.get("width")
        height = img.get("height")
        if width and int(width) < 30:
            score -= 5
        if height and int(height) < 30:
            score -= 5

        resolved = resolve(src)
        if resolved and score > 0:
            candidates.append((score, resolved, "img"))

    # 2. CSS background images with "logo"
    for tag in soup.find_all(style=True):
        style = tag["style"]
        bg_match = re.search(r'url\(["\']?([^"\')\s]+)["\']?\)', style)
        if bg_match:
            url_str = bg_match.group(1)
            if "logo" in url_str.lower() or "logo" in " ".join(tag.get("class", [])).lower():
                resolved = resolve(url_str)
                if resolved:
                    candidates.append((7, resolved, "css-bg"))

    # 3. <link rel="icon"> or <link rel="apple-touch-icon"> (lower priority)
    for link in soup.find_all("link", rel=True):
        rels = [r.lower() for r in link["rel"]]
        if any(r in rels for r in ["icon", "apple-touch-icon", "apple-touch-icon-precomposed"]):
            href = resolve(link.get("href"))
            if href:
                # Prefer apple-touch-icon (larger)
                score = 3 if "apple" in str(rels) else 1
                candidates.append((score, href, "favicon"))

    # 4. Inline SVGs with logo class/id
    for svg in soup.find_all("svg"):
        svg_cls = " ".join(svg.get("class", [])).lower()
        svg_id = (svg.get("id") or "").lower()
        parent_cls = " ".join(svg.parent.get("class", [])).lower() if svg.parent else ""
        if "logo" in svg_cls or "logo" in svg_id or "logo" in parent_cls:
            # Return the SVG markup itself
            svg_str = str(svg)
            candidates.append((12, svg_str, "inline-svg"))

    # Sort by score descending
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates


def download_file(url: str, dest_path: str) -> bool:
    """Download a URL to a local file. Returns True on success."""
    try:
        r = http_requests.get(url, headers=HEADERS, timeout=TIMEOUT, stream=True)
        r.raise_for_status()
        content_type = r.headers.get("content-type", "")
        # Reject HTML responses (error pages, captchas)
        if "text/html" in content_type and not url.endswith(".svg"):
            return False
        with open(dest_path, "wb") as f:
            for chunk in r.iter_content(8192):
                f.write(chunk)
        # Verify it's a real image
        if os.path.getsize(dest_path) < 100:
            return False
        return True
    except Exception:
        return False


def strategy_direct(url: str, log: list) -> str:
    """
    Strategy 1: Fetch the page HTML and look for logo images.
    Returns path to downloaded logo source, or None.
    """
    log.append({"step": "direct", "status": "trying", "detail": f"Fetching {url}"})
    try:
        r = http_requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
        if r.status_code != 200:
            log.append({"step": "direct", "status": "failed", "detail": f"HTTP {r.status_code}"})
            return None

        html = r.text
        candidates = find_logo_in_html(html, url)

        if not candidates:
            log.append({"step": "direct", "status": "failed", "detail": "No logo candidates found in HTML"})
            return None

        log.append({"step": "direct", "status": "searching",
                     "detail": f"Found {len(candidates)} candidate(s)"})

        for score, source, source_type in candidates:
            if source_type == "inline-svg":
                # Save inline SVG directly
                tmp = tempfile.NamedTemporaryFile(suffix=".svg", delete=False, dir=tempfile.gettempdir())
                # Ensure it has the xml header and svg namespace
                svg_content = source
                if 'xmlns' not in svg_content:
                    svg_content = svg_content.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"', 1)
                tmp.write(svg_content.encode("utf-8"))
                tmp.close()
                log.append({"step": "direct", "status": "success",
                            "detail": f"Extracted inline SVG (score: {score})"})
                return tmp.name

            # It's a URL — try to download
            ext = ".png"
            if ".svg" in source.lower():
                ext = ".svg"
            elif ".jpg" in source.lower() or ".jpeg" in source.lower():
                ext = ".jpg"
            elif ".webp" in source.lower():
                ext = ".webp"

            tmp = tempfile.NamedTemporaryFile(suffix=ext, delete=False, dir=tempfile.gettempdir())
            tmp.close()

            if download_file(source, tmp.name):
                # Verify it's a valid image
                try:
                    if ext == ".svg":
                        with open(tmp.name, "r") as f:
                            content = f.read()
                        if "<svg" in content.lower():
                            log.append({"step": "direct", "status": "success",
                                        "detail": f"Downloaded SVG from {source[:80]}"})
                            return tmp.name
                    else:
                        test_img = Image.open(tmp.name)
                        test_img.verify()
                        log.append({"step": "direct", "status": "success",
                                    "detail": f"Downloaded {ext} from {source[:80]} ({score})"})
                        return tmp.name
                except Exception:
                    pass

            os.unlink(tmp.name)

        log.append({"step": "direct", "status": "failed", "detail": "None of the candidates were downloadable"})
        return None

    except Exception as e:
        log.append({"step": "direct", "status": "failed", "detail": str(e)[:200]})
        return None


def strategy_lcb(site_url: str, log: list) -> str:
    """
    Strategy 2: Search LCB.org for the casino logo.
    Returns path to downloaded logo source, or None.
    """
    # Extract casino name from domain
    domain = urlparse(site_url).netloc.replace("www.", "")
    casino_name = domain.split(".")[0]

    log.append({"step": "lcb", "status": "trying",
                "detail": f"Searching LCB for '{casino_name}'"})

    # Search LCB
    search_url = f"https://www.google.com/search?q={quote_plus(casino_name + ' site:lcb.org')}&num=5"
    try:
        r = http_requests.get(search_url, headers=HEADERS, timeout=TIMEOUT)
        # Extract LCB URLs from search results
        lcb_urls = re.findall(r'https?://(?:www\.)?lcb\.org/[^\s"<>]+', r.text)
        lcb_urls = list(dict.fromkeys(lcb_urls))  # dedupe

        if not lcb_urls:
            # Try direct LCB search
            lcb_search = f"https://www.lcb.org/search?q={quote_plus(casino_name)}"
            r2 = http_requests.get(lcb_search, headers=HEADERS, timeout=TIMEOUT)
            lcb_urls = re.findall(r'https?://(?:www\.)?lcb\.org/casino/[^\s"<>]+', r2.text)

        if not lcb_urls:
            log.append({"step": "lcb", "status": "failed", "detail": "No LCB pages found"})
            return None

        # Visit the first casino page on LCB
        for lcb_url in lcb_urls[:3]:
            # Clean the URL
            lcb_url = lcb_url.rstrip("'\".,;)")
            if "/casino/" not in lcb_url and "/online-casino/" not in lcb_url:
                continue

            log.append({"step": "lcb", "status": "searching",
                        "detail": f"Checking {lcb_url[:80]}"})

            try:
                r3 = http_requests.get(lcb_url, headers=HEADERS, timeout=TIMEOUT)
                if r3.status_code != 200:
                    continue

                # Look for the colored_logos pattern (best quality — 350×350)
                colored_matches = re.findall(
                    r'https?://a1\.lcb\.org/system/modules/casino/colored_logos/attachments/\d+/\d+/\d+/original/[^"\'<>\s]+',
                    r3.text
                )
                # Also look for regular logos
                logo_matches = re.findall(
                    r'https?://a1\.lcb\.org/system/modules/casino/logos/attachments/\d+/\d+/\d+/original/[^"\'<>\s]+',
                    r3.text
                )
                # And any img with casino logo
                all_logo_urls = colored_matches + logo_matches

                # Also search for any a1.lcb.org image with the casino name
                generic_matches = re.findall(
                    r'https?://a1\.lcb\.org/[^"\'<>\s]+\.(?:png|jpg|jpeg|svg|webp)',
                    r3.text, re.IGNORECASE
                )
                # Filter to ones that look like logos
                for gm in generic_matches:
                    if "logo" in gm.lower() or "colored" in gm.lower():
                        if gm not in all_logo_urls:
                            all_logo_urls.append(gm)

                if not all_logo_urls:
                    # Fallback: look for any large image with casino name
                    soup = BeautifulSoup(r3.text, "html.parser")
                    for img in soup.find_all("img"):
                        src = img.get("src", "")
                        if casino_name.lower() in src.lower() and "logo" in src.lower():
                            all_logo_urls.append(src)

                if not all_logo_urls:
                    continue

                # Try to download the best one (colored_logos first)
                for logo_url in all_logo_urls:
                    # Ensure we get original size, not thumb
                    logo_url = logo_url.replace("/thumb/", "/original/").replace("/middle/", "/original/")

                    ext = ".jpg"
                    if ".png" in logo_url.lower():
                        ext = ".png"
                    elif ".svg" in logo_url.lower():
                        ext = ".svg"

                    tmp = tempfile.NamedTemporaryFile(suffix=ext, delete=False, dir=tempfile.gettempdir())
                    tmp.close()

                    if download_file(logo_url, tmp.name):
                        try:
                            test_img = Image.open(tmp.name)
                            test_img.verify()
                            log.append({"step": "lcb", "status": "success",
                                        "detail": f"Downloaded from LCB: {logo_url[:80]}"})
                            return tmp.name
                        except Exception:
                            pass
                    os.unlink(tmp.name)

            except Exception:
                continue

        log.append({"step": "lcb", "status": "failed", "detail": "Could not download any LCB logos"})
        return None

    except Exception as e:
        log.append({"step": "lcb", "status": "failed", "detail": str(e)[:200]})
        return None


def strategy_google_images(site_url: str, log: list) -> str:
    """
    Strategy 3: Search Google Images for the casino logo.
    Returns path to downloaded logo, or None.
    """
    domain = urlparse(site_url).netloc.replace("www.", "")
    casino_name = domain.split(".")[0]

    log.append({"step": "google", "status": "trying",
                "detail": f"Searching Google Images for '{casino_name} casino logo'"})

    try:
        search_url = (
            f"https://www.google.com/search?q={quote_plus(casino_name + ' casino logo')}"
            f"&tbm=isch&tbs=isz:m"
        )
        r = http_requests.get(search_url, headers=HEADERS, timeout=TIMEOUT)

        # Extract image URLs from Google Image results
        # Google embeds image URLs in various formats
        img_urls = re.findall(r'"(https?://[^"]+\.(?:png|jpg|jpeg|svg|webp))"', r.text, re.IGNORECASE)
        # Filter out Google's own URLs and tiny thumbnails
        img_urls = [u for u in img_urls if "google.com" not in u and "gstatic.com" not in u]
        img_urls = list(dict.fromkeys(img_urls))[:10]  # dedupe, take top 10

        for img_url in img_urls:
            ext = ".png"
            for e in [".jpg", ".jpeg", ".svg", ".webp"]:
                if e in img_url.lower():
                    ext = e
                    break

            tmp = tempfile.NamedTemporaryFile(suffix=ext, delete=False, dir=tempfile.gettempdir())
            tmp.close()

            if download_file(img_url, tmp.name):
                try:
                    test_img = Image.open(tmp.name)
                    test_img.verify()
                    # Check it's reasonably sized (not a tiny icon)
                    test_img = Image.open(tmp.name)
                    if test_img.width >= 50 and test_img.height >= 50:
                        log.append({"step": "google", "status": "success",
                                    "detail": f"Downloaded from Google: {img_url[:80]}"})
                        return tmp.name
                except Exception:
                    pass
                os.unlink(tmp.name)

        log.append({"step": "google", "status": "failed", "detail": "No usable images found"})
        return None

    except Exception as e:
        log.append({"step": "google", "status": "failed", "detail": str(e)[:200]})
        return None


def strategy_favicon(site_url: str, log: list) -> str:
    """
    Strategy 4 (last resort): Google Favicon API.
    Only returns an icon, not a full logo. Max ~180px.
    """
    domain = urlparse(site_url).netloc
    favicon_url = f"https://www.google.com/s2/favicons?domain={domain}&sz=256"

    log.append({"step": "favicon", "status": "trying",
                "detail": f"Trying Google Favicon API for {domain}"})

    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False, dir=tempfile.gettempdir())
    tmp.close()

    if download_file(favicon_url, tmp.name):
        try:
            test_img = Image.open(tmp.name)
            test_img.verify()
            log.append({"step": "favicon", "status": "success",
                        "detail": f"Got favicon ({Image.open(tmp.name).size})"})
            return tmp.name
        except Exception:
            pass

    log.append({"step": "favicon", "status": "failed", "detail": "Favicon API failed"})
    return None


# ═══════════════════════════════════════════════════════════════════════════
# MAIN EXTRACTION PIPELINE
# ═══════════════════════════════════════════════════════════════════════════

def extract_logo(url: str, bg: str = "auto") -> dict:
    """
    Run the full extraction pipeline for a given URL.
    Returns dict with result info.
    """
    url = normalise_url(url)
    log = []
    source_path = None

    # Try each strategy in order
    strategies = [
        ("Direct fetch", strategy_direct, [url]),
        ("LCB.org", strategy_lcb, [url]),
        ("Google Images", strategy_google_images, [url]),
        ("Favicon API", strategy_favicon, [url]),
    ]

    for name, func, args in strategies:
        source_path = func(*args, log=log)
        if source_path:
            break

    if not source_path:
        return {
            "success": False,
            "error": "Could not find or download a logo from any source",
            "log": log,
        }

    # Process the logo
    try:
        output_path, filename, file_size = process_logo(source_path, url, bg_override=bg)

        # Clean up temp source
        try:
            os.unlink(source_path)
        except Exception:
            pass

        return {
            "success": True,
            "filename": filename,
            "file_size": file_size,
            "file_size_kb": round(file_size / 1024, 1),
            "output_path": output_path,
            "log": log,
        }
    except Exception as e:
        return {
            "success": False,
            "error": f"Processing failed: {str(e)}",
            "log": log,
            "traceback": traceback.format_exc(),
        }


# ═══════════════════════════════════════════════════════════════════════════
# FLASK ROUTES
# ═══════════════════════════════════════════════════════════════════════════

@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/extract", methods=["POST"])
def api_extract():
    data = request.get_json()
    url = data.get("url", "").strip()
    bg = data.get("bg", "auto")

    if not url:
        return jsonify({"success": False, "error": "No URL provided"}), 400

    result = extract_logo(url, bg=bg)
    return jsonify(result)


@app.route("/api/logos")
def api_list_logos():
    """List all extracted logos."""
    logos = []
    for f in sorted(os.listdir(OUTPUT_DIR)):
        if f.endswith(".png"):
            path = os.path.join(OUTPUT_DIR, f)
            logos.append({
                "filename": f,
                "size_kb": round(os.path.getsize(path) / 1024, 1),
                "modified": os.path.getmtime(path),
            })
    logos.sort(key=lambda x: x["modified"], reverse=True)
    return jsonify(logos)


@app.route("/api/logos/<filename>")
def api_get_logo(filename):
    """Serve a logo file."""
    path = os.path.join(OUTPUT_DIR, filename)
    if not os.path.exists(path):
        return jsonify({"error": "Not found"}), 404
    return send_file(path, mimetype="image/png")


@app.route("/api/logos/<filename>", methods=["DELETE"])
def api_delete_logo(filename):
    """Delete a logo file."""
    path = os.path.join(OUTPUT_DIR, filename)
    if os.path.exists(path):
        os.unlink(path)
        return jsonify({"success": True})
    return jsonify({"error": "Not found"}), 404


# ═══════════════════════════════════════════════════════════════════════════
# HTML TEMPLATE
# ═══════════════════════════════════════════════════════════════════════════

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Logo Extractor</title>
<style>
  :root {
    --bg: #0f1117;
    --surface: #1a1d27;
    --surface2: #242836;
    --border: #2e3345;
    --text: #e4e7f0;
    --text-dim: #8b90a5;
    --accent: #6c72ff;
    --accent-hover: #7f84ff;
    --success: #34d399;
    --error: #f87171;
    --warn: #fbbf24;
  }

  * { margin: 0; padding: 0; box-sizing: border-box; }

  body {
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    min-height: 100vh;
  }

  .container {
    max-width: 900px;
    margin: 0 auto;
    padding: 2rem 1.5rem;
  }

  header {
    display: flex;
    align-items: center;
    gap: 1rem;
    margin-bottom: 2.5rem;
    padding-bottom: 1.5rem;
    border-bottom: 1px solid var(--border);
  }

  header .icon {
    width: 44px;
    height: 44px;
    background: var(--accent);
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.4rem;
    flex-shrink: 0;
  }

  header h1 {
    font-size: 1.5rem;
    font-weight: 600;
  }

  header p {
    color: var(--text-dim);
    font-size: 0.9rem;
    margin-top: 0.2rem;
  }

  /* ── Extract form ──────────────────────────────── */
  .extract-form {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 1.5rem;
    margin-bottom: 2rem;
  }

  .input-row {
    display: flex;
    gap: 0.75rem;
  }

  .input-row input[type="text"] {
    flex: 1;
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 0.75rem 1rem;
    font-size: 1rem;
    color: var(--text);
    outline: none;
    transition: border-color 0.2s;
  }

  .input-row input:focus {
    border-color: var(--accent);
  }

  .input-row input::placeholder {
    color: var(--text-dim);
  }

  .bg-select {
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 0.75rem 0.75rem;
    font-size: 0.9rem;
    color: var(--text);
    outline: none;
    cursor: pointer;
    min-width: 110px;
  }

  .btn-extract {
    background: var(--accent);
    color: #fff;
    border: none;
    border-radius: 10px;
    padding: 0.75rem 1.5rem;
    font-size: 1rem;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.2s;
    white-space: nowrap;
  }

  .btn-extract:hover { background: var(--accent-hover); }
  .btn-extract:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }

  /* ── Status / progress ─────────────────────────── */
  .status-area {
    margin-top: 1rem;
    display: none;
  }

  .status-area.active { display: block; }

  .progress-bar {
    height: 4px;
    background: var(--surface2);
    border-radius: 2px;
    overflow: hidden;
    margin-bottom: 1rem;
  }

  .progress-bar .fill {
    height: 100%;
    background: var(--accent);
    width: 0%;
    transition: width 0.4s ease;
    border-radius: 2px;
  }

  .progress-bar.indeterminate .fill {
    width: 30%;
    animation: slide 1.5s ease-in-out infinite;
  }

  @keyframes slide {
    0% { transform: translateX(-100%); }
    100% { transform: translateX(400%); }
  }

  .log-entries {
    font-size: 0.85rem;
    color: var(--text-dim);
    line-height: 1.7;
  }

  .log-entry { display: flex; align-items: center; gap: 0.5rem; }
  .log-dot {
    width: 8px; height: 8px; border-radius: 50%;
    flex-shrink: 0;
  }
  .log-dot.trying { background: var(--warn); }
  .log-dot.success { background: var(--success); }
  .log-dot.failed { background: var(--error); }
  .log-dot.searching { background: var(--accent); }

  /* ── Result card ───────────────────────────────── */
  .result-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 1.5rem;
    margin-bottom: 2rem;
    display: none;
    animation: fadeIn 0.3s ease;
  }

  .result-card.active { display: block; }

  @keyframes fadeIn {
    from { opacity: 0; transform: translateY(8px); }
    to { opacity: 1; transform: translateY(0); }
  }

  .result-card .preview {
    display: flex;
    align-items: center;
    gap: 1.5rem;
    flex-wrap: wrap;
  }

  .result-card .preview img {
    width: 120px;
    height: 120px;
    border-radius: 12px;
    border: 1px solid var(--border);
    object-fit: contain;
    background: #111;
  }

  .result-info h3 {
    font-size: 1.1rem;
    margin-bottom: 0.4rem;
  }

  .result-info p {
    color: var(--text-dim);
    font-size: 0.9rem;
    margin-bottom: 0.25rem;
  }

  .btn-download {
    display: inline-block;
    margin-top: 0.75rem;
    background: var(--success);
    color: #000;
    text-decoration: none;
    padding: 0.5rem 1.25rem;
    border-radius: 8px;
    font-weight: 600;
    font-size: 0.9rem;
    transition: opacity 0.2s;
  }

  .btn-download:hover { opacity: 0.85; }

  .error-msg {
    color: var(--error);
    font-size: 0.95rem;
    margin-top: 0.75rem;
  }

  /* ── Logo library ──────────────────────────────── */
  .library {
    margin-top: 1rem;
  }

  .library h2 {
    font-size: 1.2rem;
    font-weight: 600;
    margin-bottom: 1rem;
    color: var(--text-dim);
  }

  .library-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
    gap: 1rem;
  }

  .logo-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 0.75rem;
    text-align: center;
    transition: border-color 0.2s;
    position: relative;
  }

  .logo-card:hover { border-color: var(--accent); }

  .logo-card img {
    width: 100%;
    aspect-ratio: 1;
    object-fit: contain;
    border-radius: 8px;
    background: #111;
    margin-bottom: 0.5rem;
  }

  .logo-card .name {
    font-size: 0.8rem;
    color: var(--text-dim);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .logo-card .size {
    font-size: 0.7rem;
    color: var(--text-dim);
    opacity: 0.6;
  }

  .logo-card .actions {
    position: absolute;
    top: 6px;
    right: 6px;
    display: none;
  }

  .logo-card:hover .actions { display: flex; gap: 4px; }

  .btn-icon {
    width: 28px;
    height: 28px;
    border-radius: 6px;
    border: none;
    background: var(--surface2);
    color: var(--text-dim);
    cursor: pointer;
    font-size: 0.8rem;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: background 0.2s;
  }

  .btn-icon:hover { background: var(--border); color: var(--text); }
  .btn-icon.danger:hover { background: var(--error); color: #fff; }

  .empty-state {
    text-align: center;
    color: var(--text-dim);
    padding: 3rem 1rem;
    font-size: 0.95rem;
  }

  @media (max-width: 600px) {
    .input-row { flex-direction: column; }
    .bg-select { width: 100%; }
  }
</style>
</head>
<body>
<div class="container">
  <header>
    <div class="icon">&#9733;</div>
    <div>
      <h1>Logo Extractor</h1>
      <p>Paste a casino URL to extract a 250&times;250 optimised PNG logo</p>
    </div>
  </header>

  <!-- Extract form -->
  <div class="extract-form">
    <div class="input-row">
      <input type="text" id="urlInput" placeholder="https://www.casino-name.com" autofocus>
      <select class="bg-select" id="bgSelect">
        <option value="auto">Auto BG</option>
        <option value="dark">Dark</option>
        <option value="white">White</option>
        <option value="0,0,0">Black</option>
      </select>
      <button class="btn-extract" id="extractBtn" onclick="doExtract()">Extract Logo</button>
    </div>

    <div class="status-area" id="statusArea">
      <div class="progress-bar indeterminate" id="progressBar"><div class="fill"></div></div>
      <div class="log-entries" id="logEntries"></div>
    </div>
  </div>

  <!-- Result -->
  <div class="result-card" id="resultCard">
    <div class="preview">
      <img id="resultImg" src="" alt="Extracted logo">
      <div class="result-info">
        <h3 id="resultName"></h3>
        <p id="resultSize"></p>
        <p id="resultMethod"></p>
        <a class="btn-download" id="resultDownload" href="#" download>Download PNG</a>
      </div>
    </div>
    <div class="error-msg" id="errorMsg"></div>
  </div>

  <!-- Library -->
  <div class="library">
    <h2>Logo Library</h2>
    <div id="libraryGrid" class="library-grid"></div>
    <div class="empty-state" id="emptyState" style="display:none;">No logos yet. Extract your first one above.</div>
  </div>
</div>

<script>
const API = '';  // Same origin

async function doExtract() {
  const url = document.getElementById('urlInput').value.trim();
  if (!url) return;

  const bg = document.getElementById('bgSelect').value;
  const btn = document.getElementById('extractBtn');
  const statusArea = document.getElementById('statusArea');
  const logEntries = document.getElementById('logEntries');
  const resultCard = document.getElementById('resultCard');
  const errorMsg = document.getElementById('errorMsg');

  // Reset UI
  btn.disabled = true;
  btn.textContent = 'Extracting...';
  statusArea.classList.add('active');
  logEntries.innerHTML = '<div class="log-entry"><span class="log-dot trying"></span>Starting extraction...</div>';
  resultCard.classList.remove('active');
  errorMsg.textContent = '';

  try {
    const resp = await fetch(API + '/api/extract', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({url, bg}),
    });
    const data = await resp.json();

    // Show log
    logEntries.innerHTML = '';
    (data.log || []).forEach(entry => {
      const dot = document.createElement('span');
      dot.className = 'log-dot ' + entry.status;
      const text = document.createElement('span');
      text.textContent = `[${entry.step}] ${entry.detail}`;
      const row = document.createElement('div');
      row.className = 'log-entry';
      row.appendChild(dot);
      row.appendChild(text);
      logEntries.appendChild(row);
    });

    // Stop progress
    document.getElementById('progressBar').classList.remove('indeterminate');

    if (data.success) {
      document.getElementById('progressBar').querySelector('.fill').style.width = '100%';
      resultCard.classList.add('active');
      document.getElementById('resultImg').src = API + '/api/logos/' + data.filename + '?t=' + Date.now();
      document.getElementById('resultName').textContent = data.filename;
      document.getElementById('resultSize').textContent = data.file_size_kb + ' KB';
      const method = data.log.find(e => e.status === 'success');
      document.getElementById('resultMethod').textContent = method ? method.detail : '';
      document.getElementById('resultDownload').href = API + '/api/logos/' + data.filename;
      document.getElementById('resultDownload').download = data.filename;
      loadLibrary();
    } else {
      resultCard.classList.add('active');
      document.getElementById('resultImg').style.display = 'none';
      errorMsg.textContent = data.error || 'Extraction failed';
    }
  } catch (err) {
    resultCard.classList.add('active');
    errorMsg.textContent = 'Network error: ' + err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = 'Extract Logo';
  }
}

async function loadLibrary() {
  const grid = document.getElementById('libraryGrid');
  const empty = document.getElementById('emptyState');
  try {
    const resp = await fetch(API + '/api/logos');
    const logos = await resp.json();
    if (!logos.length) {
      grid.innerHTML = '';
      empty.style.display = 'block';
      return;
    }
    empty.style.display = 'none';
    grid.innerHTML = logos.map(l => `
      <div class="logo-card">
        <div class="actions">
          <a class="btn-icon" href="${API}/api/logos/${l.filename}" download="${l.filename}" title="Download">&#8595;</a>
          <button class="btn-icon danger" onclick="deleteLogo('${l.filename}')" title="Delete">&times;</button>
        </div>
        <img src="${API}/api/logos/${l.filename}?t=${Date.now()}" alt="${l.filename}" loading="lazy">
        <div class="name">${l.filename.replace('.png','')}</div>
        <div class="size">${l.size_kb} KB</div>
      </div>
    `).join('');
  } catch (err) {
    console.error('Failed to load library:', err);
  }
}

async function deleteLogo(filename) {
  if (!confirm('Delete ' + filename + '?')) return;
  await fetch(API + '/api/logos/' + filename, {method: 'DELETE'});
  loadLibrary();
}

// Enter key to submit
document.getElementById('urlInput').addEventListener('keydown', e => {
  if (e.key === 'Enter') doExtract();
});

// Load library on page load
loadLibrary();
</script>
</body>
</html>
"""


# ═══════════════════════════════════════════════════════════════════════════
# RUN
# ═══════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n  Logo Extractor running at http://localhost:{port}\n")
    print(f"  Logos saved to: {OUTPUT_DIR}\n")
    app.run(host="0.0.0.0", port=port, debug=False)
