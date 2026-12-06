# <img src="./frontend/public/lemma-icon.svg" width="36" height="36" align="absmiddle" alt="Lemma" /> Lemma

**English** | [Tiếng Việt](./docs/README.vi.md)

**Lemma** is a real 1-on-1 tutor for your study materials, not a chatbot that solves problems for you.

Chatbots dump full answers that create an illusion of understanding, whereas **Lemma** guides you step by step on a live board until you can solve problems yourself.

![Lemma Interactive Classroom Demo](./promo/your-learning-promo.gif)

---

## Highlights

- Teaches in short steps on a live board and pauses at key moments so you reason through the answer.
- Proactively detects when you are stuck and opens a side scratchpad to patch missing prerequisites without spoiling the solution.
- Grades handwritten or typed math line by line and marks the exact step where your algebra went wrong.
- Checks algebra with a symbolic math engine and reviews every lesson step against the source before you rely on it.
- Builds interactive simulations directly on the board for abstract formulas, systems, and algorithms.
- Lets you crop any diagram or equation for side questions while keeping your main derivation intact.
- Merges textbooks, papers, and slides into one roadmap and schedules reviews starting from your weakest foundations.
- Turns each course into a chapter-linked Project Studio where you write the deliverable yourself and get rubric feedback grounded in the textbook.
- Greets you when you stall, suggests the next lesson, project milestone, or due review, and opens it in one click when you agree.

---

## How Lemma Stands Apart

| Typical AI Chatbots & PDF Tools | 1-on-1 Tutoring in Lemma |
| :--- | :--- |
| Dump full solutions that create an illusion of understanding | Guide step by step and pause for active reasoning |
| Sit idle waiting for prompts while you are stuck | Proactively spot struggle and patch missing prerequisites |
| Guess algebra steps or check only final answers | Verify math symbolically and flag exact scratchwork slips |
| Lose the main lesson thread whenever you ask side questions | Isolate side tangents cleanly and return to your paused step |
| Forget your actual weak spots once the chat tab closes | Track verified mistakes and schedule foundation-first reviews |
| Write your essay or proof for you when asked | Review your own draft against a rubric and never ghostwrite it |

---

## Who It Is For

- University students studying math, computer science, physics, or engineering from textbooks and slides.
- Engineers and researchers unpacking formula-heavy papers who need verified step-by-step derivations.
- Self-learners who want a real tutor checking their scratchwork instead of passive chatbot answers.

---

## Quick Start

Lemma runs locally on `Python 3.11+` and `Node.js 20+` without Docker, featuring instant `EN | VI` switching and five eye-comfort studio themes.

### 1. Create `.env` in the project root

Configure **Google Gemini** for full document vision and handwriting checks.

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=your_api_key_1,your_api_key_2

LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

> [!TIP]
> Add multiple comma-separated API keys in `.env` or paste a key list in **Profile → `AI & Keys`** to balance load automatically across Gemini, OpenAI, Claude, DeepSeek, Groq, and local Ollama.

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

Open `http://localhost:5173` in your browser, or run `docker compose up -d` if you want external Qdrant and Neo4j containers.

---

## Architecture & Project Structure

