"""End-to-end indexer: crawl -> clean -> chunk -> optional dense embeddings."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from indexer.chunk import chunk_pages
from indexer.clean import clean_crawled_pages
from indexer.crawl import crawl_site


def build_embeddings_if_configured(chunks_path: Path, vectors_path: Path) -> bool:
    """Optionally compute dense embeddings via Gemini or OpenAI if API key is set."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not gemini_key and not openai_key:
        print("[embed] No GEMINI_API_KEY or OPENAI_API_KEY set; skipping dense vectors (BM25 + FAQ fast-path active).")
        return False

    import httpx
    import numpy as np

    with chunks_path.open("r", encoding="utf-8") as f:
        chunks = [json.loads(line) for line in f if line.strip()]
    texts = [f"{c['title']} - {c['section']}\n{c['text']}"[:4000] for c in chunks]
    ids = [c["id"] for c in chunks]
    vectors: list[list[float]] = []

    with httpx.Client(timeout=45.0) as client:
        if openai_key:
            model = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")
            headers = {"Authorization": f"Bearer {openai_key}"}
            batch_size = 64
            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                r = client.post(
                    "https://api.openai.com/v1/embeddings",
                    headers=headers,
                    json={"model": model, "input": batch},
                )
                r.raise_for_status()
                for item in sorted(r.json()["data"], key=lambda x: x["index"]):
                    vectors.append(item["embedding"])
            provider = f"openai:{model}"
        else:
            model = os.getenv("GEMINI_EMBED_MODEL", "text-embedding-004")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
            headers = {"x-goog-api-key": gemini_key}
            batch_size = 50
            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                payload = {
                    "requests": [
                        {"model": f"models/{model}", "content": {"parts": [{"text": t}]}}
                        for t in batch
                    ]
                }
                r = client.post(url, headers=headers, json=payload)
                r.raise_for_status()
                for emb in r.json()["embeddings"]:
                    vectors.append(emb["values"])
            provider = f"gemini:{model}"

    mat = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    mat = mat / norms
    np.savez_compressed(vectors_path, ids=np.array(ids), vectors=mat, provider=np.array([provider]))
    print(f"[embed] saved {mat.shape} normalized vectors ({provider}) -> {vectors_path}")
    return True


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env")

    raw_dir = root / "data" / "raw"
    processed_dir = root / "data" / "processed"
    pages_path = processed_dir / "pages.jsonl"
    chunks_path = processed_dir / "chunks.jsonl"
    vectors_path = processed_dir / "vectors.npz"
    stats_path = processed_dir / "index_stats.json"

    crawl_manifest = crawl_site(raw_dir)
    clean_stats = clean_crawled_pages(raw_dir, pages_path)
    chunk_stats = chunk_pages(pages_path, chunks_path)

    # Always build local FAISS vector index (free ONNX FastEmbed — zero API credits required)
    faiss_count = 0
    try:
        from indexer.build_faiss import build_faiss_index

        faiss_count = build_faiss_index(chunks_path, processed_dir / "faiss_index")
    except Exception as exc:
        print(f"[warn] FAISS build skipped: {exc}")

    has_vectors = faiss_count > 0 or build_embeddings_if_configured(chunks_path, vectors_path)

    report = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "crawl": {
            "total_live_pages": crawl_manifest["total_live_pages"],
            "sitemap_404_count": crawl_manifest["sitemap_404_count"],
            "skipped_404": crawl_manifest["skipped_404"],
            "discovered_outside_sitemap_count": len(crawl_manifest["discovered_outside_sitemap"]),
            "discovered_outside_sitemap": crawl_manifest["discovered_outside_sitemap"],
            "errors": crawl_manifest["errors"],
        },
        "clean": clean_stats,
        "chunk": chunk_stats,
        "dense_vectors_built": has_vectors,
    }
    stats_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[done] index report written to {stats_path}")


if __name__ == "__main__":
    main()
