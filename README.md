# Your-Learning — Interactive AI Tutor & Unified Course Workspace

**English** | [Tiếng Việt](./docs/README.vi.md)

**Your-Learning** turns scattered textbooks, lecture slides, and problem sets (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`) into one interactive classroom. Instead of passively chatting with a document, you learn step by step on a live chalkboard, practice on your own scratchpad, explore interactive simulations, and build lasting mastery.

---

## Highlights

- **Turns multiple messy files into one clean course:** Drop slides, textbooks, and exercises together to get one logical study path with zero repeated topics.
- **Teaches on a live chalkboard, not a chat dump:** Explanations unfold step by step alongside formulas, textbook diagrams, and interactive simulations on the board.
- **Lets you ask side questions without losing your place:** Interrupt mid-lesson to explore any tangent or forgotten basic, then resume at the exact step you paused.
- **Checks your scratchwork with real math, not guesswork:** Write or sketch solutions on your own scratchpad for step-by-step grading verified by an exact math engine.
- **Unpacks any page region with one drag:** Highlight text or crop any diagram in the reader to get a step breakdown, a worked example, or a live simulation.
- **Remembers what confused you and repairs foundations first:** Tracks your mistakes across days and schedules reviews around the exact concepts holding you back.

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

1. **Create a Course & Upload Files:** From the Hub, create a Course and drop in one or more files (`.pdf`, `.pptx`, `.docx`, `.md`) — they merge automatically into one unified syllabus with extracted figures.
2. **Learn on the Living Board:** Pick **Deep** or **Express** pacing, follow step-synced **Board** explanations, highlight or crop anything in the **Textbook** reader for instant help, or click **Hold on** anytime to branch off and come back later.
3. **Practice & Get Graded:** Fill in interactive board checkpoints, tune live **Simulations**, or open **`+ My Scratchpad`** to write or draw your solution for red/green AI grading.
4. **Track Mastery & Review:** Check the **Graph** tab to see mastered vs. shaky concepts and review daily due flashcards prioritized around your gaps.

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
