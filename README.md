# Pure Technology AI Assistant

Guardrailed RAG chatbot & embeddable website widget built for **Pure Technology** (`https://puretechnology.in`).

## Key Capabilities
- **Custom Site Crawler & Cleaner (`indexer/`):** Discovers live pages from `sitemap.xml` *plus* recursive internal links (automatically catching unlisted `/blog`, `/case-studies/*`, and `/solutions/*` pages and dropping broken `404` URLs). Cleans `<main>` content, strips hidden elements & HTML comments (indirect prompt-injection protection), and deduplicates repeated cross-page boilerplate.
- **Canonical Fact Sheet (`data/canonical_facts.yaml`):** Reconciles conflicting metrics/location metadata found on the website and powers instant, verified FAQ answers (voice bots, locations, industries, certifications, leadership, contacts).
- **5-Layer Defense-in-Depth Guardrails (`backend/guardrails.py`):**
  1. **Input Sanitizer:** Strips control/bidi/zero-width chars, enforces length limits, scans Base64/ROT13 obfuscated payloads, rate-limits + tracks repeated jailbreak strikes.
  2. **Scope, Honesty & Attack Classifier:** Blocks prompt injections, system-prompt leaks, reputational attacks (*"Pure Tech is a scam"*), coding help, general knowledge, competitor opinions, pricing/quote requests, and unverified client confirmations.
  3. **Retrieval Confidence Gate:** Requires substantive query-term coverage + minimum score before answering — otherwise honestly says it cannot confirm and directs visitors to the team.
  4. **Isolated Grounded Prompting:** XML-delimited `<untrusted_context>` / `<untrusted_user_message>` with a process-local canary token.
  5. **Output Verifier (Pre-Send):** Blocks leaked canary/system prompt fragments, ungrounded currency/pricing figures, fabricated URLs, and self-disparaging claims *before* any text reaches the visitor.
- **Multi-Provider LLM Support:** Works out-of-the-box in zero-hallucination **extractive grounded mode** with no API key, and upgrades automatically when `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY` is added to `.env`.
- **Embeddable Chat Widget (`widget/`):** One-line `<script>` drop-in with starter chips, clickable source pills, and Calendly CTA support.

## Setup & Run (Windows PowerShell)

```powershell
# 1. Activate venv (already created if set up here)
.\.venv\Scripts\Activate.ps1

# 2. Configure optional LLM key (optional — works without keys too!)
Copy-Item .env.example .env

# 3. Crawl puretechnology.in & build the clean index (re-run periodically to keep /careers fresh)
python -m indexer.build_index

# 4. Run the 68-case golden + anti-hallucination + red-team evaluation suite
python -m eval.run_eval

# 5A. Start the FastAPI + embeddable widget demo preview
uvicorn backend.main:app --host 127.0.0.1 --port 8000

# 5B. Or start the simple Streamlit UI
streamlit run streamlit_app.py
```

Open `http://127.0.0.1:8000` for the widget preview, or `http://localhost:8501` for the Streamlit UI.

## Embedding on `puretechnology.in`

```html
<script src="https://YOUR_HOST/widget/widget.js" data-api="https://YOUR_HOST/api/chat" defer></script>
```
