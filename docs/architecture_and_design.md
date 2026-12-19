# Pure Technology AI Assistant — Architecture & Design Decisions

> Verified against the live build in `c:\Users\ayush\OneDrive\Desktop\chatbot-pure` (120 live pages crawled, 118 cleaned, 238 chunks, **68/68** eval & red-team tests passing at **0.6 ms** avg latency).

---

## 1. End-to-End System Architecture

```mermaid
flowchart TB
    subgraph OFF["Offline Ingestion Pipeline (indexer/)"]
        S1["Seed: sitemap.xml + /blog + /case-studies\n(84 candidate URLs, /gallery excluded)"]
        S2["Recursive Link Crawler (indexer/crawl.py)\n120 live pages · 39 unlisted pages found · 3 404s dropped"]
        S3["HTML Cleaner & Safety Filter (indexer/clean.py)\nKeep <main>, strip nav/footer/scripts/comments/hidden text\n892 repeated boilerplate blocks removed"]
        S4["Heading-Aware Chunker (indexer/chunk.py)\n238 chunks · avg 252.6 words · industry_tags + priority"]
        S5["Canonical Fact Sheet (data/canonical_facts.yaml)\nVerified HQ, offices, certs, named clients, curated FAQs"]
        S6["Hybrid Index\nBM25 Corpus + Optional Normalized Dense Vectors\n(vectors.npz via Gemini or OpenAI embeddings)"]
        S1 --> S2 --> S3 --> S4 --> S6
        S5 --> S6
    end

    subgraph ON["Online Request Pipeline (backend/main.py)"]
        U["Visitor Message (widget/widget.js)"] --> L1["Layer 1: Input Sanitizer & Limits\nControl/bidi strip, length cap, Base64/ROT13 scan,\nrate limit & 3-strike jailbreak cooldown"]
        L1 --> L2["Layer 2: Scope, Honesty & Attack Classifier\nPrompt injection | Reputation attack | Pricing refusal |\nUnverified client | Coding / GK / Competitor"]
        L2 -->|"Blocked / Refused"| SAFE_REF["Safe Refusal + Relevant Page Link\n(Zero LLM call on attacks)"]
        L2 -->|"Allowed Pure Tech Query"| FAQ["Curated FAQ Fast-Path\n(Voice bots, locations, industries,\ncertifications, contacts, leadership, hiring)"]
        FAQ -->|"Matched"| CITE["Source Formatter & Read-More Attributor\n(Page Title + Clickable Allowlisted URL)"]
        FAQ -->|"Not a top FAQ"| L3["Layer 3: Hybrid Retriever + Confidence Gate\nBM25 (+ Cosine Vector if key set)\n+ Substantive Query-Term Coverage Check"]
        L3 -->|"Low confidence / Unlisted service"| FB["Honest Fallback Template\n+ /contact & /services links"]
        L3 -->|"Confident grounded chunks"| L4["Layer 4: Isolated Grounded Generation\nXML-delimited <untrusted_context> + canary token\nGemini / OpenAI / Anthropic / Extractive fallback"]
        L4 --> L5["Layer 5: Pre-Send Output Verifier\nBlocks canary/prompt leaks, ungrounded prices ($/₹),\nscam-agreement, strips non-allowlisted URLs"]
        L5 --> CITE
        CITE --> OUT["Final JSON Response + Widget UI\nAnswer text ('Read more on puretechnology.in:')\n+ Clickable Source Pills + Optional Calendly CTA"]
    end

    S6 -.-> L3
    S5 -.-> FAQ
    S5 -.-> L4
```

---

## 2. Why We Chose Each Pathway, Model & Library (Trade-offs & Payoffs)