```mermaid
flowchart TB
    subgraph Client["Studio (:5173)"]
        UI["Board, Reader, Scratchpad, Graph, Review, Project Studio"]
    end

    subgraph Guards["Deterministic Runtime (:8000)"]
        Gate["Proactive Gate: 3 regimes, 0 tokens"]
        Bus["UI Action Bus: 67 typed ops, 2 tiers, K_max = 3"]
        Stack["Dialogue Call Stack: Lobby, Trunk, Section Pop, Side Frame"]
        Sandbox["AST Math Sandbox: SymPy + NumPy"]
        EvGuard["Literal Evidence Guard"]
    end

    subgraph Team["Shared BlackboardState"]
        Prof["Professor: Socratic beats + ReAct tools"]
        Critic["Critic: repair, verify, bridge"]
        Sim["Simulation: canvas micro-labs"]
        Ctx["Graph + Memory: parallel prefetch"]
    end

    subgraph Assess["Assessment Paths"]
        Scratch["Scratchpad Observer"]
        Check["Checkpoint Ladder"]
        Quiz["Quiz + Grader"]
    end

    subgraph Store["Knowledge & Memory"]
        Merger["Unified Syllabus Merger"]
        DB["Qdrant: sections + HyDE questions | Neo4j: 7-edge concept graph"]
        FSRS["FSRS-4.5 + prerequisite credit"]
        Sleep["Sleep-Time Consolidator"]
    end

    Pool["KeyPool: 6 providers, per-key RPM, failover"]

    UI <-->|"REST + WebSocket"| Gate & Bus & Stack
    Stack --> Prof
    Ctx --> Prof
    Prof <--> Critic
    Prof --> Sim
    Prof --> Sandbox
    Scratch & Check --> Sandbox
    Scratch & Check & Quiz --> EvGuard
    EvGuard --> DB & FSRS
    Merger --> DB
    DB --> Ctx
    Sleep --> DB
    Prof & Critic & Sim --> Pool
```

```text
.
├── main.py                        # FastAPI server entrypoint (:8000)
├── api/                           # 7 routers: courses/documents, chat, users & FSRS, Project Studio, LLM keys, health, WebSocket
├── application/                   # Facade, ingestion, syllabus merger, discipline profiler, mode switch & Project Studio
├── agents/                        # Professor, critic, simulation, quiz, grader, graph, memory & supervisor agents
├── runtime/                       # Call-stack runtime, proactive gate, UI action bus, ReAct tools & sleep consolidator
├── orchestrator/                  # Multi-provider key pool, per-key RPM limiter & LLM service
├── database/                      # Format router, page validator, entity resolver, Qdrant & Neo4j stores with local fallback
├── core/                          # Schemas, literal evidence guard, FSRS-4.5 scheduler & i18n
├── config/                        # Environment settings (.env)
├── frontend/                      # React + TypeScript + KaTeX studio (:5173)
├── ppcm_research/                 # Isolated Pre-Play Causal Memory research package
├── docs/                          # Architecture, design & Learner World Model notes
├── promo/                         # Demo GIF for README
└── tests/                         # Backend unit, E2E tiers 1-5 (Playwright browser tiers) & evaluation harness
```

---

## Systems & Research Architecture

Most AI tutors put a stochastic model in the driver's seat and trust the prompt to keep its algebra, its UI actions, and its picture of the student honest. Lemma inverts control. Deterministic code decides **when** the model may speak, **which** claims about math or about the learner survive verification, and **what** workspace state it may touch. The LLM writes pedagogy inside those bounds.

### 1. A Tutor–Critic team on a shared blackboard

Orchestrated a Professor–Critic–Simulation team on a shared `BlackboardState`, grounded in the retrieved section and the prerequisite graph (`agents/`, `runtime/agent_runtime.py`):

- **Professor** streams lessons beat by beat onto a 17-op chalkboard DSL (`write_eq`, `transform_eq`, `trace_step`, `fill_blank`, `pin_figure`, `pin_simulation`, ...) with Socratic checkpoints, calling four ReAct tools mid-stream (`verify_math`, `diagnose_gap`, `lookup_section`, read-only `inspect_project_studio`; at most 3 steps per turn) and spawning simulations inline.
- **Critic** runs after every main lesson beat: repairs malformed KaTeX on the board in place, checks the draft against the retrieved source and the learner's unlearned prerequisites, then approves, supplements with a bridge, replaces with a correction, or retries. One follow-up pass at most, so verification can never loop.
- **Simulation** compiles HTML5/Canvas parameter labs onto the board; settled slider telemetry (`2s` debounce, `45s` cooldown) flows back into critical-point coaching.
- **Graph** and **Memory** agents prefetch prerequisite context and episodic memory in parallel before the Professor speaks. A pure-Python **Supervisor** tags the workflow mode with zero LLM calls.

Assessment is split into three deterministic-first paths instead of one LLM grader:

