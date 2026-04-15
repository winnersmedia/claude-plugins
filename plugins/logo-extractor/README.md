# Logo Extractor Plugin

A Claude Code / Cowork plugin for extracting website logos and producing web-optimised 250×250 PNGs. Built for casino/gambling sites but works on any website.

## What's inside

This plugin bundles two skills and one slash command:

| Component | Type | Purpose |
| --- | --- | --- |
| `logo-extractor` | Skill | Autonomous logo extraction agent. Triggers on URLs and "extract logo" type requests. Handles geo-blocks, SPAs, inline SVGs, CDN assets via WebFetch + browser fallback. |
| `logo-web-app` | Skill | Bundles a self-hosted Flask web app for non-technical users (admin staff). Same processing pipeline, browser UI. |
| `/logo-extractor:extract` | Command | Quick way to extract a logo from a URL: `/logo-extractor:extract https://casino.com` |

## Installation

### Option A — install from a marketplace (recommended)

If you've added this plugin to a marketplace:

```
/plugin install logo-extractor
```

### Option B — install locally for development

```
claude --plugin-dir /path/to/logo-extractor-plugin
```

Then run `/reload-plugins` to pick up changes.

### Option C — drop into `.claude/plugins/`

Unzip the plugin into `~/.claude/plugins/logo-extractor/` and restart Claude Code.

## How to use

Once installed, simply paste a URL into the chat:

```
https://5bet.com/
```

Claude will trigger the `logo-extractor` skill, extract the logo, and save a 250×250 PNG. The skill cascades through extraction strategies (direct fetch → LCB.org review-site fallback → browser extraction) and processes the source through SVG rasterisation, background detection, auto-crop, and canvas fitting.

To launch the web app for an admin to use:

```
launch the logo extractor web app
```

This brings up a Flask server on `http://localhost:5000` with a clean browser UI.

## Processing details

- **SVG sources** are rasterised at 5000 px before downscaling (prevents blurriness)
- **Background detection** samples corner pixels; transparent logos default to dark navy (most casino logos are designed for dark headers)
- **Auto-crop** to content, then fit to 250×250 with a 15 px margin
- **Always saves full RGB PNG** — no palette quantization (that makes text grainy)

## Filename convention

Output filename is the domain slug only: `5bet.com` → `5bet.png`, `betcrown.co.uk` → `betcrown.png`.

## License

MIT
