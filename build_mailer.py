"""Build the WowiZ Daily mailer for one date.

Reads   jobs/<date>/mailer.json and jobs/<date>/slide_NN.jpg (the source photos)
Writes  docs/<date>/mail/slide_NN.jpg (compressed photos for email)
        docs/<date>/mailer.html       (the HTML that Zoho Campaigns imports)

Usage: python build_mailer.py 2026-12-18
"""
import html
import json
import os
import re
import sys
from datetime import date as _date

from PIL import Image, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
BASE_URL = os.environ.get("PAGES_BASE", "https://tuskmelon2023-pixel.github.io/wwl-daily-mailer")
DEFAULT_PRIVACY = "https://www.go2wwl.in/privacy-policy/"
MAIL_W, MAIL_H = 616, 520          # photo size in the email (shown at 308px wide, 2x for sharp screens)


def date_label(d):
    day = d.day
    suffix = "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix} {d.strftime('%B %Y')}"


def esc(text):
    # Headlines arrive with *highlight* markers from the carousel copy; drop them.
    return html.escape(re.sub(r"\*", "", str(text or "")).strip(), quote=True)


def compress_photo(src, dst):
    img = Image.open(src).convert("RGB")
    img = ImageOps.fit(img, (MAIL_W, MAIL_H), Image.LANCZOS, centering=(0.5, 0.45))
    img.save(dst, "JPEG", quality=78, optimize=True, progressive=True)


def main():
    day = sys.argv[1]
    job = os.path.join(HERE, "jobs", day)
    out = os.path.join(HERE, "docs", day)
    os.makedirs(os.path.join(out, "mail"), exist_ok=True)

    with open(os.path.join(job, "mailer.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    stories = cfg["stories"]
    if not 3 <= len(stories) <= 6:
        sys.exit(f"Expected 3 to 6 stories, got {len(stories)}")

    tpl = open(os.path.join(HERE, "mailer_template.html"), encoding="utf-8").read()
    blocks = [open(os.path.join(HERE, n), encoding="utf-8").read()
              for n in ("story_copy_left.html", "story_photo_left.html")]

    parts = []
    for i, s in enumerate(stories, start=1):
        src = os.path.join(job, s.get("image", f"slide_{i:02d}.jpg"))
        name = f"slide_{i:02d}.jpg"
        compress_photo(src, os.path.join(out, "mail", name))
        for key in ("headline", "body", "source_name", "source_url"):
            if not s.get(key):
                sys.exit(f"Story {i} is missing {key}")
        if not s["source_url"].startswith("https://"):
            sys.exit(f"Story {i} source is not an https link")
        b = blocks[(i - 1) % 2]
        b = (b.replace("{{NUM}}", f"{i:02d}")
              .replace("{{CHIP}}", esc(s.get("chip", "")).upper())
              .replace("{{HEADLINE}}", esc(s["headline"]))
              .replace("{{BODY}}", esc(s["body"]))
              .replace("{{SOURCE_NAME}}", esc(s["source_name"]))
              .replace("{{SOURCE_URL}}", html.escape(s["source_url"], quote=True))
              .replace("{{IMAGE}}", f"{BASE_URL}/{day}/mail/{name}")
              .replace("{{ALT}}", esc(f"Illustrative {s.get('chip', 'logistics')} scene").lower().capitalize()))
        parts.append(b)

    d = _date.fromisoformat(day)
    page = (tpl.replace("{{STORIES}}", "".join(parts))
               .replace("{{DATE_LABEL}}", date_label(d))
               .replace("{{PREHEADER}}", esc(cfg.get("preheader", "Today's logistics developments to check before your next shipment.")))
               .replace("{{UTM_CAMPAIGN}}", "wwl_news_" + day.replace("-", ""))
               .replace("{{PRIVACY_URL}}", cfg.get("privacy_url", DEFAULT_PRIVACY))
               .replace("{{YEAR}}", str(d.year))
               .replace("{{BASE}}", BASE_URL))
    left = re.findall(r"\{\{[A-Z_]+\}\}", page)
    if left:
        sys.exit(f"Unfilled placeholders: {sorted(set(left))}")
    if "\u2014" in page:
        sys.exit("Em dash found in mailer copy")
    if len(page) > 290000:
        sys.exit(f"Mailer is {len(page)} characters; Zoho's limit is 300000")
    with open(os.path.join(out, "mailer.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Built {out}/mailer.html ({len(page)} characters, {len(stories)} stories)")


if __name__ == "__main__":
    main()