- **Scratchpad observer** (`RuntimeEngine.observe_student_scratchpad`) checks typed steps or handwritten ink, falls back to SymPy on `=` and `=>` chains, and marks each line valid or struck out. An error flag survives only if the model's evidence quote appears verbatim in the student's line; otherwise it is discarded as a hallucination.
- **Checkpoint ladder** (`MultiAgentRuntime.resume_learning`) grades blanks by exact match or SymPy equivalence. Attempt 1 earns a hint; attempt 2, or `35s` of struggle, runs `diagnose_gap` and opens a side refresher frame or an inline scaffold; attempt 3 reveals and moves on. Clicks on figure regions match by center tolerance (±40 on a 0–1000 grid) or IoU ≥ 0.15.
- **Quiz grader** scores deterministically (pass threshold `0.75`); the distractor the learner picked becomes the evidence quote behind any misconception it records.

Every symbolic check runs in a restricted AST sandbox (`runtime/react_tools.py`): at most `120` AST nodes and `600` characters, a `2.0s` timeout, no imports, dunders, lambdas, definitions, loops, or `try`/`with`. Equivalence means `simplify(a - b) == 0`, or numeric agreement within `1e-4`.

### 2. Learner memory that a guess cannot write

- **Literal Evidence Contract** (`core/evidence_guard.py`). Long-running tutors drift when the model's speculation about *why* a student hesitated gets saved as fact. Lemma normalizes text (NFKC, dashes, quotes, LaTeX delimiters, whitespace) and writes a `HAS_MISCONCEPTION` edge only when the claim carries a verbatim quote from the learner's message, scratchpad line, blank, hotspot click, chosen distractor, or Project Studio draft. Replies like *"I don't know"* or *"em quên rồi"* are classified as unlearned gaps, never as misconceptions. The same guard filters learning-style updates during background consolidation.
- **Graph-coupled FSRS-4.5** (`core/fsrs_scheduler.py`). The 19-weight scheduler uses the power-law forgetting curve

  $$R(t, S) = \left(1 + \frac{t}{9S}\right)^{-1}$$

  and a card becomes due when it is overdue, carries a misconception, or drops below $R = 0.90$. A verified misconception schedules an immediate lapse (review in 10 minutes). When a learner passes a dependent concept with stability gain $\Delta S > 0$, each 1-hop prerequisite that is already learned and misconception-free receives implicit credit

  $$\Delta S_{\text{prereq}} = \min\big(1.5\,S_{\text{prereq}},\ \max(0.15,\ 0.35\,\Delta S)\big)$$

  so reviews start from the weakest foundation instead of re-drilling what downstream success already proves.
- **Sleep-time compute** (`runtime/sleep_consolidator.py`). A debounced in-process worker (no broker) fires on lesson completion, `90s` idle, or disconnect. It consolidates the learner profile, precomputes an anticipatory bridge note for the next section so it opens instantly, and prunes self-loops and 2-cycles from `PREREQUISITE_OF`.

### 3. Dialogue as a call stack

Conversation state is an explicit stack, not a flat log (`runtime/agent_runtime.py`, `frontend/src/utils/tutorStreamBlocks.ts`):

| Level | Scope | Lifetime |
| :--- | :--- | :--- |
| Lobby | Cross-course study advisor | Per visit |
| Frame 0: Course Trunk | Whole course: milestone capsules, parked lessons, course-wide Q&A | Per course |
| Frame 1: Section Pop | One section and its merged source slices | Persisted as `LessonSession` in the graph, so a paused lesson holds no RAM and survives restarts |
| Frame 2: Side Thread | One clarification on an isolated `sheet_side_*` board | Until popped |

`POP_STACK_FRAME` compresses the side thread into a one-sentence return digest and restores the parent lesson at the exact paused step. If the learner interrupts while the tutor is still streaming, the unseen prose and board items are cut into an "unspoken tail" and the question is answered inline or in a side frame. Questions that need more than the current section escalate to the Course Trunk (vector probe or an `[[ESCALATE_GLOBAL]]` sentinel from the model), leaving the paused lesson untouched.

