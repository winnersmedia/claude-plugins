---
name: logo-extractor
description: |
  **Logo Extractor**: Extracts a website's logo and produces a web-optimised 250×250 PNG.
  - MANDATORY TRIGGERS: extract logo, grab logo, get logo, logo from URL, website logo, site logo, download logo, scrape logo, capture logo, casino logo, need a logo, need logo for, logo for this
  - Use this skill whenever the user provides a URL and wants a logo extracted, even if they just paste a URL with no other instructions. Also trigger when a user says "need a logo" or "need it for this one" followed by a site name or URL. The user is building a collection of casino logos — treat any casino URL as a logo extraction request.
  - Handles geo-restricted sites, inline SVGs, img tags, CDN assets, and review-site fallbacks.
  - Output: single optimised PNG, filename = `casino-name.png` (simple slug, no dimensions).
---

# Logo Extractor

Extract a logo from any website and produce a clean, web-optimised 250×250 PNG.

## How this skill works

There's a reusable processing script at `scripts/process_logo.py` that handles all the image processing (SVG rendering, cropping, canvas fitting, smart optimisation). Your job is to **find and download the logo source file**, then hand it to the script. The script does the rest.

## Step-by-step procedure

Follow these steps in order. The goal is to get a logo source file onto the local filesystem as fast as possible, then run the processing script.

### Step 1: Try direct access first (fastest)

Use `WebFetch` on the target URL to look for logo image URLs in the page HTML:
- Look for `<img>` tags with "logo" in the `src`, `class`, or `alt`
- Look for inline SVGs near the header
- Look for CSS background images with "logo" in the URL

If `WebFetch` returns a logo URL, download it with Python `requests`:

```python
import requests
headers = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'}
r = requests.get(LOGO_URL, headers=headers, timeout=15)
if r.status_code == 200:
    with open('/tmp/logo-source.EXT', 'wb') as f:
        f.write(r.content)
```

If the URL is an SVG, save as `.svg`. Otherwise save with the appropriate extension.

**If WebFetch fails (403, timeout, empty)** → the site is likely geo-blocked. Go to Step 2.

### Step 2: Search review sites (best fallback for geo-blocked sites)

Most casino logos are indexed on review sites. Search in this order:

**a) LCB.org** — best source, has original-resolution logos:
```
WebSearch: "CASINO_NAME site:lcb.org"
WebFetch the LCB casino page
```
Look for these URL patterns (replace the attachment ID numbers):
- `https://a1.lcb.org/system/modules/casino/colored_logos/attachments/.../original/NAME_colored.jpg` (350×350, best)
- `https://a1.lcb.org/system/modules/casino/logos/attachments/.../original/NAME_logo.png` (115×115, smaller)

Always grab the `original` size, not `thumb` or `middle`.

**b) Casino.guru, AskGamblers** — if LCB doesn't have it:
```
WebSearch: "CASINO_NAME logo site:casino.guru OR site:askgamblers.com"
```

**c) Google Images** — last resort for finding source:
```
WebSearch: "CASINO_NAME casino logo"
```

Download the best source you find to `/tmp/logo-source.EXT`.

**Important**: LCB serves JPGs which have compression artifacts. The processing script handles this automatically (it quantizes JPG sources to clean up noise). But if you can find a PNG or SVG source, prefer that — it'll produce a crisper result.

### Step 3: Browser extraction (if no other method works)

Only needed when the site is accessible in the browser but not via direct download. This requires the Chrome browser tools.

**For sites with visible logos on block pages or accessible pages:**

1. Navigate to the URL in a browser tab
2. Look for the logo as an inline SVG or `<img>` tag
3. If it's an SVG, serialize it to console in chunks:
   ```javascript
   const svg = document.querySelector('svg'); // find the right one
   const str = new XMLSerializer().serializeToString(svg);
   const chunkSize = 4000;
   const total = Math.ceil(str.length / chunkSize);
   console.log('SVG_START:' + total + ':' + str.length);
   for (let i = 0; i < total; i++)
     console.log('SVG_CHUNK_' + i + ':' + str.substring(i * chunkSize, (i + 1) * chunkSize));
   console.log('SVG_END');
   ```
4. Read chunks with `read_console_messages(pattern: "SVG_")`, reconstruct, save to `/tmp/logo-source.svg`

**For raster images (PNG/JPG) behind hotlink protection:**
   ```javascript
   fetch(window.location.href)
     .then(r => r.arrayBuffer())
     .then(buf => {
       const bytes = new Uint8Array(buf);
       let binary = '';
       for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
       const b64 = btoa(binary);
       const chunkSize = 4000;
       const total = Math.ceil(b64.length / chunkSize);
       console.log('LOGO_START:' + total + ':' + b64.length);
       for (let i = 0; i < total; i++)
         console.log('LOGO_CHUNK_' + i + ':' + b64.substring(i * chunkSize, (i + 1) * chunkSize));
       console.log('LOGO_END');
     });
   ```

