#!/usr/bin/env python3
"""
build_carousel.py — Render a WWL daily logistics news carousel.

Reads a carousel.json describing up to 5 slides (chip, headline, body, image)
and composites each into a 1080x1350 editorial slide following the WWL overlay,
logo, chip and typography spec. Exports Slide_01.jpg ... Slide_0N.jpg plus a
combined PDF.

Background priority per slide:
  1. A real photo path (the AI-generated editorial image you supply)
  2. A cinematic gradient fallback so you always get a complete deliverable
     even before the real images exist (clearly a stand-in, not final art).

Usage:
  python build_carousel.py carousel.json \
      --images-dir ./images \
      --logo ./assets/logo/wwl_white.png \
      --out ./output

JSON schema (see references/design-spec.md for the full knob list):
{
  "date": "2026-05-31",
  "brand": { "chip_bg": "#C8102E", "chip_text": "#FFFFFF", "accent": "#C8102E" },
  "slides": [
    { "chip": "Red Sea",
      "headline": "Carrier diversions extend Asia-Europe transit times",
      "body": ["What happened, in one line.",
               "Why it matters, in one line.",
               "Business impact, in one line."],
      "image": "slide_01.jpg" }
  ]
}
"""

import argparse
import glob
import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# --------------------------------------------------------------------------
# Canvas + layout defaults (the "follow the reference" values live here)
# --------------------------------------------------------------------------
W, H = 1080, 1350
SAFE = 50                      # hard safe margin from any edge
TEXT_MARGIN = 84               # left/right margin for the text column
LOGO_W = 140                   # 120-150 per spec
LOGO_MARGIN = 50               # >= 50px from edges

DEFAULTS = {
    "primary_overlay": 0.55,   # black overlay, spec 0.45-0.65
    "bottom_gradient": 0.34,   # bottom-up black gradient, spec 0.20-0.40
    "logo_backing": 0.42,      # feathered dark area behind logo, spec 0.35-0.50
    "logo_width": 140,         # rendered logo width in px (120-150 for a simple mark; larger for a full lockup)
    "chip_bg": "#2E3191",      # WWL indigo
    "chip_text": "#FFFFFF",
    "accent": "#2E3191",
    "text_color": "#FFFFFF",
    "highlight_color": "#E88024",  # colour for *marked* key words in headline/body
    "show_counter": False,         # slide counter (e.g. "01 / 05") top-left; off by default
}

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(SCRIPT_DIR)
BUNDLED_FONTS = os.path.join(SKILL_DIR, "assets", "fonts")

# Font family resolution order. Each entry is a list of filename fragments to
# match (case-insensitive) across bundled fonts then common system locations.
# SCRIPT_DIR is checked first so fonts dropped alongside the script (e.g. in
# the Codex project flat layout) are always found before system fallbacks.
FONT_DIRS = [
    SCRIPT_DIR,                          # flat layout: fonts next to script
    BUNDLED_FONTS,                       # skill layout: assets/fonts/
    os.path.join(SCRIPT_DIR, "assets", "fonts"),  # codex subfolder variant
    "/usr/share/fonts/truetype/google-fonts",
    "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts",
    "/Library/Fonts",
    os.path.expanduser("~/Library/Fonts"),
    "C:/Windows/Fonts",
]
FONT_PREFS = {
    "bold": ["Poppins-Bold", "Inter-Bold", "Archivo-Bold", "Montserrat-Bold",
             "Arial Bold", "LiberationSans-Bold", "DejaVuSans-Bold"],
    "medium": ["Poppins-Medium", "Inter-Medium", "Archivo-Medium",
               "Montserrat-Medium", "LiberationSans-Regular", "DejaVuSans"],
    "regular": ["Poppins-Regular", "Inter-Regular", "Archivo-Regular",
                "Arial", "LiberationSans-Regular", "DejaVuSans"],
}
_FONT_CACHE = {}


