# <img src="./frontend/public/lemma-icon.svg" width="36" height="36" align="absmiddle" alt="Lemma" /> Lemma

**English** | [Tiếng Việt](./docs/README.vi.md)

**Lemma** is an interruptible, evidence-grounded AI tutor runtime that turns textbooks, research papers, lecture slides, and problem sets into stateful lessons backed by `SymPy` verification and graph-coupled memory.

Standard AI chats dump walls of text, lose lesson state whenever you ask a side question, guess algebra instead of checking it, and forget what you missed five minutes later. **Lemma** replaces stateless chat with a persistent pedagogical call stack, a live execution board synced to your reading playhead, deterministic evidence guards against hallucinated learner models, and a multi-provider key pool built to survive real study workloads.

![Lemma Interactive Classroom Demo](./promo/your-learning-promo.gif)

---

## What Makes Lemma Different Under the Hood

- Your interruptions rewrite what the AI believes it taught. When you cut in mid-lesson, **Lemma** snapshots the exact prose and board steps visible at your playhead, truncates unspoken tokens from context, isolates tangents on a side frame, and pops back to the paused step with a synthesized digest.
- Equations are verified before they are presented. Instead of next-token guessing, teaching and scratchpad agents execute multi-step `ReAct` tool calls inside an AST-whitelisted `SymPy` and `NumPy` sandbox (`2s` timeout, zero unsafe builtins) while `CriticAgent` repairs malformed `KaTeX`.
- The tutor is blocked from inventing misconceptions about you. Every saved flaw or style update must pass `EvidenceGuard` with a verbatim substring match from your messages, scratchpad, or diagram click (`"I don't know"` never corrupts your misconception graph).
- Handwriting and textbook diagrams stay spatially grounded end to end. Your canvas strokes composite step IDs underneath red ink for accurate multimodal grading, and diagram quizzes detect caption text leaks to crop off bottom spoilers (`14%` trim at `250 DPI`).
- Opposing concepts never collapse into one node. `AnchorEntityResolver` pairs vector similarity with a sibling-contrast guard (`L1` vs `L2`, `BFS` vs `DFS`, `Encoder` vs `Decoder`) to insert explicit `VERSUS` links, while `Graph-FSRS` propagates `0.35×` stability backward to learned prerequisites when you master advanced topics.
- Memory consolidates asynchronously between study bursts. At `90s` idle or lesson completion, `SleepTimeConsolidator` updates your evidence-locked cognitive profile, prunes prerequisite cycles, and precomputes a personalized bridge note for `0ms` next-chapter transitions.
- Multi-format study libraries open in seconds instead of blocking on upload. PDFs, slides (including a pure-Python OLE2 binary parser for legacy `.ppt`), Word documents, and notes ingest in `≤4`-page windows with instant `~5s` start, priority jumps to any chapter, `EN | VI` switching, and five low-glare themes.

---

## Side-by-Side Comparison

| Standard AI Chat & PDF Tools | Lemma Runtime |
| :--- | :--- |
| One flat thread that loses derivation context when you ask a side question | Stateful 4-tier call stack (`Course → Section → Side Frame → Scratchpad`) synced to your visual playhead |
| Token-predicted math that silently drops signs, constants, or derivatives | AST-sandboxed `SymPy` & `NumPy` checks inside a KV-prefix-cached `ReAct` loop plus `CriticAgent` repair |
| AI guesses why you struggled or resets memory every session | Verbatim-quote `EvidenceGuard`, background sleep consolidation, and prerequisite-propagating `Graph-FSRS` |
| Naive chunking merges similar-sounding opposites and spoils figure questions | Contrast-guarded Knowledge Graph (`VERSUS`), `250 DPI` interactive hotspots, and auto-trimmed captions |
| Single cloud key stalls behind `429` rate limits during PDF parsing | Least-loaded key pool with per-key sliding-window pacing, cooldown isolation, and vision failover |

---

## Who Lemma Is Built For

- Engineering, math, physics, and computer science students working from messy mixes of lecture slides, dense textbooks, and problem sets.
- Researchers and practitioners unpacking machine learning or scientific papers who want step-by-step derivations verified rather than paraphrased.
- Self-directed learners who want active checkpoints, exact scratchpad diagnosis, and spaced repetition that tracks real conceptual gaps.

