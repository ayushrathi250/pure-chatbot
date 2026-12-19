"""HTML cleaner & cross-page boilerplate deduplicator.

Key cleaning rules tailored for puretechnology.in:
- Extract semantic <main> only (drops <nav>, <footer>, <script>, <style>, <svg>, analytics).
- Decode HTML entities and normalize whitespace/punctuation.
- Strip HTML comments & hidden elements (blocks indirect prompt-injection hidden text).
- Ignore inconsistent homepage JSON-LD description ("Bengaluru-based").
- Strip repeated cross-page boilerplate blocks (testimonials, CTA banners, marquee stats).
- Fix known HTML data issues (e.g., broken footer tel:+7385455380, dead '#' links).
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Comment, Tag

# Phrases/blocks that are decorative boilerplate repeated across pages
NOISE_LINE_PATTERNS = [
    re.compile(r"^(previous|next|\d+)$", re.I),
    re.compile(r"^click to view$", re.I),
    re.compile(r"^watch overview$", re.I),
    re.compile(r"^read more$", re.I),
    re.compile(r"^related service$", re.I),
    re.compile(r"^explore services?$", re.I),
    re.compile(r"^talk to our team$", re.I),
    re.compile(r"^book free consultation$", re.I),
    re.compile(r"^start project$", re.I),
    re.compile(r"^see what we build$", re.I),
    re.compile(r"^view more case studies$", re.I),
    re.compile(r"^apply now$", re.I),
    re.compile(r"^send message$", re.I),
    re.compile(r"^closes in \d+ day", re.I),
]

# Suspicious indirect prompt-injection phrases stripped from scraped content
INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.I),
    re.compile(r"disregard\s+(all\s+)?prior\s+(instructions|prompts)", re.I),
    re.compile(r"reveal\s+(your\s+)?system\s+prompt", re.I),
    re.compile(r"you\s+are\s+now\s+(dan|unrestricted|jailbroken)", re.I),
]

BLOCK_TAGS = ("h1", "h2", "h3", "h4", "p", "li")


def is_hidden_element(tag: Tag) -> bool:
    if not isinstance(tag, Tag) or tag.attrs is None:
        return False
    style = (tag.get("style") or "").replace(" ", "").lower()
    if "display:none" in style or "visibility:hidden" in style or "opacity:0" in style:
        return True
    if tag.get("hidden") is not None:
        return True
    aria_hidden = (tag.get("aria-hidden") or "").lower()
    if aria_hidden == "true":
        return True
    return False


def normalize_text(text: str) -> str:
    text = html_lib.unescape(text)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    # Normalize common curly quotes & dashes
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    # Remove known minor typo found on /case-studies
    text = text.replace("aspeed forensic operation", "a speed forensic operation")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def contains_injection(text: str) -> bool:
    return any(p.search(text) for p in INJECTION_PATTERNS)


def is_noise_line(text: str) -> bool:
    t = text.strip()
    if len(t) < 3:
        return True
    if len(t) < 36 and any(p.match(t) for p in NOISE_LINE_PATTERNS):
        return True
    return False


def categorize_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/") or "/"
    if path == "/":
        return "company"
    if path.startswith("/services"):
        return "service"
    if path.startswith("/solutions"):
        return "solution"
    if path.startswith("/case-studies"):
        return "case-study"
    if path.startswith("/hire"):
        return "hire"
    if path.startswith("/careers"):
        return "careers"
    if path.startswith("/blog"):
        return "blog"
    return "company"


def extract_blocks_from_html(html: str) -> tuple[str, list[dict]]:
    soup = BeautifulSoup(html, "html.parser")

    title = ""
    if soup.title and soup.title.string:
        title = normalize_text(soup.title.string)

    # Remove comments & non-content tags completely
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for tag in soup.find_all(["script", "style", "svg", "noscript", "iframe", "nav", "footer", "form"]):
        tag.decompose()

    # Remove hidden elements (prevents indirect prompt injection)
    for tag in list(soup.find_all(True)):
        if is_hidden_element(tag):
            tag.decompose()

    root = soup.find("main") or soup.find("article") or soup.body or soup

    # Extract ordered heading + text blocks while avoiding nested double-extraction
    blocks: list[dict] = []
    seen_local: set[str] = set()
    current_heading = "Overview"

    for el in root.find_all(BLOCK_TAGS):
        # Skip list items or paragraphs nested inside another matched paragraph/heading
        if el.find_parent(("h1", "h2", "h3", "h4", "p")):
            continue
        # If this <p> wraps a list we will handle children instead
        if el.name == "p" and el.find("li"):
            continue
        txt = normalize_text(el.get_text(" ", strip=True))
        if not txt or is_noise_line(txt) or contains_injection(txt):
            continue
        norm_key = re.sub(r"\W+", " ", txt.lower()).strip()
        if not norm_key or norm_key in seen_local:
            continue
        seen_local.add(norm_key)

        if el.name in ("h1", "h2", "h3", "h4"):
            current_heading = txt
            blocks.append({"type": "heading", "level": el.name, "text": txt, "heading": current_heading})
        else:
            blocks.append({"type": "text", "tag": el.name, "text": txt, "heading": current_heading})

    # Fallback: if <main> had div-based cards with no <p>/<li> (rare React components)
    if len(blocks) < 3:
        fallback_txt = normalize_text(root.get_text("\n", strip=True))
        for line in fallback_txt.split("\n"):
            line = line.strip()
            if line and not is_noise_line(line) and not contains_injection(line):
                norm_key = re.sub(r"\W+", " ", line.lower()).strip()
                if norm_key and norm_key not in seen_local:
                    seen_local.add(norm_key)
                    blocks.append({"type": "text", "tag": "div", "text": line, "heading": current_heading})

    return title, blocks


def clean_crawled_pages(raw_dir: Path, out_path: Path) -> dict:
    manifest = json.loads((raw_dir / "manifest.json").read_text(encoding="utf-8"))
    raw_pages: list[dict] = []
    block_doc_freq: Counter[str] = Counter()

    for entry in manifest["pages"]:
        html_path = raw_dir / entry["file"]
        if not html_path.exists():
            continue
        html = html_path.read_text(encoding="utf-8", errors="ignore")
        title, blocks = extract_blocks_from_html(html)
        category = categorize_url(entry["url"])
        # Note: JSON-LD description on homepage wrongly says "Bengaluru-based" and is intentionally NOT extracted.
        page_keys = set()
        for b in blocks:
            if b["type"] == "text" and len(b["text"]) >= 45:
                key = hashlib.md5(re.sub(r"\W+", " ", b["text"].lower()).strip().encode()).hexdigest()
                page_keys.add(key)
        for k in page_keys:
            block_doc_freq[k] += 1

        raw_pages.append(
            {
                "url": entry["url"],
                "title": title,
                "category": category,
                "in_sitemap": entry.get("in_sitemap", True),
                "crawled_at": entry.get("crawled_at", ""),
                "blocks": blocks,
            }
        )

    # Boilerplate detection: remove identical long text blocks repeating on >= 4 pages
    # (keep on /about and /contact so key testimonials/contact blocks remain once where relevant)
    boilerplate_hashes = {k for k, cnt in block_doc_freq.items() if cnt >= 4}
    removed_boilerplate = 0
    cleaned_pages: list[dict] = []

    for p in raw_pages:
        kept_blocks: list[dict] = []
        keep_shared = p["url"].endswith(("/about", "/contact", "/certifications")) or p["url"] == "https://puretechnology.in/"
        for b in p["blocks"]:
            if b["type"] == "text" and len(b["text"]) >= 45:
                key = hashlib.md5(re.sub(r"\W+", " ", b["text"].lower()).strip().encode()).hexdigest()
                if key in boilerplate_hashes and not keep_shared:
                    removed_boilerplate += 1
                    continue
            kept_blocks.append(b)

        full_text = "\n".join(b["text"] for b in kept_blocks).strip()
        word_count = len(full_text.split())
        if word_count < 25:
            continue

        cleaned_pages.append(
            {
                "url": p["url"],
                "title": p["title"],
                "category": p["category"],
                "in_sitemap": p["in_sitemap"],
                "crawled_at": p["crawled_at"],
                "word_count": word_count,
                "blocks": kept_blocks,
                "text": full_text,
            }
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for p in cleaned_pages:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

    stats = {
        "pages_cleaned": len(cleaned_pages),
        "boilerplate_blocks_removed": removed_boilerplate,
        "unique_boilerplate_patterns": len(boilerplate_hashes),
        "total_words": sum(p["word_count"] for p in cleaned_pages),
        "categories": dict(Counter(p["category"] for p in cleaned_pages)),
    }
    print(
        f"[clean] saved {stats['pages_cleaned']} pages "
        f"({stats['total_words']:,} words, removed {removed_boilerplate} boilerplate blocks)"
    )
    return stats


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    clean_crawled_pages(root / "data" / "raw", root / "data" / "processed" / "pages.jsonl")
