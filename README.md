# Your-Learning — Interactive AI Tutor & Unified Course Workspace

**English** | [Tiếng Việt](./docs/README.vi.md)

**Your-Learning** transforms scattered study materials (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`) into unified **Course Workspaces**. It combines a **Socratic Multi-Agent Professor**, **Line-Synced Living Chalkboard**, **Personal Scratchpad**, **Interactive HTML5 Simulations**, **Neo4j Knowledge Graph**, and **Graph-FSRS** spaced repetition to help you learn deeply and retain concepts long-term.

---

## Highlights

- **Multimodal Ingestion (`~5s` Instant-Start):** Parses `.pdf`, `.pptx`, `.ppt`, `.docx`, and `.md` with KaTeX formulas, tables, and `250 DPI` cropped figures.
- **Unified Multi-File Course Workspace:** Merges slides, textbooks, and exercises into one deduplicated syllabus ordered by prerequisites (`PREREQUISITE_OF`) and contrast guards (`VERSUS`).
- **4-Tier Learning Stack & `AUTO_QA`:** Navigates smoothly across `Global Hub → Course Trunk → Section Pop → Side Scratch` via Neo4j `PUSH/POP` call-stack without losing lesson flow.
- **5-Way Interactive Classroom & `SymPy` Verification:** Line-synced `[[BOARD]]` chalkboard, PDF **Magic Lens**, HTML5 simulations, and **Personal Scratchpad** graded via an AST-safe `SymPy`/`NumPy` sandbox.
- **Instant `VI | EN` Bilingual & Graph-FSRS:** `0ms` UI/graph language toggle, verbatim source TOC preservation, and prerequisite-aware spaced repetition.
- **Zero-Docker Local Mode & Quota-Safe API Layer:** Runs out-of-the-box on local disk (`data/`) with a global sliding-window RPM rate limiter and smart `429`/`503` retry.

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