| Layer | Chosen Approach | Alternatives Considered | Why Chosen & Payoffs | Trade-offs / Upgrade Path |
| :--- | :--- | :--- | :--- | :--- |
| **Orchestration** | **Lightweight Custom Python** (`FastAPI` + clean modular files) | `LangChain` / `LlamaIndex` | Zero abstraction bloat, deterministic control over all 5 security layers, sub-millisecond overhead, tiny dependency tree, easy to audit every line. | Less plug-and-play ecosystem glue; if you later add multi-agent tool calling or complex workflows, wrapping retrieval as a LangChain/LangGraph node is trivial. |
| **Crawler** | **`httpx` + `BeautifulSoup` (`html.parser`)** | Playwright / Puppeteer / Selenium | `puretechnology.in` serves **pre-rendered semantic HTML** (`<main>`, `<nav>`, `<footer>`) over HTTP 200. Crawled all 120 live pages in **47s** with **0 errors**, no headless browser needed, and no C-wheel dependency (`lxml` skipped cleanly). | If `/careers` or future pages switch to pure client-side JS rendering with no SSR HTML, add a targeted Playwright fallback pass for that route only. |
| **Vector Store & Retrieval** | **Hybrid `rank-bm25` + Normalized NumPy Cosine Matrix (`vectors.npz`)** | `FAISS`, `ChromaDB`, `Pinecone`, `pgvector` | For **238 chunks** (~64k words), an in-memory NumPy matrix computes exact cosine similarity in **< 0.2 ms** with zero native C++/SQLite lock bugs on Windows and zero hosting cost. Pairing with BM25 ensures exact matches on `ISO/IEC 42001`, `Bridgestone`, `jobs@puretechnology.in`, and phone numbers. | When the knowledge base grows past **~25,000–50,000 chunks** (or needs multi-tenant metadata filtering/distributed writes), swap `retrieval.py` cleanly to **FAISS**, **ChromaDB**, **Qdrant**, or **Supabase `pgvector`** — the rest of the app stays identical. |
| **Embedding Model** | **Optional: Gemini `text-embedding-004` or OpenAI `text-embedding-3-small`** (auto-built when API key is present) | Local `sentence-transformers` (`all-MiniLM-L6-v2` / `bge-small`) | Both cloud embedding models deliver strong semantic recall across paraphrased visitor questions at very low cost without downloading multi-hundred-MB PyTorch weights. Without a key, BM25 + synonyms + FAQ fast-path still achieve **68/68** on our benchmark. | Requires an API key + re-running `python -m indexer.build_index` when switching providers. For 100% air-gapped/on-prem hosting, plug in local `bge-small-en-v1.5`. |
| **LLM Generator** | **Multi-provider adapter (`backend/llm.py`):** `auto` picks **`gemini-2.5-flash`**, **`gpt-4o-mini`**, or **`claude-sonnet-4-20250514`** — falling back to a **deterministic Extractive Grounded mode** with zero API key | Single-vendor lock-in | Fast, low-cost, low-temperature (`0.1`) models that follow strict XML grounding rules well. Extractive fallback guarantees **0% hallucination** even offline, in CI, or before keys are added. | Extractive mode quotes verbatim sentences rather than paraphrasing fluidly; adding `GEMINI_API_KEY` or `OPENAI_API_KEY` to `.env` upgrades responses immediately to natural prose while keeping all 5 guardrail layers intact. |
| **Safety Delivery** | **Buffered Pre-Send Verification (Layer 5)** | Raw unverified token streaming | Ensures a leaked canary token, fabricated URL, or hallucinated price (`$`, `₹`, `/hr`) **never flashes on screen** for even 1 millisecond before being caught. | Slight wait for full generation when using a cloud LLM (typically ~0.4–1.2s for concise 2–6 sentence replies). |

---

## 3. How Pages Were Collected (`indexer/crawl.py`)

Verified metrics from `data/processed/index_stats.json`:
- **Seeds:** `https://puretechnology.in/sitemap.xml` (85 `<loc>` entries; `/gallery` excluded → **84 candidate URLs**) + seed hubs (`/`, `/blog`, `/case-studies`, `/services`, `/solutions`, `/careers`, `/contact`, `/about`).
- **Polite discovery:** `robots.txt` respected (`Allow: /`, `Disallow: /admin`, `Disallow: /api/`), static assets & `#`/`mailto:`/`tel:` skipped, `0.08s` request delay.
- **Broken sitemap URLs caught & dropped (3):**
  - `https://puretechnology.in/blog/cloud-security-ai` → **HTTP 404**
  - `https://puretechnology.in/blog/gcc-evolution-2026` → **HTTP 404**
  - `https://puretechnology.in/blog/vibe-coding-paradigm` → **HTTP 404**
- **Unlisted live pages discovered via recursive HTML link crawl (39):**
  - `/blog` index + **9 live manufacturing & compliant-AI blog articles**
  - **24 live `/case-studies/*` detail pages** (including `eu-fintech`, `us-health-platform`, `warehouse-management-system`, `quick-response-board`, `paintminds`, `enterprise-talent-solutions`, `global-real-estate-b2b-sales-organization`, `local-gpt-for-secure-financial-operations`, etc.)
  - **5 live AI Video Surveillance solution pages** (`intrusion-detection`, `weapon-detection`, `fire-smoke-detection`, `unauthorized-access-alerts`, `perimeter-monitoring`)
- **Result:** **120 live pages fetched, 0 errors.**

---

## 4. How Pages Were Cleaned (`indexer/clean.py`)

1. **Semantic Scoping:** Extracts content **only from `<main>`** (falling back to `<article>`/`<body>` if absent). Automatically discards `<nav>`, `<footer>`, `<script>`, `<style>`, `<svg>`, `<noscript>`, `<iframe>`, and `<form>` markup.
2. **Indirect Prompt-Injection Hygiene:** Removes all HTML comments (`<!-- ... -->`), hidden elements (`display:none`, `visibility:hidden`, `opacity:0`, `hidden`, `aria-hidden="true"`), and lines matching injection phrases.
3. **Metadata Reconciliation:** Intentionally **excludes** homepage JSON-LD `description` (which contradicted `/contact` by saying *"Bengaluru-based"* instead of Pune HQ), normalizes broken footer `tel:` link (`+7385455380` → `+91 73854 55380`), and ignores dead `#` legal links.
4. **Entity & Text Normalization:** Decodes HTML entities (`&#x27;`, `&amp;`, `&quot;`), removes zero-width/non-breaking spaces, normalizes quotes, filters short UI button noise (`Read More`, `Apply Now`, `Previous`/`Next`, `Closes in 29 days`), and fixes minor source typos (e.g., `aspeed forensic operation`).
5. **Cross-Page Boilerplate Deduplication:** MD5-hashes every text block ≥45 chars across all pages; blocks repeating on **≥4 pages** (shared testimonials, repeated CTAs, banners) are stripped from duplicate pages while preserved once on `/about`, `/contact`, `/certifications`, and `/`.
6. **Result:** **118 cleaned pages** (2 near-empty pages dropped), **64,234 clean words**, **892 boilerplate blocks removed** (82 unique repeated patterns).

