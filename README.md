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
- Runs a deep post-teaching verification pass with symbolic math to keep every derivation accurate.
- Builds interactive simulations directly on the board for abstract formulas, systems, and algorithms.
- Lets you crop any diagram or equation for side questions while keeping your main derivation intact.
- Merges textbooks, papers, and slides into one roadmap and schedules reviews starting from your weakest foundations.

---

## How Lemma Stands Apart

| Typical AI Chatbots & PDF Tools | 1-on-1 Tutoring in Lemma |
| :--- | :--- |
| Dump full solutions that create an illusion of understanding | Guide step by step and pause for active reasoning |
| Sit idle waiting for prompts while you are stuck | Proactively spot struggle and patch missing prerequisites |
| Guess algebra steps or check only final answers | Verify math symbolically and flag exact scratchwork slips |
| Lose the main lesson thread whenever you ask side questions | Isolate side tangents cleanly and return to your paused step |
| Forget your actual weak spots once the chat tab closes | Track verified mistakes and schedule foundation-first reviews |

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
flowchart LR
    UI["Frontend Studio (:5173)"] <-->|"REST & WebSocket"| API["FastAPI Backend (:8000)"]
    API --> Facade["Application Facade"]
    Facade --> Ingest["Multi-Format Ingestion & Syllabus Builder"]
    Facade --> Agents["Tutor, Verifier & Simulation Agents"]
    Agents --> Memory["Evidence Guard & Graph-FSRS Memory"]
    Ingest & Agents --> Pool["Multi-Provider API Key Pool"]
    Facade --> Store["Qdrant + Neo4j / Local Disk"]
```

```text
.
├── main.py                        # FastAPI server entrypoint (:8000)
├── api/                           # REST endpoints, WebSocket streaming & API key routes
├── application/                   # Course facade, ingestion & syllabus builder
├── agents/                        # Tutor, simulation, verification & assessment agents
├── runtime/                       # Teaching state engine, math sandbox & background consolidator
├── orchestrator/                  # Multi-key pool, rate limiter & vision routing
├── database/                      # Document parsers, visual assets, Qdrant & Neo4j storage
├── core/                          # Evidence contracts, FSRS scheduler & bilingual utilities
├── config/                        # Environment settings (.env)
├── frontend/                      # React + TypeScript + KaTeX workspace (:5173)
├── docs/                          # Technical architecture notes & guides
├── promo/                         # Demo GIF for README
└── tests/                         # Standalone backend test suites
```

---

## Testing & Further Reading

Run backend unit tests cleanly without Docker or external API keys.

```bash
pytest tests/unit -q
```

Run frontend linting and production build verification.

```bash
cd frontend
npm run lint && npm run build
```

Check backend status and key-pool metrics at `GET http://localhost:8000/api/health`.

- [Vietnamese README](./docs/README.vi.md)
- [Base System Limitations & Solutions (A–Z)](./docs/base_limitations_and_solutions.md)
- [Project Handover & Architecture](./docs/HANDOVER.md)
- [UI & Design System Specification](./docs/DESIGN.md)
- [Learner World Model R&D Roadmap](./docs/world-model/01_roadmap_v1_and_v2_pro_notes.md)
