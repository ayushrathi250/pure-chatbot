"""Sitemap + recursive internal link crawler for https://puretechnology.in.

Respects robots.txt exclusions (/admin, /api/), skips low-value/media routes (/gallery),
drops 404 URLs (like the broken /blog/* entries in sitemap.xml), and discovers live
unlisted pages such as /blog, /case-studies/*, and /solutions/* surveillance pages.
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup

BASE_URL = "https://puretechnology.in"
ALLOWED_HOST = "puretechnology.in"
USER_AGENT = "PureTechAssistantCrawler/1.0 (+https://puretechnology.in)"

SEED_PATHS = [
    "/",
    "/blog",
    "/case-studies",
    "/services",
    "/solutions",
    "/careers",
    "/contact",
    "/about",
]

EXCLUDED_PREFIXES = (
    "/admin",
    "/api",
    "/gallery",
    "/cdn-cgi",
)

STATIC_EXTENSIONS = (
    ".css", ".js", ".mjs", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg",
    ".ico", ".woff", ".woff2", ".ttf", ".pdf", ".zip", ".xml", ".json", ".mp4",
    ".webm", ".mp3", ".wav",
)


def normalize_url(url: str) -> str | None:
    """Normalize internal URL (strip fragment/query/trailing slash)."""
    if not url:
        return None
    url = url.strip()
    if url.startswith(("mailto:", "tel:", "javascript:", "#")):
        return None
    full = urljoin(BASE_URL, url)
    parsed = urlparse(full)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host != ALLOWED_HOST:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    path = re.sub(r"/+", "/", parsed.path or "/")
    if path != "/":
        path = path.rstrip("/")
    lower_path = path.lower()
    if any(lower_path.endswith(ext) for ext in STATIC_EXTENSIONS):
        return None
    if any(lower_path == p or lower_path.startswith(p + "/") for p in EXCLUDED_PREFIXES):
        return None
    return urlunparse(("https", ALLOWED_HOST, path, "", "", ""))


def fetch_sitemap_urls(client: httpx.Client) -> list[str]:
    urls: list[str] = []
    try:
        resp = client.get(f"{BASE_URL}/sitemap.xml", timeout=15.0)
        if resp.status_code == 200:
            root = ET.fromstring(resp.text)
            for loc in root.iter():
                if loc.tag.endswith("loc") and loc.text:
                    norm = normalize_url(loc.text)
                    if norm:
                        urls.append(norm)
    except Exception as exc:
        print(f"[warn] sitemap fetch failed: {exc}")
    return sorted(set(urls))


def url_to_filename(url: str) -> str:
    path = urlparse(url).path.strip("/")
    if not path:
        return "home.html"
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", path) + ".html"


def crawl_site(raw_dir: Path, max_pages: int = 200, delay_sec: float = 0.08) -> dict:
    raw_dir.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}

    visited: set[str] = set()
    queue: deque[str] = deque()
    manifest_pages: list[dict] = []
    skipped_404: list[str] = []
    errors: list[dict] = []

    with httpx.Client(headers=headers, follow_redirects=True, timeout=15.0) as client:
        sitemap_urls = fetch_sitemap_urls(client)
        print(f"[crawl] sitemap.xml yielded {len(sitemap_urls)} candidate URLs")

        for u in sitemap_urls:
            if u not in queue:
                queue.append(u)
        for p in SEED_PATHS:
            norm = normalize_url(p)
            if norm and norm not in queue:
                queue.append(norm)

        while queue and len(visited) < max_pages:
            url = queue.popleft()
            if url in visited:
                continue
            visited.add(url)

            try:
                resp = client.get(url)
            except Exception as exc:
                errors.append({"url": url, "error": str(exc)})
                continue

            if resp.status_code == 404:
                skipped_404.append(url)
                print(f"[404]   {url}")
                continue
            if resp.status_code != 200:
                errors.append({"url": url, "status": resp.status_code})
                continue
            ctype = resp.headers.get("content-type", "")
            if "text/html" not in ctype.lower():
                continue

            html = resp.text
            fname = url_to_filename(url)
            (raw_dir / fname).write_text(html, encoding="utf-8")

            in_sitemap = url in sitemap_urls
            manifest_pages.append(
                {
                    "url": url,
                    "file": fname,
                    "status": resp.status_code,
                    "in_sitemap": in_sitemap,
                    "bytes": len(html.encode("utf-8")),
                    "crawled_at": datetime.now(timezone.utc).isoformat(),
                }
            )

            # Discover internal links from HTML
            soup = BeautifulSoup(html, "html.parser")
            for a in soup.find_all("a", href=True):
                norm = normalize_url(a["href"])
                if norm and norm not in visited and norm not in queue:
                    queue.append(norm)

            if delay_sec > 0:
                time.sleep(delay_sec)

    manifest = {
        "base_url": BASE_URL,
        "crawled_at": datetime.now(timezone.utc).isoformat(),
        "total_live_pages": len(manifest_pages),
        "sitemap_404_count": len(skipped_404),
        "discovered_outside_sitemap": [p["url"] for p in manifest_pages if not p["in_sitemap"]],
        "skipped_404": sorted(skipped_404),
        "errors": errors,
        "pages": sorted(manifest_pages, key=lambda x: x["url"]),
    }
    (raw_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(
        f"[crawl] done: {manifest['total_live_pages']} live pages, "
        f"{len(skipped_404)} 404s skipped, "
        f"{len(manifest['discovered_outside_sitemap'])} extra URLs outside sitemap"
    )
    return manifest


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent.parent
    crawl_site(project_root / "data" / "raw")
