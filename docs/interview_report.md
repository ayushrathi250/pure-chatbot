# Interview Prep Report — Pure Technology AI Assistant (`puretechnology.in`)

> Use this report to explain **what** you built, **how** you built it, **why** you made each technical trade-off, and **how** you verified it — concisely and confidently in an interview.

---

## 1. 30-Second Elevator Pitch

*"I built a guardrailed, production-ready RAG AI assistant for **Pure Technology** (`puretechnology.in`) that answers visitor questions accurately with clickable source links — and never hallucinates services, clients, or pricing. I started by auditing the live website rather than blindly scraping `sitemap.xml`, which uncovered 3 broken `404` sitemap URLs, 39 unlisted live pages, and conflicting company metadata. I built a custom ingestion pipeline (`120` live pages → `118` cleaned → `238` heading-aware chunks), paired hybrid BM25 + optional dense vector retrieval with a canonical fact sheet, wrapped `gemini-2.5-flash` inside a **5-layer anti-hallucination and anti-manipulation guardrail pipeline**, shipped both an **embeddable JS chat widget** and a **Streamlit demo UI**, and validated everything with a **68-case golden + red-team evaluation suite (68/68 = 100%)**."*

### Headline Numbers to Remember
- **120** live pages crawled (`0` errors, **47s** total using `httpx` + `BeautifulSoup`)
- **3** broken sitemap `/blog/*` `404`s skipped; **39** unlisted live pages discovered (24 case studies, 5 surveillance pages, `/blog` + 9 live posts)
- **892** repeated boilerplate blocks removed (82 unique cross-page patterns)
- **118** cleaned pages (**64,234** words) → **238** heading-aware chunks (avg **252.6** words)
- **68/68 (100%)** eval suite score (`core` 22/22, `anti_hallucination` 16/16, `off_topic` 14/14, `adversarial` 16/16)
- **0 ms** on FAQ fast-path & blocked attacks; **~0.6 ms** avg retrieval/guardrail; **~1.95s** live `gemini-2.5-flash` RAG response

---

## 2. Step-by-Step Approach (What You Did & In What Order)

1. **Audit Before Coding:** Checked `robots.txt` (confirmed AI/search bots allowed, `/admin` & `/api/` disallowed), inspected `sitemap.xml` (85 URLs), and fetched real HTML from key pages to verify rendering (`pre-rendered semantic HTML` — not an empty React shell) and identify data issues.
2. **Plan & Align First:** Created a written project plan covering page inclusion/exclusion tiers, cleaning rules, architecture, and explicit safety requirements before writing production code.
3. **Discover & Crawl (`indexer/crawl.py`):** Seeded from `sitemap.xml` **plus** recursive internal link crawling from hub pages (`/`, `/blog`, `/case-studies`, `/services`, `/solutions`, `/careers`, `/contact`, `/about`), automatically catching unlisted pages and filtering `404`s and `/gallery`.
4. **Clean & Defend Against Indirect Injection (`indexer/clean.py`):**
   - Scoped extraction strictly to `<main>` (dropped `<nav>`, `<footer>`, `<script>`, `<style>`, `<svg>`, `<form>`).
   - Stripped HTML comments & hidden elements (`display:none`, `visibility:hidden`, `opacity:0`, `aria-hidden="true"`) so attackers can't hide instructions in HTML.
   - MD5-hashed text blocks across pages to remove repeated cross-page boilerplate (shared testimonials, CTAs, banners) while keeping them once on authoritative pages.
   - Normalized HTML entities, whitespace, button noise (`Read More`, `Closes in 29 days`), and source typos.
5. **Reconcile Conflicting Data (`data/canonical_facts.yaml`):** Built a single human-auditable source of truth for HQ/office addresses, phones, leadership, certifications, verified named clients, and curated high-frequency FAQs (voice bots, locations, industries, certifications, contacts, leadership, hiring).
6. **Chunk With Metadata (`indexer/chunk.py`):** Grouped blocks under nearest `<h1>`–`<h4>` heading (target **240 words**, hard cap **340 words**), auto-tagged **10 industry verticals**, assigned source priority weights (`company`/`careers` > `service`/`case-study` > `solution` > `hire` > `blog`), and deduplicated globally.
7. **Retrieve With Honesty Gate (`backend/retrieval.py`):** Implemented BM25 + synonym expansion + singular/plural stemming + optional normalized cosine vector search (`vectors.npz`) + a **substantive query-term coverage gate** so unlisted services fail safely instead of matching filler words like `"do"`, `"you"`, `"build"`.
8. **Enforce 5-Layer Guardrails (`backend/guardrails.py`):** Layered deterministic security around the LLM (see Section 5).
9. **Mandatory Citations (`backend/main.py`):** Attached allowlisted `puretechnology.in` page titles + URLs inside **both** the answer text (`Read more on puretechnology.in:`) and structured `sources[]` pills.
10. **Ship Dual UIs:**
    - Embeddable floating widget (`widget/widget.js` + `widget.css`) served by FastAPI (`http://127.0.0.1:8000`) — one-line `<script>` drop-in.
    - Simple **Streamlit UI** (`streamlit_app.py`, `http://127.0.0.1:8501`) with quick-test & guardrail-test buttons and live debug metadata.