---

## Quick Start

Lemma requires `Python 3.11+` and `Node.js 20+`. Local persistence (`data/` and `storage/`) runs out of the box without Docker.

### 1. Create `.env` in the project root

Configure **Google Gemini** for full multimodal PDF vision and visual grading.

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=your_api_key_1,your_api_key_2

LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

> [!TIP]
> Add multiple API keys to eliminate rate-limit stalls and parallelize PDF ingestion. Separate keys with commas in `.env` (`GOOGLE_API_KEY=key_1,key_2,key_3`) or paste a list inside the app under **Profile → `AI & Keys`**. Lemma balances load across healthy slots, isolates `429` cooldowns per key, splits heavy tutoring models from fast ingestion models, falls back across providers for vision, and supports Gemini, OpenAI, Claude, DeepSeek, Groq, and local Ollama.

You can also run offline with **Ollama**.

```env
LLM_PROVIDER=ollama
LLM_MODEL_NAME=qwen2.5:7b
LLM_BASE_URL=http://localhost:11434/v1
```

### 2. Start the backend (`http://localhost:8000`)

Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

macOS and Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

### 3. Start the frontend (`http://localhost:5173`)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser. Run `docker compose up -d` only if you want bidirectional sync with containerized **Qdrant** (`:6333`) and **Neo4j** (`:7474` / `:7687`).

---

## Studio Architecture

```mermaid
flowchart LR
    UI["Frontend Studio (React 19 + Vite 8 + Playhead Stepper)"] <-->|"REST & WebSocket Telemetry"| API["FastAPI Server (:8000)"]
    API --> Facade["LearningApplication Facade"]
    Facade --> Ingest["Multimodal Router, Contrast Resolver & Syllabus Merger"]
    Facade --> Runtime["Call-Stack Runtime, Professor, Simulation & Critic + SymPy ReAct"]
    Runtime --> Memory["EvidenceGuard, SleepTimeConsolidator & Graph-FSRS"]
    Ingest & Runtime --> Pool["Multi-Provider Key Pool & Sliding-Window Limiter"]
    Facade --> Store["Dual-Mode Qdrant + Neo4j / Local Disk"]
```

```text
.
├── main.py                        # FastAPI server entrypoint (:8000)
├── api/                           # REST routes, WebSocket stream & live API key pool settings
├── application/                   # Application facade, <=4-page ingestion & Kahn syllabus merger
├── agents/                        # Professor, Simulation, Critic, Quiz, Grader, Graph & Memory agents
├── runtime/                       # Call-stack engine, Playhead truncation, SymPy ReAct sandbox & sleep worker
├── orchestrator/                  # Multi-provider KeyPoolManager, rate limiter & multimodal vision service
├── database/                      # Format parsers, 250-DPI asset store, contrast entity resolver, Qdrant & Neo4j
├── core/                          # EvidenceGuard, Graph-FSRS scheduler, visual spoiler guard & i18n
├── config/                        # Pydantic environment settings (.env)
├── frontend/                      # Quiet Monograph UI, Canvas ink scratchpad, Sandboxes & SVG brand marks
├── docs/                          # Technical architecture, UI spec & G-LWM R&D notes
├── promo/                         # Demo GIF preview
└── tests/                         # Standalone backend unit & integration suites
```

---

## Verification & Documentation

Run the backend unit suite standalone without Docker or external API keys.

```bash
pytest tests/unit -q
```

Lint and build the frontend production bundle.

```bash
cd frontend
npm run lint && npm run build
```

Inspect runtime and key-pool telemetry at `GET http://localhost:8000/api/health`.

- [Vietnamese README](./docs/README.vi.md)
- [Base System Limitations & Solutions (A–Z)](./docs/base_limitations_and_solutions.md)
- [Project Handover & Architecture](./docs/HANDOVER.md)
- [UI & Design System Specification](./docs/DESIGN.md)
- [Learner World Model R&D Roadmap](./docs/world-model/01_roadmap_v1_and_v2_pro_notes.md)
