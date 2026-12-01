# Your-Learning — Quiet Monograph AI Tutor Studio

**English** | [Tiếng Việt](./docs/README.vi.md)

**Your-Learning** merges textbooks, slides, and worksheets (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`, `.txt`) into one unified course studio where an AI tutor teaches at your reading pace, builds live math sandboxes, grades red-pen scratchwork with SymPy, and schedules prerequisite-aware reviews.

![Your-Learning — Interactive Full-Screen Studio](./promo/your-learning-promo.gif)

---

## Highlights

- **Unified Course Syllabus:** Merges multiple course files into one deduplicated 3-tier outline with `250 DPI` extracted figures.
- **Reader-Paced Left↔Right Studio:** Streams concise theory beats on the left and reveals KaTeX steps, figures, plots, and trace tables on the board only when you advance.
- **250-DPI Magic Lens & Barge-In:** Crops any textbook region to ask a side question or pin it to the board, then resumes your exact lesson step.
- **Live Math Sandboxes:** Embeds interactive HTML5 parameter sandboxes directly inside the derivation board to test formulas visually.
- **Red-Pen Scratchpad & SymPy Grading:** Verifies your typed derivations and red-ink annotations step by step with exact symbolic math (`SymPy`).
- **Graph-FSRS & Isolated Profiles:** Maps mastered and weak concepts on a live Knowledge Graph, schedules prerequisite-aware reviews, and isolates progress per learner profile.
- **Multi-Key Pool, 5 Eye-Comfort Themes & Bilingual UI:** Rotates keys across Gemini, OpenAI, Claude, DeepSeek, Groq, and local Ollama, switches instantly between `EN` and `VI`, and includes 5 low-glare themes (Soft Mist, Sage Green, Warm Ivory, Slate Charcoal, Deep Dark).

---

## Quick Start

**Prerequisites:** `Python 3.11+`, `Node.js 20+` *(Docker is optional — local persistence works out of the box)*.

### 1. Configure `.env`

Create a `.env` file in the project root. Recommended (**Google Gemini**) for full multimodal PDF vision:

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=your_api_key_1,your_api_key_2

# Proactive per-key cap for Gemini Free Tier (set 0 for Paid Tier)
LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

> [!TIP]
> **Multiple API Keys & Live Key Pool:** Separate multiple keys with commas in `.env` (e.g. `GOOGLE_API_KEY=key_1,key_2,key_3`) or paste a list of keys directly in the app (**Profile menu → `AI & Keys`**). The runtime balances load across active keys, isolates `429` rate-limited keys without interrupting your lesson, dispatches document ingestion across keys in parallel, and lets you switch or split models across **Gemini**, **OpenAI**, **Claude**, **DeepSeek**, **Groq**, and **Ollama**.

Or run locally with **Ollama**:

```env
LLM_PROVIDER=ollama
LLM_MODEL_NAME=qwen2.5:7b
LLM_BASE_URL=http://localhost:11434/v1
```

### 2. Start Backend (`http://localhost:8000`)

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

### 3. Start Frontend (`http://localhost:5173`)

```bash
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser.

*(Optional)* Start **Qdrant** (`:6333`) and **Neo4j** (`:7474` / `:7687`) for container-backed graph and vector storage:
```bash
docker compose up -d
```

---

## Workflow

1. **Build a Course:** Create a Course Workspace in the Hub and upload one or more study files (`.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`, `.txt`) to generate a merged syllabus.
2. **Read & Step Through:** Click **`Teach Deep Dive`** (`Deep` or `Express`), read theory calmly on the left, then click **`Open Board Walkthrough`** to step through derivations and board checkpoints.
3. **Crop, Simulate & Write Scratchwork:** Open **`Text → Crop PDF`** to crop equations/diagrams via Magic Lens, launch **`Explore Simulation`** for interactive parameter slabs, or open **`+ My Pad → Pen → Grade Scratchpad`** for SymPy-backed red/green feedback.
4. **Track & Review:** Inspect concept mastery in **`Graph`** and clear spaced-repetition cards in **`Review → FSRS Review`**.

---

## Architecture & Project Layout

```mermaid
flowchart LR
    UI["Frontend (React 19 + Vite 8 :5173)"] <-->|"REST & WebSocket"| API["FastAPI Backend (:8000)"]
    API --> Facade["LearningApplication Facade"]
    Facade --> Ingest["DocumentRouter & SyllabusMerger"]
    Facade --> Runtime["Professor / Simulation / Critic Agents + SymPy"]
    Ingest --> Pool["Multi-Provider Key Pool & RPM Limiter"]
    Runtime --> Pool
    Facade --> Store["Dual-Mode Qdrant + Neo4j / Local Disk"]
```

```text
your-learning/
├── main.py                        # FastAPI server entrypoint (:8000)
├── api/                           # REST endpoints, WebSocket streaming & LLM key settings routes
├── application/                   # Application facade, progressive ingestion & syllabus merger
├── agents/                        # Professor, Simulation & Critic agents + Living Board DSL
├── runtime/                       # Multi-agent engine, call-stack, SymPy sandbox & sleep consolidator
├── orchestrator/                  # Multi-provider KeyPoolManager, rate limiter & vision service
├── database/                      # DocumentRouter, PageValidator, AssetStore, EntityResolver, Qdrant & Neo4j
├── core/                          # Settings container, schemas, i18n & Graph-FSRS scheduler
├── config/                        # Pydantic environment settings (.env)
├── frontend/                      # React 19 + TypeScript + Tailwind + KaTeX Studio (:5173)
├── docs/                          # Technical architecture, UI spec, World Model & Base Limits A-Z
├── promo/                         # GitHub demo GIF preview
└── tests/                         # Standalone unit & integration test suites
```

---

## Verification & Docs

- **Backend unit tests (runs without Docker or external API keys):**
  ```bash
  pytest tests/unit -q
  ```
- **Frontend lint & build:**
  ```bash
  cd frontend
  npm run lint && npm run build
  ```
- **Health & rate-limiter telemetry:** `GET http://localhost:8000/api/health`
- **Documentation:**
  - [Vietnamese README](./docs/README.vi.md)
  - [Base System Limitations & Solutions (A–Z)](./docs/base_limitations_and_solutions.md)
  - [Project Handover & Architecture](./docs/HANDOVER.md)
  - [UI & Design System Specification](./docs/DESIGN.md)
  - [Learner World Model R&D Roadmap](./docs/world-model/01_roadmap_v1_and_v2_pro_notes.md)
