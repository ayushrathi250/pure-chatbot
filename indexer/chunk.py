"""Heading-aware chunker with industry tagging, source priority, and deduplication."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

PRIORITY_MAP = {
    "company": 1.15,
    "careers": 1.15,
    "service": 1.10,
    "case-study": 1.10,
    "solution": 1.00,
    "hire": 0.95,
    "blog": 0.80,
}

INDUSTRY_KEYWORDS = {
    "bfsi": ("bfsi", "bank", "banking", "financial", "fintech", "fraud", "loan", "insurance"),
    "manufacturing": ("manufacturing", "factory", "plant", "tire", "tyre", "oee", "spc", "bridgestone", "schindler", "industrial", "inspection", "scrap", "sqc"),
    "healthcare": ("healthcare", "healthtech", "hospital", "pharma", "clinical", "medical", "cpv", "apqr"),
    "hr_recruitment": ("hr ", "human resource", "recruitment", "hiring", "candidate", "resume", "interview", "paintminds", "questa", "hrms"),
    "real_estate_sales": ("real estate", "b2b sales", "outbound calling", "calling bot", "lead qualification"),
    "defence": ("defence", "defense", "ammunition", "weapon management", "depot"),
    "retail_logistics": ("retail", "e-commerce", "ecommerce", "warehouse", "inventory", "fifo", "supply chain", "logistics"),
    "education_elearning": ("education", "edtech", "e-learning", "elearning", "qgenx"),
    "software_saas": ("saas", "software & it", "customer success", "product documentation"),
    "events_media": ("photography", "event guest", "facial recognition"),
}


def detect_industries(text: str) -> list[str]:
    low = text.lower()
    tags = []
    for industry, kws in INDUSTRY_KEYWORDS.items():
        if any(kw in low for kw in kws):
            tags.append(industry)
    return tags


def chunk_pages(pages_path: Path, out_path: Path, target_words: int = 240, max_words: int = 340) -> dict:
    chunks: list[dict] = []
    seen_hashes: set[str] = set()
    skipped_dups = 0

    with pages_path.open("r", encoding="utf-8") as f:
        pages = [json.loads(line) for line in f if line.strip()]

    for page in pages:
        url = page["url"]
        title = page["title"]
        category = page["category"]
        priority = PRIORITY_MAP.get(category, 0.9)
        crawled_at = page.get("crawled_at", "")

        # Group blocks by section heading
        sections: list[tuple[str, list[str]]] = []
        cur_heading = title or "Overview"
        cur_lines: list[str] = []

        for b in page["blocks"]:
            if b["type"] == "heading":
                if cur_lines:
                    sections.append((cur_heading, cur_lines))
                    cur_lines = []
                cur_heading = b["text"]
            else:
                cur_lines.append(b["text"])
        if cur_lines:
            sections.append((cur_heading, cur_lines))

        # Pack sections into clean, coherent chunks
        buf_text: list[str] = []
        buf_words = 0
        buf_heading = title or "Overview"
        chunk_idx = 0

        def flush():
            nonlocal buf_text, buf_words, chunk_idx, skipped_dups
            if not buf_text:
                return
            body = "\n".join(buf_text).strip()
            # Drop ultra-tiny fragments
            if len(body.split()) < 15:
                buf_text = []
                buf_words = 0
                return
            h = hashlib.md5(re.sub(r"\W+", " ", body.lower()).strip().encode()).hexdigest()
            if h in seen_hashes:
                skipped_dups += 1
                buf_text = []
                buf_words = 0
                return
            seen_hashes.add(h)
            chunk_idx += 1
            header = f"{title} | {buf_heading}" if buf_heading and buf_heading != title else title
            chunks.append(
                {
                    "id": f"{hashlib.md5(url.encode()).hexdigest()[:10]}_{chunk_idx}",
                    "url": url,
                    "title": title,
                    "section": buf_heading,
                    "category": category,
                    "priority": priority,
                    "industries": detect_industries(header + " " + body),
                    "text": body,
                    "word_count": len(body.split()),
                    "content_hash": h,
                    "last_crawled_at": crawled_at,
                }
            )
            buf_text = []
            buf_words = 0

        for heading, lines in sections:
            sec_text = "\n".join(lines)
            sec_words = len(sec_text.split())
            if buf_words > 0 and buf_words + sec_words > max_words:
                flush()
            if not buf_text:
                buf_heading = heading
            if sec_words > max_words:
                # Split oversized section cleanly by paragraphs
                for line in lines:
                    lw = len(line.split())
                    if buf_words > 0 and buf_words + lw > target_words:
                        flush()
                        buf_heading = heading
                    buf_text.append(line)
                    buf_words += lw
                flush()
            else:
                buf_text.append(f"[{heading}]\n{sec_text}")
                buf_words += sec_words
                if buf_words >= target_words:
                    flush()
        flush()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    stats = {
        "total_chunks": len(chunks),
        "duplicate_chunks_skipped": skipped_dups,
        "chunks_by_category": dict(Counter(c["category"] for c in chunks)),
        "avg_chunk_words": round(sum(c["word_count"] for c in chunks) / max(1, len(chunks)), 1),
    }
    print(
        f"[chunk] saved {stats['total_chunks']} chunks "
        f"(avg {stats['avg_chunk_words']} words, skipped {skipped_dups} duplicates)"
    )
    return stats


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    chunk_pages(root / "data" / "processed" / "pages.jsonl", root / "data" / "processed" / "chunks.jsonl")
