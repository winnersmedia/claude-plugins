---
name: logo-web-app
description: |
  **Logo Extractor Web App**: Launches a self-hosted Flask web app that lets non-technical users (e.g. admin staff) extract website logos through a browser UI without needing Claude.
  - MANDATORY TRIGGERS: launch logo app, start logo extractor, run logo web app, logo UI, logo tool for my admin, web interface for logos, host the logo extractor
  - Use this skill when the user wants to set up or run the standalone logo extraction web app, share it with a colleague, or deploy it on a server.
  - Bundles a complete Flask app (`app/app.py`) with embedded UI, automated extraction strategies (direct fetch, LCB.org fallback, Google Images, favicon API), and the same processing pipeline as the autonomous skill.
---

# Logo Extractor Web App

A standalone Flask web app for extracting logos through a browser. Useful when a non-Claude user (admin staff, colleagues) needs to extract logos themselves.

## What's bundled

The `app/` folder contains:
- `app.py` — single-file Flask app with embedded HTML UI, three extraction strategies, and the full processing pipeline (~700 lines, no external HTML/CSS/JS files)
- `requirements.txt` — Flask, Pillow, cairosvg, requests, beautifulsoup4
- `start.sh` — convenience launcher (`pip install` + `python app.py`)

## How to start it

Tell the user to run:

```bash
cd app
pip install -r requirements.txt
python app.py
```

Or `./start.sh` which does both. Defaults: port 5000, logos saved to `./logos`.

Environment variables:
- `PORT` — change the port (default 5000)
- `LOGO_OUTPUT_DIR` — change where extracted logos are saved (default `./logos` next to app.py). Point this at a Google Drive / Dropbox sync folder to auto-share results.

## How the app works

The user pastes a URL into the form, picks a background option (auto/dark/white), and clicks "Extract Logo". The backend tries strategies in order until one succeeds:

1. **Direct fetch** — downloads the page HTML and ranks logo candidates by class/alt/parent context. Handles `<img>`, CSS background images, inline SVGs, and `<link rel="apple-touch-icon">`.
2. **LCB.org fallback** — searches LCB.org (a casino review site that hosts logos for most online casinos in 350x350 JPG form, immune to geo-blocks).
3. **Google Images** — last-resort search for `<casino-name> casino logo`.
4. **Favicon API** — returns whatever favicon Google has cached for the domain. Tiny, used only as a fallback.

The processing pipeline (same as the autonomous `logo-extractor` skill):
- SVG sources are rasterised at 5000 px via cairosvg before downscaling (avoids blurriness)
- Auto-detects background colour from corner pixels; transparent logos default to dark navy `(20, 20, 35)` because most casino logos are designed for dark headers
- Auto-crops to content, fits to 250x250 with 15px margin
- Always saves full RGB PNG (no palette quantization — that makes text grainy)

## Limitations (mention to the user)

- **Geo-blocked sites that the autonomous skill could browse via Chrome won't work here** — there's no real browser. The direct-fetch strategy will fail and fall back to LCB. For the trickiest sites (heavy SPAs that gate on JavaScript or Cloudflare challenges), the user may still need the Claude-assisted skill.
- **For remote/team access**, put it behind nginx + Let's Encrypt, or deploy on a VPS. The Flask dev server is fine for one user on a LAN.

## Quick verification

After launching, hit `http://localhost:5000/api/logos` — should return `[]` on first run.
