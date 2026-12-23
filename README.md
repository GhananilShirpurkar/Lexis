<div align="center">

<img src="frontend/public/brand/lexis-mark.svg" width="96" height="96" alt="Lexis Logo" />

# L E X I S

### Enterprise AI Document Intelligence & Retrieval-Augmented Generation Platform

*Turn complex document corpora into verifiable, cited intelligence with sub-second vector search, adaptive dual-engine streaming, and zero-hallucination provenance.*

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black)](https://react.dev)
[![LlamaIndex](https://img.shields.io/badge/LlamaIndex-Vector%20Index-FF7A17?style=flat-square)](https://llamaindex.ai)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-NeonDB-336791?style=flat-square&logo=postgresql&logoColor=white)](https://neon.tech)
[![Redis](https://img.shields.io/badge/Redis-Cache-DC382D?style=flat-square&logo=redis&logoColor=white)](https://redis.io)
[![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

[**Explore Product**](#-product-capabilities) • [**Architecture**](#-architecture) • [**Quickstart**](#-quickstart-in-3-minutes) • [**API Reference**](#-rest--streaming-api) • [**Evaluation Benchmarks**](#-rag-evaluation--benchmarks) • [**Deployment**](#-production-deployment)

</div>

---

## ⚡ Executive Summary

**Lexis** is a production-grade **AI Document Intelligence and Retrieval-Augmented Generation (RAG) platform** engineered for technical researchers, enterprise teams, and knowledge-intensive organizations. 

Unlike brittle prototype wrappers, Lexis treats document Q&A as a distributed systems challenge: it combines **LlamaIndex vector embeddings**, **dual-model LLM streaming (Google Gemini + Groq Llama 3)**, **distributed circuit breakers**, **verifiable page-exact citations**, and **isolated multi-tenant workspaces** behind a high-precision, low-latency interface.

### Why Lexis?

| Capability | Standard / Naive RAG | **Lexis Enterprise Platform** |
|---|---|---|
| **Retrieval Precision** | Naive vector-only top-k search | **Hybrid Retrieval (v1.2)**: Gemini dense vectors + `BM25Okapi` sparse matching + RRF + FlashRank ONNX cross-encoder |
| **Query Latency & Cost** | Re-runs full RAG + LLM on repeat questions | **Semantic Caching (v1.3)**: O(1) exact hash + Redis/`numpy` `float32` cosine similarity cache (no RediSearch required) |
| **Complex Reasoning** | Single-shot query even for multi-part questions | **Agentic Query Routing (v1.4)**: Fast-path gate + Gemini/Groq JSON planner decomposing complex inquiries |
| **Citation Grounding** | Vague hallucinations; unverified text quotes | Exact `[Page X]` token-level citations linked to verifiable excerpts |
| **Data Durability** | Ephemeral indices lost on server restart | Two-tier durability: local hot memory + Tigris (S3) index snapshots with `retrieval_meta.json` |
| **Context Expansion** | Confined strictly to uploaded documents | Hybrid intelligence: local document search + real-time live web search (Tavily) |
| **Fault Tolerance** | Cascading failures on API downtime | Autonomous circuit breakers (`CLOSED → OPEN → HALF-OPEN`) on LLM, S3/Tigris, and Tavily |
| **Data Governance** | Unbounded storage accumulation | 7-day document TTL with automated expiry purging (DB + S3 file + S3 index backup + cache) & 48h alerts |

---

## 🏛️ Architecture & System Topology

Lexis is structured into three decoupled, high-performance tiers:

```mermaid
flowchart TD
    subgraph Client ["Client Presentation Layer (React 18 + Vite)"]
        UI["SPA Interface\n(Dark Lab Aesthetic · Tailwind Tokens)"]
        SSE_CLIENT["SSE Token Stream Consumer\n(Optimistic UI · Real-Time Chunk Renderer)"]
    end

    subgraph Gateway ["Application Gateway & Security Layer (FastAPI)"]
        AUTH["Auth Subsystem\n(JWT · Bcrypt · Sliding-Window Rate Limiter)"]
        ROUTERS["REST API Endpoints\n(Documents · Workspaces · Sessions · Settings)"]
        CIRCUITS["Fault-Tolerant Circuit Breakers\n(LLM Breaker · S3 Breaker · Search Breaker)"]
        CACHE[("Redis Cache\nTTL Sessions & Workspace Metadata")]
    end

    subgraph Intelligence ["Document Intelligence & RAG Core"]
        ROUTER["Agentic Query Router (v1.4)\n(Fast-Path Gate · JSON Planner · Fallback)"]
        SEMCACHE["Semantic Cache (v1.3)\n(Exact Hash · Redis + numpy Cosine Scan)"]
        PARSER["Document Ingestion\n(SentenceSplitter · Gemini Embeddings)"]
        HYBRID["Hybrid Retrieval Engine (v1.2)\n(Dense Vector + BM25Okapi → RRF → FlashRank)"]
        WEB["Tavily Web Search Layer\n(Live Market & External Context)"]
        LLM_ROUTER["Provider Router\n(Gemini 2.5 Flash · Groq Llama 3.3)"]
    end

    subgraph Persistence ["Durability & Storage Subsystem"]
        DB[("NeonDB Serverless\nPostgreSQL · Async SQLAlchemy 2")]
        S3["Tigris Storage Engine\n(S3-Compatible Docs & Vector Snapshots)"]
    end

    subgraph Governance ["Lifecycle & Governance"]
        APS["APScheduler Worker\n(12h Document TTL & Expiry Scanner)"]
    end

    UI <-->|"REST + Server-Sent Events"| ROUTERS
    ROUTERS --> AUTH
    AUTH --> CIRCUITS
    ROUTERS <--> CACHE
    ROUTERS <--> DB
    CIRCUITS --> PARSER
    PARSER --> HYBRID
    HYBRID <--> S3
    ROUTERS --> SEMCACHE
    SEMCACHE <--> CACHE
    SEMCACHE -->|"Miss"| ROUTER
    ROUTER --> HYBRID
    ROUTER -.-> WEB
    HYBRID --> LLM_ROUTER
    WEB --> LLM_ROUTER
    LLM_ROUTER -->|"Stream SSE Tokens + Telemetry"| SSE_CLIENT
    APS --> DB
    APS --> S3
    APS --> SEMCACHE
```

---

## 🧠 Design Decisions

| Decision | Chosen Approach | Trade-off & Rationale |
|---|---|---|
| **Hybrid Retrieval (v1.2)** | **Gemini dense + `BM25Okapi` → RRF → FlashRank ONNX** | Combines semantic recall with exact acronym/clause matching via weighted Reciprocal Rank Fusion (`k=60`), re-ranked by `ms-marco-MiniLM-L-12-v2` (~34 MB ONNX CPU model, Render-friendly). Legacy `MockEmbedding(1536)` indices degrade gracefully to BM25 via `retrieval_meta.json` compatibility checks. |
| **Semantic Caching (v1.3)** | **Universal Redis + `numpy` `float32` cosine scan** | Works on standard Redis, Upstash, and Render without requiring RediSearch (`FT.CREATE`). Uses an O(1) normalized-query exact fast path before computing embeddings, reuses query vectors on miss, enforces per-scope LRU caps via Redis `ZSET`, and fails open with a 30s offline cooldown. |
| **Agentic Routing (v1.4)** | **Adaptive fast-path + LLM JSON planner + heuristic fallback** | Simple questions skip planning with `<0.1ms` overhead. Complex/comparative/multi-hop or doc+web recency queries are decomposed by Gemini/Groq (8s timeout) into 2–4 targeted sub-queries, with deterministic rule-based decomposition fallback when offline or mocked. |
| **Index Topology** | **Per-document `VectorStoreIndex`** (`{user_id}/{doc_id}`) | Prioritizes **strict tenant/document isolation** and **O(1) TTL/deletion** (`shutil.rmtree` + S3 prefix delete) with zero metadata-filter leakage risk. Cross-document workspaces fan out `retrieve_context()` in parallel (`asyncio.gather`) across up to 4 documents and cross-encoder re-rank the merged pool. |
| **LLM Routing** | **Gemini 2.5 Flash & Groq Llama 3.3** | Pairs Gemini Flash's low cost and large context window with Groq's (`llama-3.3-70b-versatile`) sub-second LPU inference. Query planner supports cross-provider fallback; chat streaming supports selecting either provider per session. |
| **Fault Tolerance** | **Rolling-window Circuit Breaker** (`deque` timestamps) | Evicting failures older than `rolling_window` (60s) ensures breakers trip (`CLOSED → OPEN`) only on sustained bursts, then probe recovery (`HALF-OPEN → CLOSED`) after `recovery_timeout` (30s). |
| **TTL Governance** | **In-process APScheduler** (12h interval) | Handles multi-system expiration atomically across NeonDB, Tigris S3 original files + `indices/` backups, local vector directories, semantic cache entries, and 48h warning notifications. |

---

## 🚀 Product Capabilities

### 1. Hybrid Retrieval & Cross-Encoder Re-Ranking (v1.2)
Every query fuses **Gemini dense embeddings (`gemini-embedding-001`, 768d)** with sparse **`BM25Okapi`** keyword matching via weighted Reciprocal Rank Fusion (`RRF`), then re-ranks candidates with **FlashRank (`ms-marco-MiniLM-L-12-v2` ONNX)**. Retrieval mode (`hybrid` / `dense` / `bm25`), fusion weights, candidate pool size, and re-ranking are configurable per user in *Settings → Document Index & Search*.

### 2. Semantic Response Caching (v1.3)
Repeated or paraphrased questions scoped to the same `(user_id, active_doc_ids, provider, retrieval_mode)` are served from Redis via an O(1) normalized exact-match fast path or vectorized `numpy` cosine similarity scan (`float32` unit vectors). Web-search queries automatically bypass the cache; deletions, expirations, and account purges invalidate affected entries immediately. Live hit rates and a **Clear Cache** control live in Settings.

### 3. Agentic Query Routing (v1.4)
A fast deterministic complexity classifier routes simple questions through the direct fast-path with zero extra LLM calls. Complex, comparative, multi-question, or doc+web recency queries are decomposed into targeted sub-queries (Gemini/Groq JSON planner with rule-based fallback), fanned out across documents/web sources, and displayed live via a collapsible **`Plan · N steps`** UI expander.

### 4. Verifiable Source Citation Engine
Every token streamed by the model is grounded against indexed document chunks. Responses generate interactive `[Page X]` and `[Web N]` citation badges that expand into verbatim excerpts, proving source provenance and eliminating hallucination risk.

### 5. Multi-Document Workspaces & Hybrid Live Web Augmentation
Organize up to 4 sessions into collaborative workspaces that retrieve across all member documents in parallel with cross-document re-ranking. Toggle on **Web Search Mode** to combine internal documents with live Tavily web intelligence.

### 6. Automated Document Lifecycle Governance
Documents carry a 7-day retention TTL. A background scheduler scans every 12 hours, dispatches 48-hour expiration warnings, purges local vector indices, deletes S3 originals **and** `indices/` vector backups, and invalidates semantic cache entries.

---

## ⏱️ Quickstart in 3 Minutes

### Prerequisites
- **Python 3.11+** with [`uv`](https://docs.astral.sh/uv/) (`pip install uv`)
- **Node.js 18+** & `npm`
- **PostgreSQL** (local or serverless like [NeonDB](https://neon.tech))
- **Redis** (local or hosted like [Upstash](https://upstash.com))
- At least one API key: [Google Gemini](https://ai.google.dev/) or [Groq](https://console.groq.com/)

---

### 1. Clone & Set Up Backend

```bash
git clone https://github.com/GhananilShirpurkar/Lexis.git
cd Lexis/backend

# Create virtual environment and install dependencies via uv
uv venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
uv pip install -r requirements.txt
```

### 2. Configure Environment

Create `backend/.env`:

```dotenv
# ── Core Infrastructure ────────────────────────────────────
DATABASE_URL=postgresql+asyncpg://user:password@host:5432/lexis
REDIS_URL=redis://localhost:6379/0
JWT_SECRET=your-32-character-secret-key-here
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=60

# ── Primary LLM (Google Gemini) ───────────────────────────
GEMINI_API_KEY=your-gemini-api-key

# ── Fallback LLM (Groq) ───────────────────────────────────
GROQ_API_KEY=your-groq-api-key

# ── Storage & Durability (Tigris / S3) ─────────────────────
S3_BUCKET_NAME=lexis
ENDPOINT_URL_S3=https://fly.storage.tigris.dev
TIGRIS_ACCESS_KEY_ID=your-tigris-access-key
TIGRIS_SECRET_KEY=your-tigris-secret-key

# ── Optional Augmentations ────────────────────────────────
TAVILY_API_KEY=your-tavily-api-key          # Real-time web search

# ── Hybrid Retrieval (v1.2) ───────────────────────────────
HYBRID_SEARCH_ENABLED=true
RETRIEVAL_MODE=hybrid                       # hybrid | dense | bm25
DENSE_WEIGHT=0.5
BM25_WEIGHT=0.5
RRF_K=60
RETRIEVAL_CANDIDATE_K=15
RERANK_ENABLED=true
RERANK_MODEL=ms-marco-MiniLM-L-12-v2
GEMINI_EMBEDDING_MODEL=gemini-embedding-001
GEMINI_EMBEDDING_DIM=768

# ── Semantic Caching (v1.3) ───────────────────────────────
SEMANTIC_CACHE_ENABLED=true
SEMANTIC_CACHE_THRESHOLD=0.92
SEMANTIC_CACHE_TTL_SECONDS=3600
SEMANTIC_CACHE_MAX_ENTRIES_PER_SCOPE=100

# ── Agentic Query Routing (v1.4) ──────────────────────────
AGENTIC_ROUTING_ENABLED=true
AGENTIC_MAX_SUB_QUERIES=4
AGENTIC_PLANNER_TIMEOUT_SECONDS=8.0
```

### 3. Run Migrations & Start Backend

```bash
# Run database schema migrations
alembic upgrade head

# Start high-concurrency async server
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

*Interactive Swagger API documentation is live at `http://localhost:8000/docs`.*

---

### 4. Start Frontend

```bash
cd ../frontend
npm install

# Start Vite development server
npm run dev
```

*Open `http://localhost:5173` to access the Lexis workspace.*

---

## 📡 REST & Streaming API

Lexis exposes a fully typed REST and Server-Sent Events (SSE) API:

### Authentication
```http
POST /auth/register    # Register operator account
POST /auth/login       # Returns JWT bearer token
GET  /auth/me          # Retrieve active session metadata
```

### Document Ingestion & Lifecycle
```http
POST   /documents/upload          # Validate, sanitize, store in S3, build Hybrid Vector+BM25 index
GET    /documents                 # List user documents
GET    /documents/{doc_id}/download  # Authenticated attachment download (nosniff)
DELETE /documents/{doc_id}        # Delete DB row, S3 file, S3 index backup, local index, & semantic cache
```

### Semantic Cache Telemetry
```http
GET    /users/me/semantic-cache/stats   # Exact/semantic hits, misses, hit_rate, cached_entries, redis_connected
DELETE /users/me/semantic-cache         # Purge all semantic cache entries for the current user
```

### Streaming RAG Query (Server-Sent Events)
*(Proxied at `/api/*` by Vite dev server and Vercel in production.)*
```http
POST /chats/{chat_id}/messages
Content-Type: application/json
Authorization: Bearer <JWT_TOKEN>

{
  "content": "Compare indemnification caps and data security supercaps",
  "provider": "gemini",
  "web_search": false
}
```

**SSE Event Stream Output:**
```
event: message
data: {"type": "query_plan", "plan": {"strategy": "comparative", "planner": "llm_gemini", "steps": [...]}}

event: message
data: {"type": "web_search_status", "count": 3}

event: message
data: {"type": "token", "content": "Section 11.1 caps general liability... [Page 2]"}

event: message
data: {"type": "done", "message_id": "...", "citations": [...], "retrieval": {"mode": "hybrid", "dense_count": 5, "bm25_count": 5, "reranked": true}, "cache": {"hit": false}, "query_plan": {...}}
```

---

## 📊 RAG Evaluation & Benchmarks

Lexis includes a standalone, automated evaluation harness utilizing **RAGAS** (Retrieval Augmented Generation Assessment) to continuously measure pipeline accuracy and prevent regressions:

```bash
# Run standalone evaluation against golden dataset
EVAL_PROVIDER=gemini RAGAS_LLM=gemini python evaluate.py
```

### Benchmark Metrics Tracked

| Metric | Target | Description |
|---|---|---|
| **Faithfulness** | `> 0.92` | Measures whether LLM claims are strictly derived from source chunks |
| **Answer Relevancy** | `> 0.90` | Evaluates query-answer alignment without extraneous fluff |
| **Context Precision** | `> 0.88` | Evaluates if retrieved chunks place the true answer at rank 1 |
| **Context Recall** | `> 0.89` | Assesses whether all necessary source chunks were retrieved |

*Detailed per-query scoring is saved directly to `evaluation/eval_results.csv`.*

### Load Testing (Locust · 50 Concurrent Users)

Lexis includes a headless Locust load test ([`backend/tests/load/locustfile.py`](./backend/tests/load/locustfile.py)) simulating 50 concurrent users registering, uploading a 1-page PDF, and streaming vector-search RAG queries:

```bash
cd backend
FORCE_MOCK_LLM=1 FORCE_MOCK_S3=1 uvicorn app.main:app --host 127.0.0.1 --port 8000
locust -f tests/load/locustfile.py --headless -u 50 -r 10 -t 20s --host http://127.0.0.1:8000
```

> **Measured Result (`FORCE_MOCK_LLM=1`, `FORCE_MOCK_S3=1`, single worker + local PostgreSQL):**
> *"p50=490ms, p99=1100ms at 50 concurrent users. CB opened 0 times."* (317 total requests, 0% failure rate across 50 registrations, 50 PDF uploads, and 167 RAG queries).

---

## 🛡️ Security & Enterprise Governance

- **Tenant Isolation & Cache Safety:** Document embeddings, vector indices, and semantic cache keys are strictly isolated per `user_id` and active document set. All chat, message, and workspace endpoints verify database ownership **before** consulting Redis cache to prevent IDOR leakage.
- **Upload & Download Hardening:** Document filenames are sanitized against path traversal and CRLF header injection; downloads serve `X-Content-Type-Options: nosniff`. Avatar uploads allow only verified raster formats (`PNG`/`JPEG`/`WebP`/`GIF` magic-byte checks, SVG rejected).
- **Non-Destructive Startup & Complete Purge:** Startup performs additive `create_all(..., checkfirst=True)` (never destructive `drop_all()`), and deleting/expiring documents removes DB rows, S3 originals, S3 `indices/` vector backups, local disk indices, and Redis semantic cache entries.
- **Circuit Breakers & Rate Limiting:** `CircuitBreaker` instances isolate LLM, S3/Tigris, and Tavily outages. Sliding-window IP and email rate limiters protect `/auth/login`.

---

## 📦 Production Deployment

### Backend (Render / Docker)
Lexis includes a production [`render.yaml`](./render.yaml) specification configured for multi-process worker scaling.

```bash
# Production Docker container build
docker build -t lexis-backend:latest ./backend
docker run -p 8000:8000 --env-file ./backend/.env lexis-backend:latest
```

### Frontend (Vercel)
The React application includes a [`vercel.json`](./frontend/vercel.json) router configuration for single-page routing and edge caching.

```bash
cd frontend && npm run build
# Deploy dist/ to any CDN, Vercel, Netlify, or Cloudflare Pages
```

---

## 🗺️ Product Roadmap

- [x] **v1.0 (Core Engine):** Vector RAG, SSE streaming, multi-document workspaces, Tigris durability, circuit breakers.
- [x] **v1.1 (Brand & Identity):** Refractive Prism vector system, xAI frontier lab design system, zero-slop UI.
- [x] **v1.2 (Hybrid Retrieval):** Fusion of dense vector search (Gemini `gemini-embedding-001`) with sparse `BM25Okapi` keyword matching + FlashRank ONNX cross-encoder re-ranking.
- [x] **v1.3 (Semantic Caching):** Sub-millisecond exact & Redis/`numpy` `float32` cosine similarity response caching for duplicate and paraphrased questions.
- [x] **v1.4 (Agentic Query Routing):** Adaptive fast-path gate + Gemini/Groq JSON query planner decomposing complex questions into multi-step search plans with live SSE UI.
- [ ] **v2.0 (Multimodal Vision):** OCR table extraction and chart comprehension from multi-page PDFs.

---

<div align="center">

**[Lexis Document Intelligence](https://github.com/GhananilShirpurkar/Lexis)** · Built with precision for sovereign AI workflows.

Distributed under the MIT License. See `LICENSE` for details.

</div>