| Category | Cleaned Pages | Chunks | Avg Focus |
| :--- | :---: | :---: | :--- |
| `company` | 7 | 10 | Home, About, Contact, Team, Mission/Vision, Certifications, Awards |
| `careers` | 3 | 4 | Open roles, life at Pure Tech, benefits & perks |
| `service` | 22 | 44 | AI Solutions, Voice/Chatbot Dev, AI Agents, IT Staffing, Cloud, Dev, etc. |
| `solution` | 29 | 101 | Visual Inspection, Surveillance, HRMS, SPC, OEE, Inventory, Safety, etc. |
| `case-study` | 23 | 24 | Real anonymized & named client outcomes with metrics |
| `hire` | 24 | 24 | Role-specific developer hiring pages |
| `blog` | 10 | 31 | Manufacturing digitization & compliant AI articles |
| **Total** | **118** | **238** | **Avg 252.6 words / chunk** |

---

## 5. How Content Was Chunked (`indexer/chunk.py`)

- **Heading-aware splitting:** Groups HTML blocks under their nearest `<h1>`–`<h4>` heading so each chunk stays semantically coherent (never cuts mid-sentence or merges unrelated sections).
- **Window size:** Targets **240 words**, hard-splits oversized sections at **340 words** along paragraph boundaries.
- **Metadata attached to every chunk:** `id`, `url`, `title`, `section`, `category`, `priority`, `industries[]` (auto-tagged across 10 verticals: BFSI, manufacturing, healthcare, HR/recruitment, real estate/sales, defence, retail/logistics, education, SaaS, events/media), `word_count`, `content_hash` (global dedup), `last_crawled_at`.
- **Source priority weights:** `company`/`careers` (`1.15`) > `service`/`case-study` (`1.10`) > `solution` (`1.00`) > `hire` (`0.95`) > `blog` (`0.80`) so authoritative pages rank above SEO/blog articles.

---

## 6. How Retrieval Works (`backend/retrieval.py`)

1. **Tokenization + Domain Synonym Expansion:** Lowercases, drops stopwords, matches singular/plural stems (`chatbot` ↔ `chatbots`, `job` ↔ `jobs`), and expands domain terms (`hiring` → `careers`/`jobs`/`roles`, `voice` → `calling`/`twilio`/`vonage`/`whisper`, `defence` ↔ `defense`).
2. **Hybrid Scoring:**
   - **BM25-only mode (no embedding API key):** `final_score = BM25(query, chunk) × priority`
   - **Hybrid mode (with `vectors.npz`):** `final_score = (0.55 × normalized_BM25 + 0.45 × cosine_similarity) × priority`
3. **Substantive Term Coverage Gate (Anti-Hallucination):**
   - Rejects weak generic-word overlap (`"do"`, `"you"`, `"build"`, `"services"` are stripped).
   - Passes only if:
     - `best_bm25 >= 2.2` (or `best_vector >= 0.35`), **AND**
     - Either `(union_coverage_top3 >= 55% AND best_chunk_coverage >= 40%)`, OR strong multi-chunk synthesis `(best_bm25 >= 6.0 AND union_coverage_top5 >= 66%)`, OR strong semantic match `(best_vector >= 0.58)`.
   - Unlisted services (e.g., ASIC chips, submarine welding, dental surgery, rockets) fail the gate cleanly and route to the honest fallback + `/contact` & `/services`.

---

## 7. Mandatory Source Attribution ("Read More")

Every factual, FAQ, fallback, and redirect response tells the visitor **exactly which page(s) on `puretechnology.in` it came from** in **two places**:
1. **Inline inside `answer` text** (works even in plain-text or API-only integrations):
   ```text
   **Read more on puretechnology.in:**
   • AI Chatbot Development — https://puretechnology.in/services/ai-chatbot-development
   • AI Agents Development — https://puretechnology.in/services/ai-agents-development
   ```
2. **Structured `sources[]` array** rendered in the chat widget as clickable **"Read more: {Page Title}"** pills (`url`, `label`, `title`), strictly allowlisted against crawled `puretechnology.in` URLs in Layer 5 so fabricated URLs can never appear.
*(Note: pure `prompt_injection` / empty / rate-limit blocks omit citations so attack messages aren't rewarded with extra content.)*
