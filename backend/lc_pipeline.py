"""LangChain LCEL (LangChain Expression Language) RAG & query-rewrite pipeline.

Wraps Pure Technology's 238 cleaned chunks as standard LangChain `Document` objects,
exposes the hybrid BM25 + coverage-gated retriever as a `BaseRetriever`, and executes
grounded generation + semantic query rewriting through `ChatPromptTemplate | llm | StrOutputParser()`.
"""

from __future__ import annotations

from typing import Any

from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import ConfigDict, Field

from backend.retrieval import HybridRetriever


class PureTechRetriever(BaseRetriever):
    """LangChain-compatible retriever wrapping our hybrid BM25 + vector + coverage-gate engine."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    engine: HybridRetriever = Field(...)
    top_k: int = 6

    def _get_relevant_documents(self, query: str, *, run_manager: Any = None) -> list[Document]:
        hits, confident = self.engine.search(query, top_k=self.top_k)
        if not confident:
            return []
        return [
            Document(
                page_content=h.chunk["text"],
                metadata={
                    "id": h.chunk["id"],
                    "url": h.chunk["url"],
                    "title": h.chunk["title"],
                    "section": h.chunk["section"],
                    "category": h.chunk["category"],
                    "priority": h.chunk.get("priority", 1.0),
                    "score": round(h.score, 4),
                    "bm25_score": round(h.bm25_score, 4),
                    "term_coverage": round(h.term_coverage, 4),
                },
            )
            for h in hits
        ]


def build_gemini_chat_model(api_key: str, model: str = "gemini-2.5-flash") -> ChatGoogleGenerativeAI:
    """Create a low-temperature Gemini chat model via LangChain."""
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=0.1,
        max_output_tokens=900,
    )


def build_grounded_rag_chain(api_key: str, model: str = "gemini-2.5-flash"):
    """Return an LCEL chain: ChatPromptTemplate | ChatGoogleGenerativeAI | StrOutputParser."""
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "{system_prompt}"),
            ("human", "{user_prompt}"),
        ]
    )
    llm = build_gemini_chat_model(api_key=api_key, model=model)
    return prompt | llm | StrOutputParser()


def build_query_rewrite_chain(api_key: str, model: str = "gemini-2.5-flash"):
    """Return an LCEL chain that maps casual/paraphrased queries to Pure Technology search terms."""
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "{system_prompt}"),
            ("human", "<query>{query}</query>"),
        ]
    )
    llm = build_gemini_chat_model(api_key=api_key, model=model)
    return prompt | llm | StrOutputParser()