def _find_font_file(fragment):
    for d in FONT_DIRS:
        if not os.path.isdir(d):
            continue
        for ext in ("ttf", "otf", "TTF", "OTF"):
            hits = glob.glob(os.path.join(d, f"**/*{fragment}*.{ext}"), recursive=True)
            if hits:
                return hits[0]
    return None


def font(weight, size):
    key = (weight, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    path = None
    for frag in FONT_PREFS.get(weight, []):
        path = _find_font_file(frag)
        if path:
            break
    f = ImageFont.truetype(path, size) if path else ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# --------------------------------------------------------------------------
# Background helpers
# --------------------------------------------------------------------------
def cover_fit(img, w=W, h=H):
    """Scale image to cover w x h, then centre-crop."""
    iw, ih = img.size
    scale = max(w / iw, h / ih)
    nw, nh = int(math.ceil(iw * scale)), int(math.ceil(ih * scale))
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - w) // 2
    top = (nh - h) // 2
    return img.crop((left, top, left + w, top + h))


def cinematic_fallback(seed, accent_rgb):
    """A premium dark gradient stand-in when no real photo is supplied.

    Deliberately understated (deep blue-grey, soft diagonal light, subtle
    grain + vignette) so it reads as 'placeholder, swap me' rather than a
    finished editorial photo.
    """
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    # diagonal light falloff
    diag = (xx / W) * 0.6 + (1 - yy / H) * 0.4
    base_top = np.array([26, 34, 48], np.float32)      # deep slate
    base_bot = np.array([8, 12, 20], np.float32)       # near-black
    grad = base_bot[None, None, :] + (base_top - base_bot)[None, None, :] * diag[..., None]
    # faint accent glow in one corner for life
    glow = np.exp(-(((xx - W * 0.78) ** 2 + (yy - H * 0.22) ** 2) / (2 * (W * 0.45) ** 2)))
    grad += (np.array(accent_rgb, np.float32) * 0.18)[None, None, :] * glow[..., None]
    grad += rng.normal(0, 4.0, grad.shape)             # subtle grain
    arr = np.clip(grad, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def black_layer(alpha_arr):
    """Return an RGBA black layer with the given (H,W) float alpha 0-255."""
    rgba = np.zeros((H, W, 4), np.uint8)
    rgba[..., 3] = np.clip(alpha_arr, 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def vignette_alpha(strength=0.55):
    """Dark corners + darkened top/bottom bands."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W / 2, H / 2
    r = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2)
    corner = np.clip((r - 0.55) / 0.85, 0, 1) ** 1.6
    top_band = np.clip((1 - yy / (H * 0.22)), 0, 1) ** 1.3
    bot_band = np.clip((yy - H * 0.72) / (H * 0.28), 0, 1) ** 1.3
    a = np.maximum.reduce([corner, top_band * 0.7, bot_band * 0.5])
    return a * 255 * strength


def bottom_gradient_alpha(opacity):
    """Linear black gradient rising from the bottom over ~55% of the canvas."""
    yy = np.mgrid[0:H, 0:W][0].astype(np.float32)
    start = H * 0.45
    a = np.clip((yy - start) / (H - start), 0, 1) ** 1.25
    return a * 255 * opacity


def logo_backing_alpha(opacity):
    """Feathered dark blob anchored top-right to lift a white logo."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W - 150, 120
    d = np.exp(-(((xx - cx) ** 2) / (2 * 230 ** 2) + ((yy - cy) ** 2) / (2 * 150 ** 2)))
    return d * 255 * opacity


# --------------------------------------------------------------------------
# Text helpers (token-aware so *marked* words can be coloured)
# --------------------------------------------------------------------------
def tokenize(text):
    """Split text into [[word, highlight_bool], ...].

    Wrap a word or phrase in asterisks to mark it for the highlight colour,
    e.g. "rates climb for a *fourth straight week*"."""
    toks, hi = [], False
    for seg in text.split("*"):
        for w in seg.split(" "):
            if w:
                toks.append([w, hi])
        hi = not hi
    return toks


def wrap_tokens(draw, toks, fnt, max_w):
    """Greedy word-wrap on tokens. Returns list of lines, each a token list."""
    lines, cur = [], []
    for tok in toks:
        trial = cur + [tok]
        text = " ".join(w for w, _ in trial)
        if draw.textlength(text, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = [tok]
    if cur:
        lines.append(cur)
    return lines


def fit_headline(draw, text, max_w, max_lines=2, hi=88, lo=50):
    """Largest bold size where the headline fits in <= max_lines.
    Returns (size, [token-lines])."""
    toks = tokenize(text)
    for size in range(hi, lo - 1, -2):
        lines = wrap_tokens(draw, toks, font("bold", size), max_w)
        if len(lines) <= max_lines:
            return size, lines
    return lo, wrap_tokens(draw, toks, font("bold", lo), max_w)


def fit_body(draw, body, max_w, budget_h, hi=39, lo=27):
    """Largest regular size where the body, as one flowing paragraph, fits
    inside budget_h. Returns (size, [token-lines], line_gap)."""
    if isinstance(body, list):
        text = " ".join(s.strip() for s in body if s)
    else:
        text = (body or "").strip()
    toks = tokenize(text)
    for size in range(hi, lo - 1, -1):
        fnt = font("regular", size)
        asc, desc = fnt.getmetrics()
        line_gap = max(8, size // 5)
        lines = wrap_tokens(draw, toks, fnt, max_w)
        total = (asc + desc + line_gap) * len(lines)
        if total <= budget_h or size == lo:
            return size, lines, line_gap
    return lo, [], 0


def draw_token_lines(draw, lines, fnt, x0, y, line_h, base_rgb, hi_rgb,
                     shadow_alpha=150, shadow_off=2):
    """Draw wrapped token lines word by word, colouring highlighted tokens."""
    space = draw.textlength(" ", font=fnt)
    for line in lines:
        x = x0
        for word, is_hi in line:
            col = hi_rgb if is_hi else base_rgb
            draw.text((x + shadow_off, y + shadow_off), word, font=fnt,
                      fill=(0, 0, 0, shadow_alpha))
            draw.text((x, y), word, font=fnt, fill=col)
            x += draw.textlength(word, font=fnt) + space
        y += line_h
    return y


# --------------------------------------------------------------------------
# Slide compositor
# --------------------------------------------------------------------------
def render_slide(slide, idx, total, brand, images_dir, logo_img):
    accent = hex_rgb(brand["accent"])

    # 1. background
    img_path = slide.get("image")
    bg = None
    if img_path:
        cand = img_path if os.path.isabs(img_path) else os.path.join(images_dir, os.path.basename(img_path))
        if os.path.exists(cand):
            bg = cover_fit(Image.open(cand).convert("RGB"))
    if bg is None:
        bg = cinematic_fallback(seed=idx * 97 + 13, accent_rgb=accent)
    canvas = bg.convert("RGBA")

    # 2. overlay system
    slide_overlay = slide.get("primary_overlay", brand["primary_overlay"])
    canvas.alpha_composite(black_layer(np.full((H, W), slide_overlay * 255)))
    canvas.alpha_composite(black_layer(vignette_alpha()))
    canvas.alpha_composite(black_layer(bottom_gradient_alpha(brand["bottom_gradient"])))
    canvas.alpha_composite(black_layer(logo_backing_alpha(brand["logo_backing"])))

    draw = ImageDraw.Draw(canvas)
    text_rgb = hex_rgb(brand["text_color"])

    # 3. logo (white) top-right, or a clean wordmark fallback
    if logo_img is not None:
        lw = int(brand.get("logo_width", LOGO_W))
        lh = int(logo_img.height * (lw / logo_img.width))
        lg = logo_img.resize((lw, lh), Image.LANCZOS)
        canvas.alpha_composite(lg, (W - LOGO_MARGIN - lw, LOGO_MARGIN))
    else:
        wm = font("bold", 40)
        wtext = "WWL"
        tw = draw.textlength(wtext, font=wm)
        draw.text((W - LOGO_MARGIN - tw, LOGO_MARGIN), wtext, font=wm, fill=text_rgb)

    # 4. optional slide counter, top-left, understated
    if brand["show_counter"]:
        cfont = font("medium", 30)
        ctext = f"{idx:02d} / {total:02d}"
        draw.text((TEXT_MARGIN, LOGO_MARGIN + 4), ctext, font=cfont, fill=(255, 255, 255, 210))

    # --- bottom strip: "Follow us for daily logistics intelligence | DATE" ---
    STRIP_H = 64
    strip_y = H - STRIP_H
    strip = Image.new("RGBA", (W, STRIP_H), (0, 0, 0, 0))
    strip_draw = ImageDraw.Draw(strip)
    strip_draw.rectangle([0, 0, W, STRIP_H], fill=(20, 20, 30, 210))
    strip_draw.rectangle([0, 0, 5, STRIP_H], fill=hex_rgb(brand["accent"]) + (255,))
    canvas.alpha_composite(strip, (0, strip_y))
    # Keep the fixed footer line within the safe horizontal area on every
    # slide, while retaining the bounds-based vertical centring below.
    from datetime import datetime as _dt
    # Use the carousel's own date (carousel.json "date") so re-runs keep the
    # story date; fall back to today only if the date is missing or invalid.
    try:
        footer_date = _dt.strptime(str(brand.get("_carousel_date", "")), "%Y-%m-%d")
    except ValueError:
        footer_date = _dt.now()
    day = footer_date.day
    suffix = "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    date_label = f"{day}{suffix} {footer_date.strftime('%B %Y')}"
    right_text = "Follow us for the latest logistics, freight, and supply chain updates."
    full_text = date_label + "  |  " + right_text
    footer_max_w = W - 2 * (TEXT_MARGIN + 14)
    for strip_font_size in range(20, 11, -1):
        strip_font = font("medium", strip_font_size)
        if draw.textbbox((0, 0), full_text, font=strip_font)[2] <= footer_max_w:
            break
    text_bbox = draw.textbbox((0, 0), full_text, font=strip_font)
    text_h = text_bbox[3] - text_bbox[1]
    text_y = strip_y + (STRIP_H - text_h) // 2 - text_bbox[1]
    draw.text((TEXT_MARGIN + 14, text_y),
              full_text, font=strip_font, fill=(220, 225, 235, 255))

    # --- text column, anchored to lower third ---
    col_w = W - 2 * TEXT_MARGIN
    bottom_anchor = H - STRIP_H - 28    # shifted up to clear the strip
    top_limit = int(H * 0.44)          # text block stays in the lower portion

    # 5. headline sizing (max 2 lines)
    h_size, h_lines = fit_headline(draw, slide.get("headline", ""), col_w, max_lines=2)
    head_font = font("bold", h_size)
    h_asc, h_desc = head_font.getmetrics()
    head_lh = h_asc + h_desc + 8
    head_h = head_lh * len(h_lines)

    # 6. chip metrics
    chip_text = slide.get("chip", "").strip()
    chip_font = font("bold", 30)
    chip_pad_x, chip_pad_y = 26, 13
    c_asc, c_desc = chip_font.getmetrics()
    chip_h = c_asc + c_desc + 2 * chip_pad_y
    pill_w = draw.textlength(chip_text, font=chip_font) + 2 * chip_pad_x if chip_text else 0

    gap_rule, gap_chip_head, gap_head_body = 22, 26, 28

    # 7. body auto-fit into whatever vertical space remains (flowing paragraph)
    body = slide.get("body", [])
    fixed_h = 4 + gap_rule + chip_h + gap_chip_head + head_h + gap_head_body
    budget_h = max(120, bottom_anchor - top_limit - fixed_h)
    b_size, b_lines, b_line_gap = fit_body(draw, body, col_w, budget_h)
    body_font = font("regular", b_size)
    b_asc, b_desc = body_font.getmetrics()
    body_lh = b_asc + b_desc + b_line_gap
    body_h = body_lh * len(b_lines)

    block_h = gap_rule + chip_h + gap_chip_head + head_h + gap_head_body + body_h
    y = bottom_anchor - body_h - gap_head_body - head_h - gap_chip_head - chip_h

    # 8. thin accent rule centred above the chip
    rule_x = TEXT_MARGIN + (pill_w - 64) / 2 if chip_text else TEXT_MARGIN
    draw.rectangle([rule_x, y - gap_rule, rule_x + 64, y - gap_rule + 4],
                   fill=accent)

    # 9. chip pill
    if chip_text:
        draw.rounded_rectangle([TEXT_MARGIN, y, TEXT_MARGIN + pill_w, y + chip_h],
                               radius=chip_h // 2, fill=hex_rgb(brand["chip_bg"]))
        draw.text((TEXT_MARGIN + chip_pad_x, y + chip_pad_y), chip_text,
                  font=chip_font, fill=hex_rgb(brand["chip_text"]))
    y += chip_h + gap_chip_head

    # 10. headline (token-aware, highlighted words in accent colour)
    hi_rgb = hex_rgb(brand["highlight_color"])
    y = draw_token_lines(draw, h_lines, head_font, TEXT_MARGIN, y, head_lh,
                         base_rgb=text_rgb, hi_rgb=hi_rgb,
                         shadow_alpha=170, shadow_off=2)
    y += gap_head_body

    # 11. body paragraph (uniform leading, no inter-sentence gaps)
    draw_token_lines(draw, b_lines, body_font, TEXT_MARGIN, y, body_lh,
                     base_rgb=(234, 238, 243), hi_rgb=hi_rgb,
                     shadow_alpha=130, shadow_off=1)

    return canvas.convert("RGB")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="path to carousel.json")
    ap.add_argument("--images-dir", default=".")
    ap.add_argument("--logo", default=None)
    ap.add_argument("--out", default="./output")
    args = ap.parse_args()

    with open(args.config) as f:
        cfg = json.load(f)

    brand = dict(DEFAULTS)
    brand.update(cfg.get("brand", {}))
    brand["_carousel_date"] = cfg.get("date", "")

    slides = cfg.get("slides", [])
    if not slides:
        sys.exit("No slides found in config.")
    total = len(slides)

    logo_img = None
    logo_path = args.logo or cfg.get("logo")
    # If the specified path doesn't exist, try finding wwl_white.png next to
    # the script itself (covers the Codex flat-folder project layout).
    if logo_path and not os.path.exists(logo_path):
        candidate = os.path.join(SCRIPT_DIR, os.path.basename(logo_path))
        if os.path.exists(candidate):
            logo_path = candidate
    if not logo_path or not os.path.exists(logo_path):
        # last-ditch: look for any wwl_white.png in the script dir
        candidate = os.path.join(SCRIPT_DIR, "wwl_white.png")
        if os.path.exists(candidate):
            logo_path = candidate
    if logo_path and os.path.exists(logo_path):
        logo_img = Image.open(logo_path).convert("RGBA")

    os.makedirs(args.out, exist_ok=True)
    pages, paths = [], []
    for i, slide in enumerate(slides, start=1):
        img = render_slide(slide, i, total, brand, args.images_dir, logo_img)
        out_path = os.path.join(args.out, f"Slide_{i:02d}.jpg")
        img.save(out_path, "JPEG", quality=94, subsampling=0)
        paths.append(out_path)
        pages.append(img.convert("RGB"))
        print(f"  rendered {out_path}")

    pdf_path = os.path.join(args.out, "WWL_Daily_Logistics_News_Carousel.pdf")
    pages[0].save(pdf_path, "PDF", save_all=True, append_images=pages[1:], resolution=150.0)
    print(f"  assembled {pdf_path}")
    print(f"Done. {total} slides + PDF in {args.out}")


if __name__ == "__main__":
    main()
