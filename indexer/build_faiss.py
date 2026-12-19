"""Build and persist a real LangChain FAISS vector store from data/processed/chunks.jsonl.

Uses free local ONNX embeddings (BAAI/bge-small-en-v1.5 via FastEmbed) — zero API credits required.
Outputs data/processed/faiss_index/{index.faiss, index.pkl}.
"""

from __future__ import annotations

import json
from pathlib import Path

from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy
from langchain_core.documents import Document

from backend.embeddings import DEFAULT_MODEL, LocalFastEmbedEmbeddings


def build_faiss_index(chunks_path: Path, index_dir: Path, model_name: str = DEFAULT_MODEL) -> int:
    docs: list[Document] = []
    with chunks_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            c = json.loads(line)
            content = f"{c['title']} | {c['section']}\n{c['text']}"
            docs.append(
                Document(
                    page_content=content,
                    metadata={
                        "id": c["id"],
                        "url": c["url"],
                        "title": c["title"],
                        "section": c["section"],
                        "category": c["category"],
                        "priority": c.get("priority", 1.0),
                        "industries": c.get("industries", []),
                    },
                )
            )

    if not docs:
        raise RuntimeError(f"No chunks found at {chunks_path}")

    print(f"[faiss] Embedding {len(docs)} documents with local FastEmbed ({model_name})...")
    embeddings = LocalFastEmbedEmbeddings(model_name=model_name)
    store = FAISS.from_documents(
        docs,
        embeddings,
        normalize_L2=True,
        distance_strategy=DistanceStrategy.MAX_INNER_PRODUCT,
    )

    index_dir.mkdir(parents=True, exist_ok=True)
    store.save_local(str(index_dir))
    print(f"[faiss] Saved FAISS index ({store.index.ntotal} vectors, dim={store.index.d}) -> {index_dir}")
    return int(store.index.ntotal)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    build_faiss_index(
        root / "data" / "processed" / "chunks.jsonl",
        root / "data" / "processed" / "faiss_index",
    )
