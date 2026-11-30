# Your-Learning — Cognitive AI Tutor & Unified Course Workspace

**English** | [Tiếng Việt](./docs/README.vi.md)

**Your-Learning** is an AI-native cognitive tutoring studio powered by a **Unified Tri-Graph**, a **4-Tier Call-Stack Runtime**, **Symbolic `SymPy` ReAct Verification**, and **Topology-Aware Graph-FSRS**. It turns scattered slides, textbooks, and problem sets into a living 5-way classroom where the tutor remembers exact misconceptions, writes alongside you on a synced chalkboard, and adapts in real time.

---

## Highlights

- **Unified Cognitive Tri-Graph & Literal-Evidence Memory Guard:** Fuses a 7-relation Pedagogical DAG (with `VERSUS` sibling-contrast guards that never collapse rivals like `L1` vs `L2`), stateful lesson sessions, and a misconception ledger strictly gated by verbatim student-quote verification (`verify_literal_evidence` — zero hallucinated learner profiles).
- **Topological Multi-Source Syllabus Synthesis:** Drop slides, textbooks, and problem sets into one Course Workspace — hybrid semantic + entity clustering merges overlapping topics into a single canonical unit, guards against sibling false-merges, and orders the curriculum topologically along `PREREQUISITE_OF` edges.
- **4-Tier Cognitive Call-Stack (`PUSH/POP`) & Zero-LLM Scope Escalation:** Replaces flat chat threads with program-like execution frames (`Global Hub → Course Trunk → Section → Side Branch`) suspended in Neo4j (`0` idle RAM), paired with `5ms` vector probes + `[[ESCALATE_GLOBAL]]` sentinels so tangents never derail the active lecture cursor.
- **5-Way Synchronized Omni-Classroom & `SymPy` ReAct Verification:** Couples Socratic dialogue, step-synced `[[BOARD]]` chalkboard DSL, cue-masked visual exercises, closed-loop HTML5 parameter labs, and red/green grading on the student's **Personal Scratchpad** verified through an AST-whitelisted `SymPy`/`NumPy` symbolic sandbox.
- **Proactive Ambient Co-Pilot & Sleep-Time Compute:** Watches scratchpad ink/LaTeX (`10s`) and struggle signals (`35s` / repeated errors) to auto-branch into prerequisite remediation or counterexample labs, while idle-time background compute consolidates learner profiles and pre-builds `0ms` **Anticipatory Bridge Notes** for the next section.
- **Topology-Aware `Graph-FSRS` Spaced Repetition:** Extends FSRS beyond isolated flashcards by coupling memory retrievability to the Knowledge DAG — propagating `0.35x` review urgency across `PREREQUISITE_OF` ancestors and prioritizing active `:HAS_MISCONCEPTION` nodes before downstream topics decay.

---

## Quick Start (3 Steps)

**Prerequisites:** `Python 3.11+`, `Node.js 20+` *(Docker is optional — local disk persistence works automatically)*.

### 1. Create a `.env` file in the project root

Recommended (**Google Gemini**) for full multimodal PDF vision (diagrams, formulas, multi-column layouts):

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-2.5-flash
GOOGLE_API_KEY=your_google_api_key_here

# Proactive rate cap for Gemini Free Tier (set 0 for Paid Tier)
LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

Or run locally with **Ollama** (or **Groq** / **OpenAI**):

```env
LLM_PROVIDER=ollama
LLM_MODEL_NAME=qwen2.5:7b
LLM_BASE_URL=http://localhost:11434/v1
```

### 2. Start the Backend (`http://localhost:8000`)

**Windows PowerShell:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

### 3. Start the Frontend (`http://localhost:5173`)

```bash
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser to start studying.

*(Optional)* Start Qdrant (`:6333`) and Neo4j (`:7474` / `:7687`) via Docker for bidirectional sync with local storage:
```bash
docker compose up -d
```

---

## How to Use

1. **Create a Course & Upload Files:** From the Hub, create a Course Workspace and upload one or multiple files (`.pdf`, `.pptx`, `.docx`, `.md`). They automatically merge into one unified syllabus with `250 DPI` visual assets.
2. **Learn on the Living Board:** Pick **Deep** or **Express** pacing, follow step-synced **Board** explanations, open the **Textbook** pane to highlight/crop via **Magic Lens**, or click **Hold on** anytime for side clarifications without breaking the main lesson.
3. **Practice & Scratchpad Grading:** Solve inline `fill_blank` checkpoints, tune interactive **Simulations**, or open **`+ My Scratchpad`** to type LaTeX/hand-draw solutions for red/green AI grading.
4. **Track Mastery & Review:** Check the **Graph** tab to inspect mastered vs. misconception concepts and clear due cards in **Review** (Graph-FSRS).

---

## Architecture & Project Structure

```mermaid
flowchart LR
    UI["Frontend (React 19 + Vite 8 :5173)"] <-->|"REST & WebSocket"| API["FastAPI Backend (:8000)"]
    API --> Facade["LearningApplication Facade"]
    Facade --> Ingest["DocumentRouter & SyllabusMerger"]
    Facade --> Runtime["Multi-Agent Runtime + SymPy Sandbox"]
    Ingest --> Limiter["Global RPM Limiter & Smart Retry"]
    Runtime --> Limiter
    Facade --> Store["Dual-Mode Qdrant + Neo4j / Local Disk"]
```

```text
your-learning/
├── main.py                        # FastAPI server entrypoint (:8000)
├── api/                           # REST endpoints & WebSocket streaming
├── application/                   # Application facade, progressive ingestion & syllabus merger
├── agents/                        # ProfessorAgent (Socratic teaching & Living Board DSL)
├── runtime/                       # Multi-agent engine, call-stack, SymPy sandbox & sleep consolidator
├── orchestrator/                  # LLMFactory, multimodal vision service & global RPM rate limiter
├── database/                      # DocumentRouter, PageValidator, AssetStore, EntityResolver, Qdrant & Neo4j
├── core/                          # Settings container, schemas, i18n & Graph-FSRS scheduler
├── config/                        # Pydantic environment settings (.env)
├── frontend/                      # React 19 + TypeScript + Tailwind + KaTeX UI (:5173)
├── docs/                          # Technical architecture, UI spec, World Model R&D & base limits A-Z
└── tests/                         # Unit & integration test suites
```

---

## Testing & Documentation

- **Backend unit tests (runs standalone without Docker or API keys):**
  ```bash
  pytest tests/unit -q
  ```
- **Frontend lint & build:**
  ```bash
  cd frontend
  npm run lint && npm run build
  ```
- **System health & rate-limiter telemetry:** `GET http://localhost:8000/api/health`
- **Further reading:**
  - [Base System Limitations & Solutions (A–Z)](./docs/base_limitations_and_solutions.md)
  - [Vietnamese README](./docs/README.vi.md)
  - [Project Handover & Architecture](./docs/HANDOVER.md)
  - [UI & Design System Specification](./docs/DESIGN.md)
  - [Learner World Model R&D Roadmap](./docs/world-model/01_roadmap_v1_and_v2_pro_notes.md)