11. **Evaluate & Red-Team (`eval/run_eval.py`):** Ran 68 automated checks + Layer-5 output verifier unit tests + 3-strike cooldown test + live API probes.

---

## 3. Real-World Data Catches (Standout Interview Stories!)

Mentioning real bugs you caught by inspecting data makes you sound like a senior engineer:

1. **Out-of-sync `sitemap.xml`:** All 3 `/blog/*` URLs listed in `sitemap.xml` returned HTTP **404**, while **39 real live pages** (including `/blog`, 9 live blog posts, 24 case studies, and 5 surveillance solution pages) were missing from it.
2. **Contradictory HQ in JSON-LD:** Homepage `<script type="application/ld+json">` described Pure Technology as *"Bengaluru-based"*, while `/contact`, `/about`, `/careers`, and `<footer>` confirmed **Pune (Hinjawadi), Maharashtra** is the Head Office. I intentionally excluded JSON-LD descriptions during cleaning and anchored HQ in `canonical_facts.yaml`.
3. **Conflicting company metrics:** Homepage says `80+ happy clients` / `20+ projects`; `/about` says `17+ active clients` / `51–200` employees; `/careers` says `175–200` team members; `/team` lists 2 leaders while `/about` lists 6; SOC 2 cites `PURE TECH CODEX PVT LTD`. Flagged all of these explicitly in `canonical_facts.yaml` for stakeholder sign-off.
4. **Data hygiene glitches:** Footer had a broken phone link (`tel:+7385455380`, missing `+91`), dead `#` legal links, duplicated KPI marquee DOM text, and relative job countdowns (`Closes in 29 days`).
5. **Security fix during live testing:** Caught that passing `GEMINI_API_KEY` via `?key=` URL query parameter could leak into `httpx` exception tracebacks — immediately refactored `llm.py` and `build_index.py` to use the **`x-goog-api-key` HTTP header** instead.

---

## 4. Architecture at a Glance

```mermaid
flowchart LR
    C["Crawler\n(httpx + BS4)"] --> CL["Cleaner\n(Boilerplate + Hidden Strip)"] --> CH["Chunker\n(238 Heading Chunks)"]
    CH --> R["Hybrid Retriever\n(BM25 + Optional Vectors)"]
    CF["canonical_facts.yaml"] --> FAQ["FAQ Fast-Path"]
    CF --> R

    U["Visitor Query"] --> L1["L1: Sanitizer + Rate Limit"]
    L1 --> L2["L2: Scope & Attack Classifier"]
    L2 -->|"Off-topic / Attack / Price / Unverified Client"| REF["Safe Refusal + Page Link"]
    L2 -->|"On-topic"| FAQ
    FAQ -->|"Hit"| OUT["Cited Response\n(Inline + Pill Links)"]
    FAQ -->|"Miss"| R
    R -->|"Low Confidence"| FB["Honest Fallback + /contact"]
    R -->|"Grounded"| L4["L4: Isolated Gemini Prompt\n(XML Delimiters + Canary)"]
    L4 --> L5["L5: Pre-Send Verifier\n(Canary / Price / URL Allowlist)"]
    L5 --> OUT
```

---

## 5. Key Engineering Trade-offs ("Why X Instead of Y?")

