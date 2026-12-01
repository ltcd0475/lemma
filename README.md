# <img src="./frontend/public/lemma-icon.svg" width="36" height="36" align="absmiddle" alt="Lemma" /> Lemma

**English** | [Tiếng Việt](./docs/README.vi.md)

**Lemma** is an interactive AI classroom that turns textbooks, research papers, lecture slides, and problem sets into structured, step-by-step lessons.

Standard AI chats dump walls of text at once, lose your place when you ask a side question, and guess math steps without checking them. Lemma pairs a tutor on the left with a live chalkboard, your original PDF, interactive simulations, and a `SymPy`-verified scratchpad on the right. You control the pace of every explanation and every board step.

![Lemma Interactive Classroom Demo](./promo/your-learning-promo.gif)

---

## Highlights

- Upload `.pdf`, `.pptx`, `.ppt`, `.docx`, `.md`, and `.txt` files together to merge them into one clean, deduplicated course outline.
- Read short explanations on the left and click to reveal formulas, `250 DPI` book figures, plots, and trace tables on the board at your own speed.
- Crop any diagram or equation directly from the PDF to ask a side question, then return to the exact lesson step you paused.
- Drag sliders inside live HTML5 math sandboxes on the board to see how variables change equations and graphs in real time.
- Type math derivations and circle doubts in red ink on your scratchpad for line-by-line symbolic grading powered by `SymPy`.
- Track mastered topics and recurring mistakes on a live concept graph that schedules spaced reviews (`Graph-FSRS`) starting from weak prerequisites.
- Create separate learner profiles that share one course library while keeping progress, notes, and review queues independent.
- Study in English or Vietnamese across five low-glare themes (Soft Mist, Sage Green, Warm Ivory, Slate Charcoal, and Deep Dark).

---

## How Lemma Differs

| Standard AI Chat & PDF Tools | Lemma |
| :--- | :--- |
| Prints the entire answer in one long scroll | Teaches one step at a time and waits for you to open or advance the board |
| Reads one file per chat thread | Merges slides, textbooks, and worksheets into one unified course syllabus |
| Loses lesson flow when you ask a follow-up | Pauses the current step on a call stack and resumes cleanly afterward |
| Checks math using text prediction alone | Verifies each line of your scratchwork symbolically with `SymPy` |
| Forgets your weak spots across sessions | Logs misconceptions on a concept graph and schedules targeted reviews |

---

## Who Lemma Is For

- University students studying math, computer science, physics, engineering, or quantitative courses from lecture slides and problem sets.
- Engineers and researchers reading dense machine learning or scientific papers who want derivations unpacked step by step.
- Self-learners working through textbooks alone who want active checkpoints and exact feedback on their own scratchwork.

---

## Quick Start

Lemma runs on `Python 3.11+` and `Node.js 20+`. Local disk storage works out of the box without Docker.

### 1. Create `.env` in the project root

Use **Google Gemini** for full multimodal PDF vision across figures, formulas, and multi-column pages.

```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=your_api_key_1,your_api_key_2

LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```

> [!TIP]
> You can add multiple API keys to prevent rate-limit pauses and speed up document ingestion. Separate keys with commas in `.env` (`GOOGLE_API_KEY=key_1,key_2,key_3`) or paste multiple keys directly inside the app under **Profile → `AI & Keys`**. Lemma distributes requests across healthy keys, skips `429` rate-limited keys automatically, processes PDF pages in parallel, and supports switching models across Gemini, OpenAI, Claude, DeepSeek, Groq, and Ollama.

You can also run Lemma offline with **Ollama**.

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

Open `http://localhost:5173` in your browser.

If you want container-backed **Qdrant** (`:6333`) and **Neo4j** (`:7474` / `:7687`) storage, run `docker compose up -d`.

---

## How Studying Works

1. Create a course workspace in the Hub and upload your PDFs, slides, or worksheets.
2. Pick a section from the merged outline, click **`Teach Deep Dive`**, read the explanation on the left, and click **`Open Board Walkthrough`** to step through the derivation.
3. Open **`Text → Crop PDF`** to ask about a specific figure, click **`Explore Simulation`** to test parameters interactively, or open **`+ My Pad`** to write and grade your own math steps.
4. Open **`Graph`** to inspect concept mastery and use **`Review → FSRS Review`** to clear due cards.

---

## Architecture & Project Structure

```mermaid
flowchart LR
    UI["Frontend (React 19 + Vite 8 :5173)"] <-->|"REST & WebSocket"| API["FastAPI Backend (:8000)"]
    API --> Facade["LearningApplication Facade"]
    Facade --> Ingest["DocumentRouter & SyllabusMerger"]
    Facade --> Runtime["Professor, Simulation & Critic Agents + SymPy"]
    Ingest --> Pool["Multi-Provider Key Pool & RPM Limiter"]
    Runtime --> Pool
    Facade --> Store["Qdrant + Neo4j / Local Disk"]
```

```text
.
├── main.py                        # FastAPI server entrypoint (:8000)
├── api/                           # REST routes, WebSocket stream & live API key settings
├── application/                   # Application facade, progressive ingestion & syllabus merger
├── agents/                        # Professor, Simulation & Critic agents
├── runtime/                       # Multi-agent engine, lesson call stack, SymPy sandbox & consolidator
├── orchestrator/                  # Multi-provider key pool, rate limiter & multimodal vision
├── database/                      # Document parsers, 250-DPI asset store, Qdrant & Neo4j adapters
├── core/                          # Dependency container, schemas, i18n & Graph-FSRS scheduler
├── config/                        # Environment configuration (.env)
├── frontend/                      # React 19 + TypeScript + Tailwind + KaTeX UI (:5173)
├── docs/                          # Architecture notes, UI spec & World Model roadmap
├── promo/                         # Demo GIF for README
└── tests/                         # Unit & integration test suites
```

---

## Testing & Further Reading

Run the standalone backend unit test suite without Docker or external API keys.

```bash
pytest tests/unit -q
```

Lint and build the frontend production bundle.

```bash
cd frontend
npm run lint && npm run build
```

Check live backend and key-pool health at `GET http://localhost:8000/api/health`.

- [Vietnamese README](./docs/README.vi.md)
- [Base System Limitations & Solutions (A–Z)](./docs/base_limitations_and_solutions.md)
- [Project Handover & Architecture](./docs/HANDOVER.md)
- [UI & Design System Specification](./docs/DESIGN.md)
- [Learner World Model R&D Roadmap](./docs/world-model/01_roadmap_v1_and_v2_pro_notes.md)
