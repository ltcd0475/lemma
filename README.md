# Your-Learning — Interactive AI Tutor & Unified Course Workspace

**English** | [Tiếng Việt](./docs/README.vi.md)

**Your-Learning** turns scattered study files (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`) into an interactive classroom where a personal tutor teaches you on a live board, grades your scratchwork, and tracks what you truly understand.

---

## Highlights

- Upload slides, textbooks, and exercises together to study one unified course syllabus without repeated topics.
- An AI tutor teaches step by step on a live chalkboard with formulas, book diagrams, and interactive simulations.
- Pause the lesson anytime to highlight a page or ask a side question, then resume right where you left off.
- Work out problems on your own math and handwriting scratchpad with step-by-step grading verified by exact math.
- The tutor spots when you are stuck, remembers past mistakes across days, and reviews weak foundations first.
- Switch instantly between English and Vietnamese while keeping your textbook's original outline and terms intact.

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
3. **Practice & Scratchpad Grading:** Solve interactive board checkpoints, tune **Simulations**, or open **`+ My Scratchpad`** to type LaTeX/hand-draw solutions for red/green AI grading.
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