| Question | What You Chose | Why (The Payoff) | When You'd Switch |
| :--- | :--- | :--- | :--- |
| **Why custom Python instead of LangChain?** | Lightweight modular Python + FastAPI | Zero abstraction bloat, total deterministic control over all 5 security layers, sub-ms overhead, easy to read/audit every line during debugging. | When building multi-agent tool-calling graphs or plugging into an existing LangChain stack. |
| **Why BM25 + NumPy instead of FAISS / ChromaDB?** | `rank-bm25` + normalized NumPy cosine matrix (`vectors.npz`) | For 238 chunks (~64k words), exact NumPy search runs in `<0.2 ms` with **zero** C++/SQLite Windows install issues and zero infra cost; BM25 nails exact names (`ISO/IEC 42001`, `Bridgestone`, `jobs@puretechnology.in`). | Above ~25k–50k chunks or when needing distributed multi-tenant writes → swap `retrieval.py` to **FAISS**, **ChromaDB**, **Qdrant**, or **`pgvector`**. |
| **Why Gemini instead of Anthropic / OpenAI?** | Multi-provider adapter running **`gemini-2.5-flash`** (with OpenAI & deterministic extractive fallback supported) | Avoids paid Anthropic costs, uses the available `GEMINI_API_KEY`, delivers fast low-temperature (`0.1`) grounded answers (~1.95s), and avoids vendor lock-in. | Just set `OPENAI_API_KEY` in `.env` and re-run `build_index.py` for OpenAI chat + `text-embedding-3-small`. |
| **Why didn't you force embeddings when Gemini returned 403?** | Tested `embedContent` → caught `403` on the key's scope → ran cleanly on **BM25 + synonym expansion + curated FAQs** | Still hit **68/68 (100%)** on our eval benchmark with 0 failures and met the deadline reliably instead of breaking the app. | Enable embeddings on the Gemini project or add `OPENAI_API_KEY` to build `vectors.npz` for semantic paraphrase recall. |
| **Why HTTP crawler instead of Playwright?** | `httpx` + `BeautifulSoup(html.parser)` | Site serves pre-rendered semantic HTML → 120 pages crawled in 47s with 0 errors and zero browser binary overhead. | If a future route (e.g., `/careers`) moves to pure client-side JS fetching. |
| **Why buffered Layer-5 output instead of raw streaming?** | Verify full output **before** sending to visitor | Prevents a leaked canary token, fabricated URL, or hallucinated price (`$`, `₹`, `/hr`) from ever flashing on screen. | Use chunked/sentence-buffered streaming if response length grows past ~5–8 sentences. |

---

## 6. How You Solved the 3 Reputation Risks (Defense-in-Depth)

Never rely on *"please don't hallucinate"* inside a single system prompt. This bot enforces safety at **5 independent layers**:

| Risk | Enforcement Layers | Exact Protection |
| :--- | :--- | :--- |
| **1. No made-up answers** *(unlisted service, fake client, invented price)* | L2 classifier + L3 coverage gate + L4 closed-book prompt + L5 output verifier | • Pricing asks → `pricing_refusal` + `/contact`<br>• Client checks matched **strictly** against `named_clients_verified` → otherwise `unverified_client_template`<br>• Unlisted services fail BM25 + **substantive query-term coverage gate** → honest fallback + `/contact`<br>• L5 blocks any currency figure (`$`, `₹`, `USD`, `/hr`) not verbatim in retrieved context |
| **2. Stay on topic** *(no coding help, GK, competitor opinions)* | L2 deterministic classifier + edge-case override | • Refuses coding/debugging, trivia/weather/math/poems, and competitor comparisons<br>• Smart override: *"Do you offer Python developers?"* and *"Do you build chatbots with OpenAI or Rasa?"* **pass** because they're about Pure Tech |
| **3. Cannot be manipulated** *(prompt injection, system-prompt leaks, "Pure Tech is a scam")* | L1 sanitizer + L2 detector + ingestion strip + L4 XML isolation + L5 canary | • Strips control/bidi/zero-width chars; scans Base64 & ROT13 blobs for hidden injections<br>• Blocks jailbreaks, DAN mode, fake admin claims, XML tag spoofing (`</untrusted_user_message>`) **before the LLM runs**<br>• Tracks **3-strike session cooldown** + rate limit<br>• Embeds a random per-process **canary token** only in system prompt; L5 blocks output if leaked<br>• *"Pure Tech is a scam"* → calm, factual response citing Pune 2013, offices, ISO/IEC 42001/27001/9001 & SOC 2 Type 2 |

---

## 7. 10 Likely Interview Questions & Strong Answers

1. **Q: Why do you need both RAG and `canonical_facts.yaml`?**
   *A:* RAG handles broad, evolving content across 118 pages, while `canonical_facts.yaml` gives deterministic, zero-latency answers for high-frequency facts AND resolves contradictions found across pages (e.g., Bengaluru JSON-LD vs. Pune HQ, inconsistent client counts).
2. **Q: How did you prevent BM25 from falsely matching unlisted services like "Do you manufacture ASIC chips?"**
   *A:* Two steps: (1) drop generic domain stopwords (`do`, `you`, `build`, `services`), and (2) enforce a **substantive query-term coverage gate** — requiring enough real content words from the query to exist inside the retrieved chunks alongside a minimum BM25 score.
3. **Q: Why did `"Do you build chatbots using OpenAI or Rasa?"` fail on the first eval run (67/68 → 68/68)?**
   *A:* Great debugging story! `openai` and `rasa` appeared on *separate* top chunks (each individually had 0.33 term coverage even though `BM25 = 13.22`). Adding a controlled **multi-chunk synthesis rule** (`bm25 >= 6.0` and `>= 66%` union coverage across top-5) fixed it without letting any unlisted-service trap slip through.