### 4. Proactivity without tokens, agency without ghostwriting

- **Zero-token gate** (`evaluate_proactive_gate`, `runtime/telemetry_observer.py`). Pure rules over WebSocket telemetry decide whether the LLM is even consulted:
  1. `FLOW_PROTECTED`: typing faster than `15` cpm, drawing, composing a message, or inside an active lesson. Lemma stays silent.
  2. `COLD_START_STALL`: `12s` without any interaction on the Lobby or Course Trunk, once per visit. The nudge is ranked deterministically: parked lesson, active project milestone, due reviews, next unfinished section. This regime is checked before wheel-spinning so it can never be shadowed.
  3. `WHEEL_SPINNING`: `>= 5` tab switches in `60s` with no draft growth, `>= 2` submissions that still miss rubric criteria, or `>= 2` answer flips on a quiz.

  Implicit observations (quiz hesitation, clicks on misconception nodes, `>= 45s` on a hard page) are rate-limited per fingerprint (`180s`), per session (`90s`), and capped at 6 per session.
- **Typed, reversible UI agency** (`runtime/ui_action_bus.py`, `frontend/src/hooks/useUIActionBus.ts`). The agent drives the interface through 67 typed ops: 54 Tier-1 ops apply immediately with a 1-tap Undo (stack of 10), 13 Tier-2 ops wait for explicit confirmation (pending store bound to session, user, and action id, `300s` TTL), and 4 Tier-1 ops escalate to confirmation when they would overwrite live work. Multi-step guidance runs as a bounded loop `Observe -> UI_ACTION -> settled UI_ACTION_RESULT -> Continue` with $K_{\max} = 3$ hops, halted by repeated op signatures, lesson-start ops, or `HUMAN_BARGE_IN`, which fires only during a continuation and only on intent (chat typing, draft typing, manual tab switch, Undo, Stop), never on mouse movement or scrolling.
- **Anti-ghostwriting by construction.** Let $A_{\mathrm{agent}}$ be the actions available to the agent and $A_{\mathrm{edit}}$ the actions that write the learner's deliverable. Lemma enforces $A_{\mathrm{agent}} \cap A_{\mathrm{edit}} = \emptyset$ at three layers: 12 ghostwriting ops are rejected by the bus, fields like `draft_content`, `status`, and `passed` are stripped from Project Studio ops, and the Project Studio REST routes return `403` to tutor actors. The agent can only read the draft (`inspect_project_studio`). Rubric feedback counts only when a quote from the student's draft and a quote from the textbook both pass the evidence guard, with SymPy checks where math is involved and three levels of anti-spoiler hints.

### 5. One syllabus from many sources

- **Ingestion** (`database/document_router.py`, `application/ingestion_service.py`). PDFs are structured by Gemini into `Chapter > Section > Subsection`, then a deterministic `PageBoundsValidator` enforces $1 \le \text{start} \le \text{end} \le \text{total}$, monotonic starts, parent envelopment, and zero dropped pages. Sections are enriched in windows of at most 4 pages (KaTeX Markdown, figures cropped at 250 DPI, teaching beats, concept graph). Each section is stored once in Qdrant and indexed by bilingual HyDE questions (3 VI + 3 EN per section on the vision path) as child vectors pointing back to it (`paraphrase-multilingual-MiniLM-L12-v2`, 384-d). `.pptx`, `.docx` with OMML math, and legacy `.ppt` (pure-Python OLE2 parser) are supported.
- **Merging** (`application/syllabus_merger.py`). Slices from textbooks, slides, papers, and worksheets are typed as `skeleton`, `deep_theory`, or `practice`, scored pairwise (exact or acronym titles, title Jaccard, entity overlap, embedding cosine), and clustered by greedy union-find over descending scores. Two invariants hold: a cluster never contains two slices from the same file, and the **Sibling Contrast Guard** is re-checked across every member pair before a merge, so BFS never fuses with DFS and Ridge never fuses with Lasso. Clusters are ordered by Kahn's algorithm over cross-file `PREREQUISITE_OF` edges, without letting any edge reverse an author's own section order.
- **Pre-lesson gap check** (`RuntimeEngine.inspect_section_prerequisites`). Unlearned prerequisites are found by reverse traversal of `PREREQUISITE_OF` (depth 2), excluding concepts that belong to the section itself or first appear later in the syllabus, so the opening page is never blocked by a concept from the final chapter.

