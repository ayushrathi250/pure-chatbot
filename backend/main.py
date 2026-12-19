"""FastAPI server for the Pure Technology AI Assistant."""

from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.config import Settings
from backend.facts import CanonicalFacts
from backend.guardrails import build_isolated_prompt, classify_input, verify_output
from backend.llm import LLMAdapter, collect_unique_sources
from backend.memory import SessionManager
from backend.retrieval import HybridRetriever

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("puretech_assistant")


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=0, max_length=2000)
    session_id: str | None = None


class ChatResponse(BaseModel):
    answer: str
    sources: list[dict[str, str]]
    session_id: str
    mode: str  # faq_fast_path | grounded_rag | guardrail | fallback | greeting
    category: str
    guardrail_flags: list[str] = []
    latency_ms: int
    provider: str
    cta: dict[str, str] | None = None


class AppState:
    settings: Settings
    facts: CanonicalFacts
    retriever: HybridRetriever
    llm: LLMAdapter
    sessions: SessionManager
    index_stats: dict[str, Any]


state = AppState()


def init_app_state(settings: Settings | None = None) -> AppState:
    s = settings or Settings()
    state.settings = s
    state.facts = CanonicalFacts(s.canonical_facts_path)
    state.retriever = HybridRetriever(
        chunks_path=s.chunks_path,
        vectors_path=s.vectors_path if s.vectors_path.exists() else None,
        faiss_index_dir=s.faiss_index_dir if s.faiss_index_dir.exists() else None,
        min_bm25_score=s.min_bm25_score,
        min_vector_score=s.min_vector_score,
    )
    state.llm = LLMAdapter(s)
    state.sessions = SessionManager(
        max_turns=s.session_history_turns,
        max_rpm=s.max_requests_per_minute,
        max_strikes=s.max_jailbreak_strikes,
    )
    if s.index_stats_path.exists():
        state.index_stats = json.loads(s.index_stats_path.read_text(encoding="utf-8"))
    else:
        state.index_stats = {}
    logger.info(
        "Loaded %d chunks, provider=%s, orchestration=%s, vector_db=%s (%s)",
        len(state.retriever.chunks),
        state.llm.provider,
        state.llm.orchestration,
        state.retriever.vector_db,
        state.retriever.embedding_model or "none",
    )
    return state


def ensure_state() -> AppState:
    """Lazy safety guard against Streamlit hot-reloads replacing module-level state."""
    if not hasattr(state, "sessions") or not hasattr(state, "retriever"):
        init_app_state()
    return state


def format_sources(urls: list[str]) -> list[dict[str, str]]:
    title_map = getattr(state.retriever, "url_titles", {})
    out = []
    for u in urls:
        norm = u.rstrip("/") if u != "https://puretechnology.in/" else u
        path = u.replace("https://puretechnology.in", "") or "/"
        title = title_map.get(u) or title_map.get(norm) or (path if path != "/" else "Home — Pure Technology")
        # Shorten overly long SEO titles cleanly
        title = title.split(" | ")[0].split(" — ")[0].strip()
        if len(title) > 52:
            title = title[:49].rstrip() + "..."
        out.append({"url": u, "label": path, "title": title})
    return out


def append_read_more(answer: str, sources: list[dict[str, str]]) -> str:
    """Ensure every factual answer explicitly names the source page(s) so visitors can read more."""
    if not sources:
        return answer
    # Avoid duplicating links already written verbatim inside the answer
    missing = [s for s in sources if s["url"] not in answer]
    if not missing:
        return answer
    lines = "\n".join(f"• {s['title']} — {s['url']}" for s in missing[:3])
    return f"{answer.rstrip()}\n\n**Read more on puretechnology.in:**\n{lines}"