### Step 4: Process the logo

Once you have a source file at `/tmp/logo-source.EXT`, run the processing script:

```bash
pip install Pillow cairosvg requests --break-system-packages -q
python /path/to/logo-extractor/scripts/process_logo.py \
  /tmp/logo-source.EXT \
  "https://www.SITE_URL.com" \
  --output-dir /path/to/outputs/ \
  --size 250x250
```

The script automatically:
- Renders SVGs at 5000+ px resolution before downscaling (prevents blurriness)
- Detects background colour from image corners
- Uses dark background for transparent logos (most casino logos are designed for dark backgrounds)
- Auto-crops whitespace
- Centers on a 250×250 canvas with margin
- Always saves as full RGB PNG (no quantization — it makes text grainy)

**Override background** if the auto-detection gets it wrong:
- `--bg dark` → dark navy (20, 20, 35)
- `--bg white` → white (255, 255, 255)
- `--bg 30,30,50` → custom RGB

**Override source format** if the extension doesn't match (e.g., a JPG saved as .png):
- `--source-format jpg` → triggers noise cleanup quantization

### Step 5: Deliver

Link the output file for the user. The script prints the output path and file size. Keep it brief:

```
Done — [casino name] logo, X KB.
[View your logo](computer:///path/to/outputs/casino-name.png)
```

---

## Filename convention

Simple slug derived from domain, no dimensions: `casino-name.png`

Examples:
- `https://www.betandplay.com/…` → `betandplay.png`
- `https://www.rocketspin.com/…` → `rocketspin.png`
- `https://betcrown.co.uk/…` → `betcrown.png`
- `https://www.voxcasino.com/…` → `voxcasino.png`
- `https://merlincasino.co.uk/…` → `merlincasino.png`

The processing script generates filenames automatically from the site URL.

---

## Troubleshooting

**Logo looks blurry**: The source was probably too low-resolution, or an SVG was rendered at low res. For SVGs, the script renders at 5000+ px — if it still looks blurry, check the SVG data is complete. For raster sources, find a higher-resolution version.

**File size seems large for a simple logo**: If >15 KB for a simple 2-3 colour logo, the source was probably a JPG with compression artifacts. Finding a PNG or SVG source will give a smaller, crisper result.

**Wrong background colour**: Use `--bg dark` or `--bg white` to override. The auto-detection samples corners, which can be wrong if the source image has irregular edges.

**Transparent logo on wrong background**: Most casino logos are designed for dark backgrounds. The script defaults to dark navy for transparent logos. Override with `--bg white` if needed.

---

## Knowledge base

Patterns discovered across real extractions — consult when a strategy isn't working.

### Source priority
1. **SVG from the site itself** (crispest possible result)
2. **High-res PNG from the site** (direct download or WebFetch)
3. **LCB.org colored_logos/original** (350×350 JPG — good fallback, has artifacts)
4. **Google Images** (variable quality)
5. **Google favicon API** (`https://www.google.com/s2/favicons?domain=DOMAIN&sz=256`) — icon only, not full logo, max ~180px. Last resort.

### Site patterns
- **Geo-restricted casino sites**: Most block from UK/EU IPs. WebFetch usually returns 403. Some show logos on their block page, others don't. Go to Step 2 early — don't waste time trying multiple direct access methods.
- **WordPress sites**: Logos often at `/wp-content/uploads/YYYY/MM/Logo.png`. WebFetch can find these.
- **SPAs (React/Vue)**: Logos lazy-load. If using browser, wait 4+ seconds.
- **Hotlink-protected sites** (AskGamblers, etc.): Block Python `requests` regardless of headers. Browser can load them — use console chunking (Step 3).

### Processing gotchas
- **Wide logos** (e.g., "ROCKETSPIN" at 112×26): Will look small in 250×250 square. That's expected — the script maximises within the canvas with margin.
- **JPEG artifacts**: Create thousands of fake colours in simple logos, inflating PNG file size. Best fix is to find a PNG/SVG source instead. Don't quantize — it makes text grainy.
- **SVG rendering**: Must render at very high resolution (5000+ px) then downscale. Low-res SVG rendering produces blurry anti-aliasing that can't be fixed later.
- **Never quantize**: Palette quantization (`canvas.quantize()`) saves a few KB but makes text and edges look grainy. Always save full RGB PNG. The 5-15 KB file sizes are fine for web use.
