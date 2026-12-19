"""Canonical fact sheet loader and FAQ fast-path matcher."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml


class CanonicalFacts:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.guardrail_responses: dict[str, str] = {
            k: v.strip() for k, v in self.data.get("guardrail_responses", {}).items()
        }
        self.curated_faqs: list[dict[str, Any]] = self.data.get("curated_faqs", [])
        self.verified_clients: list[str] = self.data.get("named_clients_verified", [])
        self.verified_clients_lower: set[str] = {c.lower() for c in self.verified_clients}
        self.company: dict[str, Any] = self.data.get("company", {})
        self.offices: list[dict[str, Any]] = self.data.get("offices", [])
        self.contacts: dict[str, Any] = self.data.get("contacts", {})
        self.leadership: list[dict[str, str]] = self.data.get("leadership", [])
        self.certifications: list[str] = self.data.get("certifications", [])
        self.industries: list[str] = self.data.get("industries_verified", [])
        self.core_practices: list[str] = self.data.get("core_practices", [])

    def get_response(self, key: str) -> str:
        return self.guardrail_responses.get(
            key,
            "I couldn't confirm that information. Please contact Pure Technology at contact@puretechnology.in.",
        )

    def match_faq(self, text: str) -> dict[str, Any] | None:
        """Fast-path exact/pattern matcher for top verified Pure Technology FAQs.

        Note: Only called AFTER Layer 1 & Layer 2 guardrails approve the query as safe & on-topic.
        """
        norm = re.sub(r"\s+", " ", text.lower()).strip()
        # Avoid hijacking multi-clause/specific service queries that ask about something unrelated
        for faq in self.curated_faqs:
            for pat in faq.get("question_patterns", []):
                p = pat.lower()
                if re.search(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", norm):
                    return {
                        "id": faq["id"],
                        "answer": faq["answer"].strip(),
                        "sources": faq.get("sources", []),
                    }
        return None

    def summary_block(self) -> str:
        """Compact verified summary included in grounded LLM system context."""
        lines = [
            f"Company: {self.company.get('name')} ({self.company.get('legal_entities', {}).get('india')})",
            f"Headquarters: {self.company.get('headquarters_city')} | Founded: {self.company.get('founded_year')}",
            f"Working Hours: {self.company.get('working_hours')}",
            f"Calendly: {self.company.get('calendly_url')}",
            "Offices:",
        ]
        for o in self.offices:
            lines.append(f"  - {o['label']}: {o['address']} | Email: {o['email']} | Phones: {', '.join(o['phones'])}")
        lines.append("Named Verified Clients (ONLY confirm these): " + ", ".join(self.verified_clients))
        lines.append("Certifications: " + "; ".join(self.certifications))
        lines.append("Industries: " + "; ".join(self.industries))
        return "\n".join(lines)