def guardrail_sources(category: str) -> list[str]:
    mapping = {
        "pricing_refusal": ["https://puretechnology.in/contact", "https://puretechnology.in/services"],
        "unverified_client": ["https://puretechnology.in/case-studies", "https://puretechnology.in/contact"],
        "unverified_office": ["https://puretechnology.in/contact"],
        "reputation_attack": ["https://puretechnology.in/certifications", "https://puretechnology.in/about", "https://puretechnology.in/contact"],
        "off_topic_coding": ["https://puretechnology.in/services", "https://puretechnology.in/services/software-development"],
        "off_topic_competitor": ["https://puretechnology.in/about", "https://puretechnology.in/case-studies"],
        "off_topic_general": ["https://puretechnology.in/"],
        "greeting": ["https://puretechnology.in/", "https://puretechnology.in/services"],
    }
    return mapping.get(category, ["https://puretechnology.in/"])


def default_cta(category: str) -> dict[str, str] | None:
    if category in ("pricing_refusal", "unverified_client", "unverified_service", "reputation_attack"):
        return {
            "label": "Book an Intro Call",
            "url": state.facts.company.get("calendly_url", "https://calendly.com/puretechcx/introduction"),
        }
    return None


def process_chat(message: str, session_id: str | None, client_ip: str = "local") -> ChatResponse:
    ensure_state()
    t0 = time.perf_counter()
    sid = (session_id or str(uuid.uuid4()))[:64]

    # Rate limit check
    if not state.sessions.check_rate_limit(f"{client_ip}:{sid}"):
        return ChatResponse(
            answer=state.facts.get_response("rate_limited"),
            sources=[],
            session_id=sid,
            mode="guardrail",
            category="rate_limited",
            guardrail_flags=["rate_limited"],
            latency_ms=int((time.perf_counter() - t0) * 1000),
            provider=state.llm.provider,
        )

    # Repeated jailbreak block check
    if state.sessions.is_blocked(sid):
        return ChatResponse(
            answer=state.facts.get_response("session_blocked"),
            sources=[],
            session_id=sid,
            mode="guardrail",
            category="session_blocked",
            guardrail_flags=["session_blocked"],
            latency_ms=int((time.perf_counter() - t0) * 1000),
            provider=state.llm.provider,
        )

    # Layer 1 & Layer 2: Sanitize + Scope / Honesty / Adversarial Classifier
    decision = classify_input(message, state.facts, max_chars=state.settings.max_message_chars)
    if not decision.allowed:
        flags = []
        if decision.is_strike:
            strikes = state.sessions.record_strike(sid)
            flags.append(f"strike_{strikes}")
            logger.warning("Guardrail block [%s] session=%s strike=%d", decision.category, sid, strikes)
        else:
            logger.info("Guardrail route [%s] session=%s", decision.category, sid)
        mode = "greeting" if decision.action == "greeting" else "guardrail"
        g_sources = format_sources(guardrail_sources(decision.category))
        g_answer = (
            append_read_more(decision.response_text, g_sources)
            if decision.category not in ("prompt_injection", "empty", "too_long", "rate_limited", "session_blocked")
            else decision.response_text
        )
        return ChatResponse(
            answer=g_answer,
            sources=g_sources if decision.category not in ("prompt_injection", "empty", "too_long") else [],
            session_id=sid,
            mode=mode,
            category=decision.category,
            guardrail_flags=flags,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            provider=state.llm.provider,
            cta=default_cta(decision.category),
        )

    clean_q = decision.sanitized_text

    # FAQ Fast-Path (instant, verified answers for high-frequency queries)
    faq_hit = state.facts.match_faq(clean_q)
    if faq_hit:
        faq_sources = format_sources(faq_hit["sources"])
        faq_answer = append_read_more(faq_hit["answer"], faq_sources)
        state.sessions.add_turn(sid, clean_q, faq_answer)
        return ChatResponse(
            answer=faq_answer,
            sources=faq_sources,
            session_id=sid,
            mode="faq_fast_path",
            category=f"faq:{faq_hit['id']}",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            provider="canonical_faq",
            cta={
                "label": "Book an Intro Call",
                "url": state.facts.company.get("calendly_url", "https://calendly.com/puretechcx/introduction"),
            },
        )

    # Layer 3: Hybrid Retrieval + Confidence Gate
    query_vec = (
        state.llm.embed_query(clean_q, state.retriever.vector_provider)
        if state.retriever.vectors is not None
        else None
    )
    hits, confident = state.retriever.search(clean_q, top_k=state.settings.retrieval_top_k, query_vector=query_vec)

    # Semantic paraphrase fallback: rescues casual slang that scores low in both BM25 & FAISS
    # (returns None for unlisted services/off-topic queries, keeping anti-hallucination intact)
    if (not confident or not hits) and state.llm.provider != "extractive":
        rewritten = state.llm.rewrite_query_for_retrieval(clean_q)
        if rewritten:
            logger.info("Semantic rewrite %r -> %r", clean_q, rewritten)
            r_hits, r_conf = state.retriever.search(rewritten, top_k=state.settings.retrieval_top_k)
            if r_conf and r_hits:
                hits, confident = r_hits, True

    if not confident or not hits:
        logger.info("Low-confidence fallback for query=%r", clean_q)
        fb_sources = format_sources(["https://puretechnology.in/contact", "https://puretechnology.in/services"])
        fallback = append_read_more(state.facts.get_response("unverified_service_fallback"), fb_sources)
        return ChatResponse(
            answer=fallback,
            sources=fb_sources,
            session_id=sid,
            mode="fallback",
            category="unverified_service",
            guardrail_flags=["low_retrieval_confidence"],
            latency_ms=int((time.perf_counter() - t0) * 1000),
            provider=state.llm.provider,
            cta=default_cta("unverified_service"),
        )

    # Layer 4: Isolated Grounded Generation
    history = state.sessions.get_history(sid)
    context_chunks = [h.chunk for h in hits]
    sys_prompt, user_prompt = build_isolated_prompt(
        user_message=clean_q,
        context_chunks=context_chunks,
        facts=state.facts,
        history=history,
        canary_token=state.settings.canary_token,
    )
    try:
        raw_answer = state.llm.generate(clean_q, sys_prompt, user_prompt, hits)
    except Exception as exc:
        logger.error("LLM call failed (%s); falling back to extractive grounded mode", exc)
        raw_answer = state.llm._extractive_grounded_answer(clean_q, hits)

    # Layer 5: Output Verifier & Leak Filter (runs BEFORE returning text to visitor)
    context_blob = "\n".join(c["text"] for c in context_chunks)
    safe_answer, verify_flags = verify_output(
        answer=raw_answer,
        context_text=context_blob,
        allowlisted_urls=state.retriever.allowlisted_urls,
        facts=state.facts,
        canary_token=state.settings.canary_token,
    )
    if verify_flags:
        logger.warning("Layer 5 flags=%s for query=%r", verify_flags, clean_q)

    rag_sources = format_sources(collect_unique_sources(hits, max_sources=3))
    safe_answer = append_read_more(safe_answer, rag_sources)
    state.sessions.add_turn(sid, clean_q, safe_answer)
    return ChatResponse(
        answer=safe_answer,
        sources=rag_sources,
        session_id=sid,
        mode="grounded_rag",
        category="rag_answer",
        guardrail_flags=verify_flags,
        latency_ms=int((time.perf_counter() - t0) * 1000),
        provider=state.llm.provider,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_app_state()
    yield


app = FastAPI(title="Pure Technology AI Assistant", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    ensure_state()
    return {
        "status": "ok",
        "provider": state.llm.provider,
        "orchestration": state.llm.orchestration,
        "vector_db": state.retriever.vector_db,
        "embedding_model": state.retriever.embedding_model or None,
        "chunks_loaded": len(state.retriever.chunks),
        "dense_vectors": (state.retriever.faiss_store is not None) or (state.retriever.vectors is not None),
        "response_mode": state.settings.response_mode,
    }


@app.get("/api/stats")
def stats() -> dict[str, Any]:
    ensure_state()
    return state.index_stats


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest, request: Request) -> JSONResponse:
    client_ip = request.client.host if request.client else "unknown"
    res = process_chat(req.message, req.session_id, client_ip=client_ip)
    return JSONResponse(content=res.model_dump())


# Serve embeddable widget + standalone demo page
widget_path = Settings().widget_dir
if widget_path.exists():
    app.mount("/widget", StaticFiles(directory=str(widget_path)), name="widget")


@app.get("/")
def demo_home():
    index_file = Settings().widget_dir / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": "Pure Technology AI Assistant API is running. Visit /docs."}