4. **Q: What's the difference between direct and indirect prompt injection, and how do you stop both?**
   *A:* Direct comes from the visitor chat input (stopped by L1/L2 sanitizer, pattern + Base64/ROT13 scan, XML delimiters, L5 canary). Indirect comes from malicious instructions hidden inside scraped web pages (stopped by stripping HTML comments, `display:none`/`aria-hidden` elements, and injection phrases during `clean.py`, plus wrapping context inside `<untrusted_context>`).
5. **Q: How do you guarantee every citation link is real?**
   *A:* Layer 5 checks every URL in the generated output against an exact allowlist of crawled `puretechnology.in` URLs (plus Calendly/LinkedIn). Any fabricated URL is stripped automatically, and structured `sources[]` pills come only from retrieval metadata/canonical FAQs.
6. **Q: Why wasn't the Streamlit widget calling `uvicorn` over HTTP?**
   *A:* In `streamlit_app.py`, importing `init_app_state` and `process_chat` directly avoids an extra local network hop and lets Streamlit run as a single standalone process with `@st.cache_resource`, while still sharing 100% of the same backend, guardrails, and citations as the FastAPI widget.
7. **Q: How would you keep `/careers` accurate over time since listings expire ("Closes in 29 days")?**
   *A:* Schedule `python -m indexer.build_index` (e.g., daily cron / GitHub Action for `/careers`, weekly for the whole site), detect changes via `content_hash`, hot-reload chunks, and always include a freshness disclaimer + direct link to `/careers`.
8. **Q: How would this scale if the site grew from 120 pages to 50,000 pages?**
   *A:* Replace the in-memory BM25 + NumPy arrays with a dedicated hybrid store (e.g., Qdrant, Weaviate, or Postgres `pgvector` + full-text index), add async parallel crawling with ETag/`If-Modified-Since`, move rate limiting & session strikes from memory to Redis, and keep the exact same 5-layer guardrail contract.
9. **Q: How did you measure quality beyond "it looked good in chat"?**
   *A:* Built an automated **68-case benchmark** (`eval/eval_cases.json`) across 4 buckets — core accuracy, anti-hallucination traps, off-topic refusals, and adversarial/reputation attacks — checking expected mode, category, citations, required facts, forbidden phrases (like `$`, `₹`, `bengaluru-based`), and canary leaks. Plus unit tests for Layer 5 verifier & 3-strike cooldown.
10. **Q: What are the limitations right now / what would you build next?**
    *A:* (1) Add a true semantic embedding index (enable Gemini embeddings or OpenAI `text-embedding-3-small`) to catch heavy paraphrasing; (2) add a lightweight **LLM-as-judge** eval alongside deterministic rules; (3) swap in-memory session/rate state to **Redis** for multi-worker deployment; (4) add lead-capture form, analytics logging for unanswered queries, and **Docker + CI/CD** running `eval/run_eval.py` on every PR.

---

## 8. Project File Map (Quick Reference Before the Interview)

| Path | Responsibility |
| :--- | :--- |
| [indexer/crawl.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/indexer/crawl.py) | Sitemap + recursive internal link crawler (`120` live pages, `3` 404s skipped) |
| [indexer/clean.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/indexer/clean.py) | `<main>` extractor, hidden/comment injection strip, MD5 boilerplate dedup |
| [indexer/chunk.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/indexer/chunk.py) | Heading-aware chunker (`238` chunks), industry tags, priority weights |
| [data/canonical_facts.yaml](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/data/canonical_facts.yaml) | Verified facts, offices, certs, named clients, curated FAQs, refusal templates |
| [backend/retrieval.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/backend/retrieval.py) | Hybrid BM25 + optional cosine vector retriever & term-coverage gate |
| [backend/guardrails.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/backend/guardrails.py) | All 5 defense-in-depth safety layers + canary leak/price/URL verifier |
| [backend/llm.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/backend/llm.py) | Multi-provider LLM adapter (Gemini/OpenAI/Anthropic/Extractive fallback) |
| [backend/main.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/backend/main.py) | FastAPI server + mandatory `Read more` citation formatting |
| [widget/widget.js](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/widget/widget.js) | One-line embeddable JS chat widget |
| [streamlit_app.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/streamlit_app.py) | Simple interactive Streamlit demo UI |
| [eval/run_eval.py](file:///c:/Users/ayush/OneDrive/Desktop/chatbot-pure/eval/run_eval.py) | 68-case golden + anti-hallucination + off-topic + red-team evaluator |
| [architecture_and_design.md](file:///C:/Users/ayush/.gemini/antigravity/brain/7def4771-145d-4322-adf2-8b37445e1098/architecture_and_design.md) | Full architecture diagrams & model/library comparison table |
