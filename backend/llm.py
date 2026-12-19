"""Multi-provider LLM adapter: Gemini, OpenAI, Anthropic, and deterministic extractive fallback."""

from __future__ import annotations

import re
from typing import Any

import httpx
import numpy as np

from backend.config import Settings
from backend.retrieval import RetrievalHit, tokenize


class LLMAdapter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.provider = settings.resolve_provider()

    def embed_query(self, text: str) -> np.ndarray | None:
        """Compute dense query vector only if matching provider key is configured."""
        try:
            with httpx.Client(timeout=15.0) as client:
                if self.settings.gemini_api_key:
                    model = self.settings.gemini_embed_model
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
                    r = client.post(
                        url,
                        headers={"x-goog-api-key": self.settings.gemini_api_key},
                        json={"content": {"parts": [{"text": text}]}},
                    )
                    r.raise_for_status()
                    return np.asarray(r.json()["embedding"]["values"], dtype=np.float32)
                if self.settings.openai_api_key:
                    r = client.post(
                        "https://api.openai.com/v1/embeddings",
                        headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
                        json={"model": self.settings.openai_embed_model, "input": text},
                    )
                    r.raise_for_status()
                    return np.asarray(r.json()["data"][0]["embedding"], dtype=np.float32)
        except Exception:
            return None
        return None

    def generate(
        self,
        query: str,
        system_prompt: str,
        user_prompt: str,
        hits: list[RetrievalHit],
    ) -> str:
        if self.provider == "gemini":
            return self._call_gemini(system_prompt, user_prompt)
        if self.provider == "openai":
            return self._call_openai(system_prompt, user_prompt)
        if self.provider == "anthropic":
            return self._call_anthropic(system_prompt, user_prompt)
        return self._extractive_grounded_answer(query, hits)

    def _call_gemini(self, system_prompt: str, user_prompt: str) -> str:
        model = self.settings.gemini_model
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 450},
        }
        with httpx.Client(timeout=25.0) as client:
            r = client.post(
                url,
                headers={"x-goog-api-key": self.settings.gemini_api_key},
                json=payload,
            )
            r.raise_for_status()
            data = r.json()
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()

    def _call_openai(self, system_prompt: str, user_prompt: str) -> str:
        payload = {
            "model": self.settings.openai_model,
            "temperature": 0.1,
            "max_tokens": 450,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=25.0) as client:
            r = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
                json=payload,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()

    def _call_anthropic(self, system_prompt: str, user_prompt: str) -> str:
        payload = {
            "model": self.settings.anthropic_model,
            "max_tokens": 450,
            "temperature": 0.1,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        with httpx.Client(timeout=25.0) as client:
            r = client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self.settings.anthropic_api_key,
                    "anthropic-version": "2023-06-01",
                },
                json=payload,
            )
            r.raise_for_status()
            blocks = r.json().get("content", [])
            return "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()

    def _extractive_grounded_answer(self, query: str, hits: list[RetrievalHit]) -> str:
        """Zero-hallucination deterministic fallback when no LLM API key is configured.

        Selects the highest-overlap sentences verbatim from retrieved Pure Technology pages.
        """
        q_tokens = set(tokenize(query, drop_stopwords=True))
        scored_sentences: list[tuple[float, str, str]] = []
        seen: set[str] = set()

        for rank, h in enumerate(hits[:4]):
            raw_text = re.sub(r"\[[^\]]+\]\n?", " ", h.chunk["text"])
            # Split cleanly into sentences/lines
            parts = re.split(r"(?<=[.!?])\s+|\n+", raw_text)
            for p in parts:
                s = re.sub(r"\s+", " ", p).strip(" -•")
                if len(s) < 35 or len(s) > 360:
                    continue
                norm_key = re.sub(r"\W+", " ", s.lower()).strip()
                if norm_key in seen:
                    continue
                seen.add(norm_key)
                s_tokens = set(tokenize(s, drop_stopwords=True))
                overlap = len(q_tokens & s_tokens)
                if overlap == 0 and rank > 1:
                    continue
                score = overlap * 2.0 + (1.5 / (rank + 1)) + min(0.5, h.score / 20.0)
                scored_sentences.append((score, s, h.chunk["url"]))

        scored_sentences.sort(key=lambda x: x[0], reverse=True)
        picked = scored_sentences[:4]

        if not picked:
            snippet = re.sub(r"\s+", " ", hits[0].chunk["text"])[:320].strip()
            return f"Based on Pure Technology's published page:\n\n{snippet}..."

        bullets = "\n".join(f"• {s}" for _, s, _ in picked)
        return (
            f"Based on Pure Technology's published website:\n\n{bullets}\n\n"
            "For details tailored to your needs, reach out at contact@puretechnology.in "
            "or +91 99701 11283."
        )


def collect_unique_sources(hits: list[RetrievalHit], max_sources: int = 3) -> list[str]:
    urls: list[str] = []
    for h in hits:
        u = h.chunk["url"]
        if u not in urls:
            urls.append(u)
        if len(urls) >= max_sources:
            break
    return urls