### 6. Local-first and quota-resilient

- **Key pool** (`orchestrator/key_pool.py`). Six providers (Gemini, OpenAI, Claude, DeepSeek, Groq, Ollama). Each call picks the key that is not at its window cap, has the fewest in-flight requests and the lowest 60-second load, then breaks ties round-robin. `401/403` marks a key invalid, daily or billing exhaustion quarantines it for an hour, `429` and `5xx` cool it down and fail over immediately when another key is ready. Streams only switch keys before the first token, so learners never see a reply restart mid-sentence. Image and PDF inputs fall back to a vision-capable provider (`gemini -> openai -> claude`).
- **No Docker required.** An embedded Qdrant (`data/qdrant_local`) and a JSON graph snapshot (`data/graph_local.json`) serve every read and write offline, are dual-written when remote Qdrant and Neo4j are reachable, and sync both ways on reconnect.

### 7. Research sandbox: Pre-Play Causal Memory & Learner World Models

`ppcm_research/` is an isolated, dependency-free research package (not imported by the app) that studies **Pre-Play Causal Memory (PPCM)** as an alternative to lossy context compaction and flat vector recall over long horizons ($T = 20 \dots 1000$). It pairs an append-only `EpisodicLog` with a `CausalStateGraph` (PyG tensor export) whose `AnalyticalCausalWorldModel` combines prerequisites with Noisy-AND and alternative explanations with Noisy-OR, and ranks episodes by $\mathrm{Score}(e_k \mid q_t) = \mathrm{Need}_t(V_k) \times \mathrm{Gain}(e_k)$. A formal Fano-bound argument and a Monte-Carlo check live in `ppcm_research/docs/` and `ppcm_research/experiments/`. `docs/world-model/` specifies the Graph-Grounded Learner World Model (G-LWM) that would replace today's rule-based gap ranking.

---

## Verification, Benchmarks & Further Reading

Backend unit suite (387 tests: evidence contract, AST sandbox, FSRS propagation, syllabus topology, proactive gate, UI action bus, call stack), offline and without API keys:

```bash
pytest tests/unit -q
```

Frontend lint, contract tests (75 tests in 23 suites), and production build:

```bash
cd frontend
npm run lint && node --experimental-strip-types --test tests/*.test.ts && npm run build
```

PPCM research tests and the Theorem 5.1 simulation:

```bash
python -m pytest ppcm_research/tests -q
python ppcm_research/experiments/verify_theorem_5_1.py
```

Browser E2E tiers (Playwright) live in `tests/e2e/` and need both servers running. Live backend and key-pool status: `GET http://localhost:8000/api/health`.

- [Vietnamese README](./docs/README.vi.md)
- [Base System Limitations & Solutions (A–Z)](./docs/base_limitations_and_solutions.md)
- [Project Handover & Architecture](./docs/HANDOVER.md)
- [UI & Design System Specification](./docs/DESIGN.md)
- [Data Ingestion, Chunking & Graph-RAG](./docs/kien-truc-data-ingestion-chunking-graphrag.md)
- [Proactive Agent & Mixed-Initiative UI Report](./docs/bao-cao-kien-truc-agent-llm-chu-dong-lemma.md)
- [Pre-Play Causal Memory Engine](./docs/preplay_causal_memory_engine.md)
- [PPCM Proposition 5.1: Formal Proof](./ppcm_research/docs/01_theorem_5_1_formal_proof.md)
- [Learner World Model R&D Roadmap](./docs/world-model/01_roadmap_v1_and_v2_pro_notes.md)
- [G-LWM v1 Specification](./docs/world-model/02_g_lwm_v1_specification.md)
