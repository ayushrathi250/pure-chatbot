"""Simple Streamlit UI for the Pure Technology AI Assistant.

Reuses backend.main directly so all 5 guardrail layers, hybrid retrieval,
canonical FAQs, and mandatory puretechnology.in citations work identically.
"""

from __future__ import annotations

import uuid

import streamlit as st

from backend.main import ensure_state, init_app_state, process_chat

st.set_page_config(
    page_title="Pure Technology AI Assistant",
    page_icon="🤖",
    layout="centered",
)


@st.cache_resource(show_spinner="Loading Pure Technology knowledge base...")
def load_backend():
    return init_app_state()


load_backend()
state = ensure_state()

if "session_id" not in st.session_state:
    st.session_state.session_id = f"st-{uuid.uuid4().hex[:10]}"
if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": (
                "Hi! I'm **Pure Technology's AI assistant**. Ask me about our "
                "**AI & voice bots**, **industries**, **office locations**, "
                "**certifications**, **case studies**, or **open roles**."
            ),
            "sources": [{"url": "https://puretechnology.in", "title": "Pure Technology", "label": "/"}],
            "meta": {"mode": "greeting", "category": "greeting", "latency_ms": 0, "guardrail_flags": []},
            "cta": None,
        }
    ]
if "pending_prompt" not in st.session_state:
    st.session_state.pending_prompt = None

# --- Sidebar ---
with st.sidebar:
    st.title("Pure Tech AI")
    st.caption("Grounded strictly in `puretechnology.in`")

    clean_stats = state.index_stats.get("clean", {})
    chunk_stats = state.index_stats.get("chunk", {})
    col1, col2 = st.columns(2)
    col1.metric("Live Pages", clean_stats.get("pages_cleaned", "—"))
    col2.metric("Chunks", chunk_stats.get("total_chunks", len(state.retriever.chunks)))

    st.info(
        f"**Provider:** `{state.llm.provider}`  \n"
        f"**Orchestration:** `{state.llm.orchestration}`  \n"
        f"**Vector DB:** `{state.retriever.vector_db}`  \n"
        f"**Embeddings:** `{state.retriever.embedding_model or 'BM25 + FAQ'}`"
    )

    st.subheader("Popular questions")
    quick_qs = [
        "What services does Pure Technology offer?",
        "Do you build voice bots?",
        "Do you work on computer vision projects?",
        "Which industries do you work with?",
        "Where are you located, and how can I contact you?",
        "What certifications do you hold?",
        "Are you hiring right now?",
    ]
    for q in quick_qs:
        if st.button(q, use_container_width=True, key=f"qq_{q}"):
            st.session_state.pending_prompt = q

    st.divider()
    show_debug = st.toggle("Show source & latency details", value=False)
    if st.button("Clear chat", type="secondary", use_container_width=True):
        st.session_state.session_id = f"st-{uuid.uuid4().hex[:10]}"
        st.session_state.messages = st.session_state.messages[:1]
        st.rerun()

# --- Main Chat View ---
st.title("Pure Technology AI Assistant")
st.caption("Every factual answer cites its source page on `puretechnology.in` so visitors can read more.")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

        if msg["role"] == "assistant":
            sources = msg.get("sources") or []
            if sources:
                cols = st.columns(min(len(sources), 3))
                for idx, src in enumerate(sources[:3]):
                    label = src.get("title") or src.get("label") or src.get("url")
                    cols[idx].link_button(f"🔗 {label}", src["url"], use_container_width=True)

            cta = msg.get("cta")
            if cta and cta.get("url"):
                st.link_button(f"📅 {cta.get('label', 'Book a Call')}", cta["url"])

            meta = msg.get("meta")
            if show_debug and meta and meta.get("mode") != "greeting":
                st.caption(
                    f"source mode: `{meta.get('mode')}` · latency: `{meta.get('latency_ms')} ms`"
                )

# Handle input from either chat box or sidebar buttons
typed_prompt = st.chat_input("Ask about services, voice bots, industries, offices, or jobs...")
prompt = typed_prompt or st.session_state.pending_prompt
st.session_state.pending_prompt = None

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.spinner("Checking verified Pure Technology sources..."):
        res = process_chat(prompt, session_id=st.session_state.session_id, client_ip="streamlit")
    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": res.answer,
            "sources": res.sources,
            "cta": res.cta,
            "meta": {
                "mode": res.mode,
                "category": res.category,
                "latency_ms": res.latency_ms,
                "guardrail_flags": res.guardrail_flags,
            },
        }
    )
    st.rerun()
