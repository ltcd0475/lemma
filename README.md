# <img src="./frontend/public/lemma-icon.svg" width="36" height="36" align="absmiddle" alt="Lemma" /> Lemma

**English** | [Tiếng Việt](./docs/README.vi.md)

**Lemma** is an AI tutor platform that turns textbooks, research papers, and lecture slides into interactive, memory-tracked lessons.

Unlike standard AI chatbots that generate unverified walls of text, **Lemma** verifies math symbolically, prevents hallucinated learner profiles, and remembers what you actually understand across sessions.

![Lemma Interactive Classroom Demo](./promo/your-learning-promo.gif)

---

## Highlights

- Every lesson runs through a deep verification pass backed by symbolic math so answers stay accurate rather than guessed.
- You can interrupt the tutor mid-explanation for side questions without breaking the main derivation or losing your place.
- The tutor logs a mistake only when backed by direct evidence from your answers, scratchwork, or diagram clicks.
- Handwriting, formula edits, and screenshot crops from any document feed directly into step-by-step diagnosis.
- Your knowledge graph keeps easily confused concepts distinct and schedules reviews starting from weak foundations.
- Study insights consolidate in the background while you pause so upcoming chapters start ready to go.
- Multi-format study materials load together quickly with instant `EN | VI` switching, five calm visual themes, and multi-key API rotation.

---

## How Lemma Stands Apart

| Typical AI Chat & PDF Tools | Lemma |
| :--- | :--- |
| Predict text answers with unverified algebra and formulas | Run a deep verification loop with symbolic math checks |
| Lose lesson focus whenever you ask follow-up questions | Isolate side questions cleanly and return to your paused step |
| Guess user weak spots or forget progress after closing the tab | Store only evidence-backed mistakes in a persistent knowledge graph |
| Group opposing terms blindly when parsing multiple documents | Keep similar concepts separated with clear contrast relationships |
| Fail halfway through large PDFs on a single API quota | Rotate smoothly across multiple API keys and fallback vision models |

---

## Who It Is For

- University students learning math, computer science, physics, or engineering from slides and textbooks.
- Researchers and engineers unpacking dense papers who need verified step-by-step reasoning.
- Self-learners who want active checkpoints, ink feedback, and memory retention instead of passive reading.

---

## Quick Start

Lemma runs locally with `Python 3.11+` and `Node.js 20+` without requiring Docker.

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
> Add multiple comma-separated API keys in `.env` or paste a key list directly in **Profile → `AI & Keys`**. Lemma balances load across healthy keys, skips rate-limited keys automatically, and supports Gemini, OpenAI, Claude, DeepSeek, Groq, and local Ollama.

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
