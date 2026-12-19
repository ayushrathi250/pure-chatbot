"""Hybrid BM25 + optional dense vector retriever with substantive term coverage gate."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "do", "does", "did", "can", "could", "would", "should", "will", "shall",
    "have", "has", "had", "may", "might", "must", "to", "of", "in", "on",
    "at", "for", "with", "by", "from", "about", "as", "into", "like", "or",
    "and", "but", "if", "not", "no", "yes", "so", "than", "that", "this",
    "these", "those", "it", "its", "you", "your", "yours", "we", "our",
    "ours", "me", "my", "i", "they", "their", "them", "what", "which", "who",
    "whom", "where", "when", "why", "how", "any", "some", "many", "much",
    "more", "most", "also", "very", "just", "please", "tell", "give", "know",
    "want", "need", "pure", "technology", "puretech", "tech", "company",
    "offer", "offers", "offered", "build", "builds", "building", "built",
    "make", "makes", "making", "work", "works", "working", "provide",
    "provides", "support", "help", "services", "service", "solutions",
    "solution", "develop", "development", "create", "use", "using", "there",
    "here", "team", "currently", "right", "now", "today", "really", "actually",
    "pt", "projects", "project", "whats", "wheres", "heres", "thats", "dont",
    "cant", "wont", "doesnt", "didnt", "isnt", "arent", "im", "ive", "youre",
}

SYNONYMS = {
    "hiring": ["careers", "jobs", "roles", "openings", "vacancy", "vacancies", "apply", "position"],
    "job": ["hiring", "careers", "openings", "roles", "apply"],
    "jobs": ["hiring", "careers", "openings", "roles", "apply"],
    "openings": ["careers", "hiring", "jobs", "roles", "open"],
    "career": ["careers", "hiring", "jobs", "roles"],
    "intern": ["internship", "interns", "fresher", "roles", "careers"],
    "salary": ["pricing", "compensation", "benefits", "perks"],
    "benefits": ["perks", "careers", "culture"],
    "chatbot": ["chatbots", "conversational", "assistant", "voice"],
    "chatbots": ["chatbot", "conversational", "assistant", "voice"],
    "bot": ["chatbot", "chatbots", "agent", "agents", "assistant"],
    "voice": ["voicebot", "calling", "twilio", "vonage", "whisper", "speech"],
    "security": ["cybersecurity", "iso", "soc", "27001", "42001", "compliance"],
    "manufacturing": ["factory", "plant", "tire", "oee", "spc", "inspection"],
    "comp": ["computer", "visual", "vision"],
    "vision": ["computer", "visual", "inspection", "surveillance", "camera", "detection"],
    "computer": ["comp", "visual", "vision", "surveillance", "inspection"],
    "location": ["located", "office", "offices", "address", "pune", "headquarters"],
    "locations": ["located", "office", "offices", "address", "pune", "headquarters"],
    "address": ["location", "located", "office", "offices", "pune"],
    "city": ["location", "located", "office", "pune", "ajman", "weston"],
    "defence": ["defense", "weapon", "ammunition", "depot"],
    "defense": ["defence", "weapon", "ammunition", "depot"],
}


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if drop_stopwords:
        return [t for t in tokens if len(t) > 1 and t not in STOPWORDS]
    return [t for t in tokens if len(t) > 1]


def expand_query_tokens(tokens: list[str]) -> list[str]:
    expanded = list(tokens)
    for t in tokens:
        if t in SYNONYMS:
            expanded.extend(SYNONYMS[t][:3])
    return expanded


@dataclass
class RetrievalHit:
    chunk: dict[str, Any]
    score: float
    bm25_score: float
    vector_score: float
    term_coverage: float


class HybridRetriever:
    def __init__(
        self,
        chunks_path: Path,
        vectors_path: Path | None = None,
        faiss_index_dir: Path | None = None,
        min_bm25_score: float = 2.2,
        min_vector_score: float = 0.56,
    ) -> None:
        self.min_bm25_score = min_bm25_score
        self.min_vector_score = min_vector_score
        self.chunks: list[dict[str, Any]] = []
        self.chunk_index_by_id: dict[str, int] = {}
        self.allowlisted_urls: set[str] = set()
        self.url_titles: dict[str, str] = {}
        self.chunk_term_sets: list[set[str]] = []
        self.bm25: BM25Okapi | None = None
        self.vectors: np.ndarray | None = None
        self.vector_provider: str = ""
        self.faiss_store: Any = None
        self.vector_db: str = "none"
        self.embedding_model: str = ""

        if chunks_path.exists():
            with chunks_path.open("r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        c = json.loads(line)
                        self.chunk_index_by_id[c["id"]] = len(self.chunks)
                        self.chunks.append(c)
                        self.allowlisted_urls.add(c["url"])
                        if c.get("title") and c["url"] not in self.url_titles:
                            self.url_titles[c["url"]] = c["title"]

        if self.chunks:
            corpus_tokens: list[list[str]] = []
            for c in self.chunks:
                combined = f"{c['title']} {c['section']} {c['category']} {' '.join(c.get('industries', []))} {c['text']}"
                toks = tokenize(combined, drop_stopwords=True)
                corpus_tokens.append(toks if toks else ["empty"])
                self.chunk_term_sets.append(set(toks))
            self.bm25 = BM25Okapi(corpus_tokens)

        # Primary vector DB: LangChain FAISS with local free FastEmbed (BAAI/bge-small-en-v1.5)
        if faiss_index_dir and (faiss_index_dir / "index.faiss").exists() and self.chunks:
            try:
                from langchain_community.vectorstores import FAISS

                from backend.embeddings import DEFAULT_MODEL, LocalFastEmbedEmbeddings

                emb = LocalFastEmbedEmbeddings(model_name=DEFAULT_MODEL)
                self.faiss_store = FAISS.load_local(
                    str(faiss_index_dir),
                    emb,
                    allow_dangerous_deserialization=True,
                )
                self.vector_db = "faiss"
                self.embedding_model = f"{DEFAULT_MODEL} (fastembed)"
            except Exception:
                self.faiss_store = None

        # Optional fallback: normalized NumPy vector matrix (OpenAI / Gemini cloud embeddings)
        if self.faiss_store is None and vectors_path and vectors_path.exists() and self.chunks:
            try:
                data = np.load(vectors_path, allow_pickle=False)
                vec_ids = list(data["ids"])
                if len(vec_ids) == len(self.chunks) and vec_ids == [c["id"] for c in self.chunks]:
                    self.vectors = data["vectors"].astype(np.float32)
                    self.vector_provider = str(data["provider"][0]) if "provider" in data else ""
                    self.vector_db = "numpy_cosine"
                    self.embedding_model = self.vector_provider
            except Exception:
                self.vectors = None

    def search(
        self,
        query: str,
        top_k: int = 6,
        query_vector: np.ndarray | None = None,
    ) -> tuple[list[RetrievalHit], bool]:
        """Returns (hits, passes_confidence_gate)."""
        if not self.chunks or not self.bm25:
            return [], False

        raw_q_tokens = tokenize(query, drop_stopwords=True)
        if not raw_q_tokens:
            return [], False

        expanded_tokens = expand_query_tokens(raw_q_tokens)
        bm25_scores = self.bm25.get_scores(expanded_tokens)

        vec_scores = np.zeros(len(self.chunks), dtype=np.float32)
        use_faiss = self.faiss_store is not None
        use_vec = use_faiss or (self.vectors is not None and query_vector is not None)
        if use_faiss:
            try:
                # LangChain FAISS similarity_search_with_score returns (Document, cosine_inner_product)
                for doc, score in self.faiss_store.similarity_search_with_score(query, k=min(24, len(self.chunks))):
                    cid = doc.metadata.get("id")
                    idx = self.chunk_index_by_id.get(cid)
                    if idx is not None:
                        vec_scores[idx] = float(score)
            except Exception:
                use_vec = False
        elif use_vec:
            qv = np.asarray(query_vector, dtype=np.float32)
            norm = float(np.linalg.norm(qv))
            if norm > 0:
                qv = qv / norm
                vec_scores = self.vectors @ qv

        max_bm25 = float(np.max(bm25_scores)) if len(bm25_scores) else 0.0
        q_set = set(raw_q_tokens)

        hits: list[RetrievalHit] = []
        for idx, c in enumerate(self.chunks):
            b_score = float(bm25_scores[idx])
            v_score = float(vec_scores[idx]) if use_vec else 0.0
            norm_b = (b_score / max_bm25) if max_bm25 > 0 else 0.0
            # Weighted blend + gentle priority multiplier
            combined = (0.55 * norm_b + 0.45 * max(0.0, v_score)) if use_vec else b_score
            combined *= float(c.get("priority", 1.0))

            # Substantive query-term coverage check (prevents false positives on unlisted services!)
            c_terms = self.chunk_term_sets[idx]
            matched_terms = sum(
                1
                for qt in q_set
                if qt in c_terms
                or qt.rstrip("s") in c_terms
                or (qt + "s") in c_terms
                or any(syn in c_terms for syn in SYNONYMS.get(qt, ()))
            )
            coverage = matched_terms / max(1, len(q_set))

            if b_score > 0.4 or v_score > self.min_vector_score:
                hits.append(
                    RetrievalHit(
                        chunk=c,
                        score=combined,
                        bm25_score=b_score,
                        vector_score=v_score,
                        term_coverage=coverage,
                    )
                )

        hits.sort(key=lambda h: h.score, reverse=True)
        top_hits = hits[:top_k]

        if not top_hits:
            return [], False

        best = top_hits[0]
        # Confidence gate:
        # 1) Must meet BM25 threshold (or strong FAISS/vector score)
        best_vec_any = float(np.max(vec_scores)) if use_vec else 0.0
        score_ok = (best.bm25_score >= self.min_bm25_score) or (
            use_vec and (best.vector_score >= self.min_vector_score or best_vec_any >= 0.62)
        )
        # 2) Substantive term coverage check (prevents false positives on unlisted services like ASIC chips/welding!)
        #    BGE cosine scores for unrelated domains sit ~0.40-0.55; genuine paraphrases sit ~0.64-0.85.
        strong_semantic_hit = use_vec and best.vector_score >= 0.67
        if len(q_set) >= 2:
            union_terms: set[str] = set()
            for h in top_hits[:5]:
                idx_terms = set(tokenize(f"{h.chunk['title']} {h.chunk['section']} {h.chunk['text']}", True))
                for t in q_set:
                    if (
                        t in idx_terms
                        or t.rstrip("s") in idx_terms
                        or (t + "s") in idx_terms
                        or any(s in idx_terms for s in SYNONYMS.get(t, ()))
                    ):
                        union_terms.add(t)
            total_coverage = len(union_terms) / len(q_set)
            strong_multi_chunk = best.bm25_score >= 6.0 and total_coverage >= 0.66
            coverage_ok = (
                strong_multi_chunk
                or (total_coverage >= 0.55 and best.term_coverage >= 0.40)
                or strong_semantic_hit
            )
        else:
            coverage_ok = best.term_coverage >= 1.0 or strong_semantic_hit

        return top_hits, bool(score_ok and coverage_ok)
