# PROJECT HANDOVER & ARCHITECTURAL BLUEPRINT
**Lemma: AI-Native 1-on-1 Tutor for Your Study Materials** (repository `your-learning`, formerly Omni-Tutor)

---

## 0. Current State (Code-Verified)

| Area | Ground truth in code |
| :--- | :--- |
| **Backend** | Python FastAPI (`main.py` runs `uvicorn api.app:app` on `:8000`), 7 routers in `api/routes/`: `health`, `llm_settings`, `documents`, `chat`, `users`, `project_studio`, `ws` |
| **Frontend** | React 19 + TypeScript + Vite 8 + Tailwind + KaTeX (`frontend/`, `:5173`) |
| **LLM defaults** | `config/settings.py`: `llm_provider="ollama"`, `llm_model_name="qwen2.5:7b"`. Runtime calls go through `KeyPoolManager` / `RotatingLLMProxy` (`orchestrator/key_pool.py`), which also loads `data/llm_settings.json` |
| **Providers** | 6: `gemini` (default model `gemini-4-hydrogen`), `openai`, `claude`, `deepseek`, `groq`, `ollama`; vision fallback order `gemini -> openai -> claude` |
| **Embeddings** | `fastembed` `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, 384-d cosine (`database/structural_db.py`) |
| **Storage** | Qdrant (`math_curriculum_v4` section anchors, `math_curriculum_v4_questions` HyDE questions, `user_memory_v1` episodic memory) + Neo4j. Without Docker: embedded Qdrant at `data/qdrant_local` and graph snapshot `data/graph_local.json`, dual-written and synced both ways when servers return |
| **Agents** | `ProfessorAgent` (lessons, side frames), `CriticAgent` (after each main lesson beat, `critic_enabled=True`), `SimulationAgent`, `QuizAgent`, `GraderAgent` (deterministic MCQ scoring), `GraphAgent` + `MemoryAgent` (parallel prefetch), `SupervisorAgent` (pure-Python mode tagger), plus `SupportAgent` in `runtime/engine.py` for standalone and course-level Q&A |
| **ReAct tools** | 4, max 3 steps per turn: `verify_math`, `diagnose_gap`, `lookup_section`, `inspect_project_studio` (read-only) |
| **Board DSL** | 17 `BoardOpType`s across `teacher`, `side`, `student` sheets |
| **UI Action Bus** | 67 typed ops: 54 Tier-1 `auto_undo`, 13 Tier-2 `confirm_required`, 4 Tier-1 ops dynamically escalated on overwrite; closed loop capped at `max_hops = 3`; 12 ghostwriting ops rejected |
| **Proactive gate** | `evaluate_proactive_gate` (`runtime/telemetry_observer.py`): `FLOW_PROTECTED`, `COLD_START_STALL` (`12s`), `WHEEL_SPINNING`; zero LLM tokens |
| **Memory** | FSRS-4.5 (19 weights, $R = (1 + t/(9S))^{-1}$) with `0.35` implicit credit to 1-hop prerequisites; Literal Evidence Guard on every misconception write |
| **Tests** | 387 backend unit tests (`pytest tests/unit`), 75 frontend tests in 23 suites (`frontend/tests`), E2E tiers 1-5 in `tests/e2e` (Playwright for browser tiers), 6 PPCM research tests (`ppcm_research/tests`) |

---

## 1. Executive Summary & Project Vision

**Lemma** is an AI-native personalized tutor. It turns heterogeneous learning materials (lecture slides, research papers, textbooks, Word documents, Markdown) into a pedagogical knowledge graph (Neo4j) and a dense vector index (Qdrant), then teaches step by step on a live chalkboard through a multi-agent runtime that verifies math symbolically, gates learner memory on literal evidence, and keeps learner authorship intact in Project Studio.
### Key Milestones Achieved

*Chronological changelog. Counts and defaults inside each item reflect the codebase at that phase; Section 0 and Section 6 hold the current, code-verified numbers.*

1. **Lean Architecture Standardized (M-YAGNI)**: Removed legacy Streamlit code (`main_streamlit_backup.py`, `core/data_ingestion.py`), dead wrappers (`runtime/blackboard.py`, `_OrchestratorCompat`), unused schema/config fields, `dependency-injector`, and 5 pass-through services; flattened use-case orchestration directly into `application/facade.py` (`LearningApplication`) and pure-Python `core/container.py`.
2. **Modern Full-Stack Transition**: Replaced legacy Streamlit `main.py` with a clean FastAPI entrypoint (`main.py` -> `api/app.py`) paired with the **React (Vite + TypeScript + Tailwind CSS) Frontend (`frontend/`)**.
3. **Multimodal Document Router & Ingestion Engine**: Eliminated brittle regex overfitting with native **Gemini Multimodal Vision** (`google.genai`), deterministic **Page Bounds Validation**, and type-specific routing (`PAPER`, `BOOK`, `SLIDE`), without duplicate API-layer conversion.
4. **Anchor Entity Resolution & Graph Deduplication**: Implemented vector pre-filtering and divide-and-conquer batch resolution in `database/entity_resolver.py`, deduplicated visual graph Cypher queries in `database/semantic_dag.py`, and fixed `ComposerAgent` to filter orchestration traces (`supervisor`, `planner`).
5. **Zero-Regression Test Suite**: Consolidated suite of **117 automated unit tests (100% passing in offline/mocked CI run)** covering Phase 7 3-Tier Course Engine & Instant-Start Progressive Ingestion, Phase 6 Unified Chalkboard Pinning & Reference Reader, Phase 5 Live Chalkboard Scratchpad & Streaming, 1-Pass Multimodal Visual Ingestion, `AssetStore`, `SimulationAgent`, Graph-Native & Visual Socratic Checkpoints on Neo4j, the 3-mode Critic, HITL prerequisite sync, REST endpoints, and WebSocket flows.
6. **Graph-Native Socratic Checkpoints on Neo4j (Unified Tri-Graph)**: Replaced heavy external orchestrators/SQLite checkpointers with Neo4j-native stateful suspension (`(:User)-[:ACTIVE_SESSION]->(:LessonSession)-[:PAUSED_AT]->(:Concept)`) and live misconception tracking (`(:User)-[:HAS_MISCONCEPTION]->(:Concept)`). Zero RAM is held while paused across browser reloads or server restarts.
7. **Living Visual Tutor & Generative `SimulationAgent` (Phase 4)**: Upgraded ingestion with `AssetStore` (`storage/assets/` served at `/api/assets`), fixed Qdrant `parent_id` sub-chunk overwrite via `_consolidate_sections`, extracted Office tables/GroupShapes/`<m:oMath>`/images + 250-DPI PDF figures & `[ymin, xmin, ymax, xmax]` hotspots in 1-pass Gemini vision calls (retaining safe Markdown + `LocalFastEmbedder` vector indexing), and added `SimulationAgent` + `SimulationSandbox.tsx` (`POST /api/documents/{file_name}/simulation` and closed-loop `WIDGET_CHANGE` telemetry).
8. **Omni-Board & Live Chalkboard Scratchpad Tutor (Phase 5)**: Flipped layout to **Left `38%` Socratic Voice Stream — Right `62%` AI-Directed Full-Screen Omni-Board**, added real `katex` rendering (`KatexMath.tsx`), `StreamingBeatExtractor` (`[[BOARD:{...}]]` DSL with `token_delta` + `board_action` live streaming), `"✋ Khoan đã Thầy!"` (`INTERRUPT_LESSON`) Neo4j pause/resume, Co-Solving `fill_blank` chalkboard checkpoints, click-element intermediate derivation unfolding (`SupportAgent`), Time-Travel `board_snapshot` playback, and Markdown Study Sheet export (`.md`).
9. **Unified Chalkboard Pinning & Student Reference Reader (Phase 6)**: Extended the Board DSL with `pin_excerpt` and `pin_figure` (`12` ops) so AI `[[VISUAL]]` spotlights/arrows and Socratic visual checkpoints fold directly onto `ChalkboardScratchpad.tsx` (zero forced tab switching); simplified `MainCanvas.tsx` to 4 core surfaces (`Bảng Nháp | Mô Phỏng | Đồ Thị Neo4j | Kiểm Tra`) + independent `StudentReferenceReader.tsx` (`📖 Giáo Trình`, 24% or `54px`-collapsed Tutor column when open) supporting independent PDF/Markdown browsing, PDF rectangular crop-to-ask, Markdown highlight-to-ask, and 1-click source-jump (`📍 Về chỗ Thầy` / `📄 Trang X ↗`).
10. **Living 3-Tier Course Engine & Instant-Start Progressive Ingestion (Phase 7)**: Preserved 3-level hierarchy (`Chapter > Section > Subsection`) with `Section` as canonical Qdrant unit + `subsections_json` slices; adaptive `<= 4-page` window slicing & stitching (`_build_section_windows`, `_stitch_window_extractions`, `_attach_subsection_markdown`); ~5s Instant-Start skeleton ingestion (`ingest_fast_start`, `async_mode=true`) with background priority queue (`POST /api/documents/{file_name}/prioritize`, WS `PRIORITIZE_SECTION`, WS `INGESTION_PROGRESS`), `0ms` per-section entity resolution + chapter-batched `flush_chapter_deferred`; multi-stage **Subsection Relay Teaching** preserving prior chalkboard sheets via `initial_board_state`; and `CourseOutlinePopover.tsx` + Subsection Stage Bar UI.
11. **Cognitive Tutor v2.0 & Cross-Day Chat Restoration (Phase 8 / 8.5)**: Unified `ProfessorAgent` with Call-Stack (`PUSH/POP`) branching & auto-compaction, Sleep-Time background consolidation (`runtime/sleep_consolidator.py`), Sibling Contrast Guard (`VERSUS` edges) & Bilingual Node Inspector (`display_label`), plus cross-day chat/lecture history persistence & restoration via `GET /api/chat/history`.
12. **Cognitive Tutor v2.1 Upgrade (Phase 9)**: Added durable dual-write & bidirectional auto-sync local persistence (`data/graph_local.json` + `data/qdrant_local`) for zero-loss offline study without Docker, Neo4j batch `UNWIND` prerequisite resolution, unified WebSocket `CHAT_STREAM` Q&A streaming with non-blocking background memory persistence, Vite 8 Rolldown bundle code-splitting (`< 500 kB` per chunk), 1-click Multi-Learner Profiles (`/api/users`) + Scoped Clear Section Chat (`DELETE /api/chat/history`), and **Graph-FSRS** spaced repetition (`core/fsrs_scheduler.py`, `/api/fsrs/*`, `0.35x` 1-hop `PREREQUISITE_OF` propagation, misconception-first `Ôn Tập FSRS` flashcard deck).
13. **Cognitive Tutor v2.2 Upgrade (Phase 10)**: Eliminated manual `Toàn tài liệu / Mục đang học` toggling in favor of 3-tier `AUTO_QA` escalation (`section -> document -> library`) powered by zero-LLM `5ms` Qdrant vector probes (`probe_candidate_sections`) and streaming `[[ESCALATE_GLOBAL]]` sentinels + Call-Stack Frame 1 protection; replaced the bulky top nudge card with `0ms` 4-state Vietnamese Contextual Tutor Chips right above `#tutor-chat-input`; added natural Vietnamese HyDE prompts and `threading.RLock()` thread-safe container initialization (`core/container.py`, `api/dependencies.py`).
14. **Cognitive Tutor v2.3 Upgrade — Living Line-by-Line Chalkboard & Interactive Board Exercises (Phase 11)**: Synchronized Left Chat dialogue and Right Chalkboard (`core/schemas.py`, `runtime/protocols.py`, `agents/professor_agent.py`, `runtime/engine.py`, `ChalkboardScratchpad.tsx`, `TutorCompanion.tsx`, `App.tsx`) with `step_no` numbering, automatic trailing-prose-to-`narration` pairing (`Lời giảng của Thầy` well directly under each formula/excerpt/table line), live active-line spotlight + auto-scroll, bidirectional clickable `Bước N` chat anchor pills, mandatory `fill_blank` interactive board exercises for drill requests (`has_exercise_intent()` + fallback safety net), KaTeX choice pills (`renderMathOrText`), and dual-mode solving (clicking/submitting on the Right Board OR replying in Left Chat with immediate step-by-step grading derivations inserted below).
15. **Cognitive Tutor v2.4 Upgrade — Live UX Fixes & Student Personal Scratchpad (`Nháp của em`) (Phase 12)**: Fixed bare LaTeX wrapping in prose/narrations (`wrap_bare_latex_in_prose` + `autoWrapBareLatex` coalescing), replaced stripped `[[BOARD:...]]` colons with inline clickable `[↗ Bước N]` step chips (`[↗ #id](board:id)`), added `_prepare_auto_topic_sheet` so exercises and remediation open clean new sheets instead of piling onto `Tờ 1`, localized Quiz/FSRS remediation prompts with Neo4j `display_label`s (`resolveNodeLabel`), and launched **Student Personal Scratchpad (`Nháp của em`)** with `+ Nháp của em` sheets, direct KaTeX/note line composer, persistent per-sheet freehand ink + stroke eraser, and `Nhờ Thầy chấm nháp` feedback.
16. **Cognitive Tutor v3.0 Upgrade — Omni-Interaction 5-Way Classroom & Quiet Luxury Studio (Phase 13)**: Elevated 5-way classroom synergy across `Gia sư ↔ Bảng ↔ Giáo trình ↔ Mô phỏng ↔ Học viên` with **Lab-on-Board** (`pin_simulation`, Light Studio `#F8FAFC`/`#FFFFFF` canvas, bidirectional `OMNI_SET_PARAMS` `[Xem Thầy kéo mẫu]`, Discovery Mission `[Ghi vào bảng]` -> `trace_step`), live **Textbook Spotlight** sync + 3-action **Magic Lens** (`Tách bước · Mô phỏng · Ví dụ nhỏ`) in `StudentReferenceReader.tsx`, `↓ ... · Tại sao?` step bridges, optional `vi-VN` Web Speech narration, Red/Green Chalk grading on `Nháp của em` (including `[Phản ví dụ Mô phỏng]` on `struck_out` items), `0ms` Cold-Open Intuition Stage, and full Quiet Luxury Studio decluttering (`h-14` header + single System Pulse popover, `1px` edge-to-edge hairline panes, 3 primary surface tabs `Bảng · Bản đồ · Ôn tập`, and zero `impeccable detect` findings).
17. **Cognitive Tutor v3.1 Upgrade — Adaptive Syllabus Beats, Dual-Depth Teaching & Continuous 3-Tier Course Call-Stack (Phase 14)**: Replaced verbose `teaching_roadmap` verbatim duplication and retired redundant `curriculum_group` Qdrant vectors in favor of **Stitch-Then-Segment Adaptive `TeachingBeat`s** (`plan_section_beats`, `slice_section_into_beats`, LaTeX/code-safe `fallback_slice_markdown_beats`); introduced **Dual-Depth Pacing (`Chuyên sâu` vs `Cấp tốc`)** with multi-beat Socratic checkpoints, `12,000`/`10,000`-char rigor prompts, and 1-sheet synthesis; and unified **Continuous 3-Tier Course Call-Stack (`Frame 0 Course Trunk ↔ Frame 1 Section Pop ↔ Frame 2 Side Clarification`)** with zero-classifier 2-layer `[[ESCALATE_GLOBAL]]` upward delegation to `Frame 0`, inline collapsible Milestone Capsules (`Đã chốt mục`), parked section resumption, and 1-click cross-chapter rollover (`161` passing unit tests).
18. **Phase 15 (`v1.0-A`) — True Streaming ReAct Agent & Event-Driven Ambient Co-Pilot**: Added AST-whitelisted `SymPy` (`1.14.0`) + `NumPy` sandbox (`runtime/react_tools.py`), inline 3-step `[[TOOL_CALL:{...}]]` loop in `ProfessorAgent` & `SupportAgent`, opt-outable `10s` silent scratchpad watcher (`AMBIENT_BOARD_FEEDBACK`), `2`-error / `35s` struggle auto-remediation (`diagnose_gap` + `skipped_prerequisites` -> `Frame 2` side pop), and `2s` / `45s` settled simulation coaching.
19. **Phase 16 (`v1.0-B`) — Full Bilingual Architecture (`VI | EN`)**: Added unified Quiet Luxury **`VI | EN`** header switcher (`#lang-toggle-vi`, `#lang-toggle-en`, persisted per profile via `PATCH /api/users/{user_id}/language` + `localStorage`), cross-language single-turn Q&A override with greeting guard (`hello`/`hi`/`ok` anchored to `"vi"`), ingest-once `title_en` + `3 VI + 3 EN` HyDE pairs (`0` extra LLM calls + `_ARCHETYPE_EN_TITLES` legacy fallback), and instant `0ms` UI/Graph (`canonical_name` vs `display_label`)/FSRS/Cold-Open/STT-TTS switching across all 19 frontend modules while keeping original textbook TOC verbatim.
20. **Lemma Rebrand, Multi-File Course Workspaces & Multi-Provider KeyPool**: Renamed the product to Lemma (`LemmaAvatar.tsx`), introduced Course Workspaces with a Unified Course Syllabus (`application/syllabus_merger.py`: cross-file alignment by exact/acronym titles, entity overlap, and 384-d embeddings, Sibling Contrast Guard, greedy union-find clustering that never merges two slices from the same file, `skeleton -> deep_theory -> practice` role ordering, Kahn topological sort on `PREREQUISITE_OF`), the 6-provider `KeyPoolManager` with per-key sliding-window RPM, key quarantine, and vision fallback (`orchestrator/key_pool.py`, `/api/settings/llm`), and 5 studio themes (`swiss`, `sage`, `ivory`, `slate`, `dark`).
21. **Stage 1: Workspace Telemetry & 2-Tier UI Action Bus**: `WorkspaceTelemetrySnapshot` (nested `reader`, `board`, `graph`, `quiz`, `simulation`, `lesson`, `project_studio`), `TelemetryObserver` implicit signals (quiz hesitation, misconception node click, difficult page dwell `>= 45s`), and the 67-op typed `UIAction` bus with 1-tap Undo (`UIActionUndoBar.tsx`), Tier-2 confirmations (`UIActionConfirmModal.tsx`, `PendingUIActionStore` TTL `300s`), and dynamic overwrite escalation (`runtime/ui_action_bus.py`, `frontend/src/hooks/useUIActionBus.ts`).
22. **Stage 2: Discipline Profiling, Lossless Mode Switch & Project Onboarding**: `DisciplineProfiler` (`application/discipline_profiler.py`), `ModeSwitchService` for lossless Deep/Express switching (`application/mode_switch_service.py`), and course project topic selection (`CourseProjectPanel.tsx`, `/api/courses/{course_id}/project/*`).
23. **Stage 3: Project Studio & Closed-Loop Proactive Engine**: Chapter-linked milestones, pinned building blocks, dual-quote rubric critique checked by `EvidenceGuard` and SymPy, anti-spoiler ZPD hints (`application/project_studio_service.py`, `ProjectStudioPanel.tsx`, `/api/project-studio/*`), structural anti-ghostwriting (bus rejection plus HTTP `403` for tutor actors), the 0-token proactive gate with priority-ranked cold-start nudges on Lobby and Course Trunk, and bounded `UI_ACTION -> UI_ACTION_RESULT -> continuation` loops with `HUMAN_BARGE_IN`.

---

## 2. High-Level System Architecture

```mermaid
flowchart TD
    subgraph Client["Client (React + Vite :5173)"]
        UI["Hub, Board, Graph, Review, Project Studio, Reader"]
        WSClient["WebSocket client: telemetry, lesson streams, UI actions"]
    end

    subgraph API["FastAPI (:8000)"]
        REST["/api/courses, /api/documents, /api/ingest, /api/chat, /api/users, /api/fsrs, /api/project-studio, /api/settings/llm, /api/health"]
        WSEP["WS /api/ws/session/{session_id}"]
    end

    subgraph App["Application Layer"]
        Facade["LearningApplication facade"]
        Ingest["IngestionService + DocumentRouter"]
        Syllabus["CourseSyllabusBuilder"]
        Studio["ProjectStudioService"]
    end

    subgraph Runtime["Runtime"]
        Engine["RuntimeEngine + SupportAgent"]
        MAR["MultiAgentRuntime: Professor, Critic, Simulation, Graph, Memory"]
        Gate["Proactive gate + TelemetryObserver"]
        Bus["UI Action Bus"]
        Sleep["SleepTimeConsolidator"]
    end

    subgraph Storage["Storage (remote or local disk)"]
        Neo4j[("Neo4j / data/graph_local.json")]
        Qdrant[("Qdrant / data/qdrant_local")]
        Assets[("storage/assets")]
    end

    Pool["KeyPoolManager (6 providers)"]

    UI --> REST
    WSClient <--> WSEP
    REST --> Facade
    WSEP --> Facade
    WSEP --> Gate
    WSEP --> Bus
    Facade --> Ingest
    Facade --> Syllabus
    Facade --> Studio
    Facade --> Engine
    Engine --> MAR
    MAR --> Sleep
    Ingest --> Storage
    Engine --> Storage
    Studio --> Storage
    Ingest --> Pool
    MAR --> Pool
    Engine --> Pool
```


---

## 3. Core Modules & Subsystems

### 3.1. Multimodal Document Router, `AssetStore` & 1-Pass Visual Extraction (`database/document_router.py`, `database/asset_store.py`)
Intelligently classifies and processes multi-format documents (up to **50 MB**) with zero loss of visual or tabular information while keeping safe Markdown + `LocalFastEmbedder` Qdrant indexing:
- **`PPTX`**: Recursively traverses `GroupShape` nodes, converts tables into Markdown tables, extracts embedded picture assets (`AssetStore.save_image_bytes`), and preserves **Speaker Notes**.
- **`DOCX`**: Traverses body `Paragraph` and `Table` elements in document order, extracts `<m:oMath>` equations and embedded pictures, and parses native `Heading 1/2/3` hierarchy.
- **`PDF`**: Renders 180-DPI page images (`render_pdf_pages`), slices multi-page sections, runs 4-worker parallel `analyze_section_multimodal` (the configured Gemini vision model) to obtain LaTeX Markdown + normalized figure/hotspot boxes `[ymin, xmin, ymax, xmax]`, and crops 250-DPI figure PNGs via `crop_pdf_figure`.
- **Qdrant Sub-Chunk Integrity**: `IngestionService._consolidate_sections` merges same-section sub-chunks prior to `upsert_section` so long sections never overwrite earlier content in Qdrant.
- **Zero-Downtime Fallback**: Automatically invokes `MathAwareDocumentProcessor` if `GOOGLE_API_KEY` is unavailable or if cloud quotas are exhausted.

### 3.2. Deterministic Page Bounds Validator (`database/page_validator.py`)
Guards against LLM page hallucination via mathematical boundary checks:
1. **Hard Bounds Clamping**: $1 \le \text{start\_page} \le \text{end\_page} \le \text{total\_pages}$.
2. **Inverted Bounds Inversion**: Automatically forces $\text{end} = \text{start}$ if $\text{start} > \text{end}$.
3. **Monotonic Progression**: Enforces $\text{start}_{i+1} \ge \text{start}_i$.
4. **Parent Envelopment**: Guarantees parent chapters/sections encompass all child page intervals.
5. **Same-Page Subsection Resolution**: Marks `is_same_page=True` and cleanly partitions text when multiple sections share a physical page.

### 3.3. Anchor Entity Resolver (`database/entity_resolver.py`)
Eliminates duplicate concept nodes in the knowledge graph:
- **Step 0 Qdrant Pre-Filter**: High-similarity matches ($\ge 0.92$) auto-absorb into existing canonical aliases.
- **Directional Acronym Matching**: Prevents full names from being downgraded to short abbreviations.
- **Divide-and-Conquer Batch Clustering**: Batches entities, promotes canonical labels, remaps graph edges, and purges self-loops.

### 3.4. Pedagogical & Unified Tri-Graph (`database/semantic_dag.py`)
Unifies three graph layers inside Neo4j:
1. **Knowledge DAG**: Concepts with canonical naming, aliases, and source locators (`PREREQUISITE_OF`, `RELATES_TO`, `PART_OF`, `DESCRIBES`, `VERSUS`, `EXEMPLIFIES`, `APPLIED_IN`).
2. **Episodic Memory Graph**: `(:User)-[:HAS_TURN]->(:ChatTurn)-[:NEXT_TURN]->(:ChatTurn)` & `[:DISCUSSED]->(:Concept)`.
3. **Stateful Execution & Cognitive Graph**:
   - `(:User)-[:ACTIVE_SESSION]->(:LessonSession)-[:PAUSED_AT]->(:Concept)` serializes `BlackboardState`, `RuntimePlan`, step cursor, and pending Socratic question to disk with zero RAM held between steps.
   - `(:User)-[:HAS_LEARNED]->(:Concept)` & `(:User)-[:HAS_MISCONCEPTION {detail, timestamp}]->(:Concept)` exposed via `_fetch_visual_graph` as 4 live cognitive states.

### 3.5. FastAPI Application (`api/`)

All routers are mounted in `api/app.py`; static assets are served at `/api/assets` from `storage/assets`.

| Router | Endpoints |
| :--- | :--- |
| `health.py` | `GET /api/health` (Neo4j, Qdrant, LLM and key-pool status) |
| `llm_settings.py` | `GET/PUT /api/settings/llm`, `POST /api/settings/llm/keys`, `PATCH/DELETE /api/settings/llm/keys/{provider}/{key_id}`, `POST /api/settings/llm/test` |
| `documents.py` (courses) | `GET/POST /api/courses`, `GET/PATCH/DELETE /api/courses/{course_id}`, `GET /api/courses/{course_id}/graph`, `GET /api/courses/{course_id}/syllabus`, `GET /api/courses/{course_id}/mode`, `POST /api/courses/{course_id}/mode/switch`, `PATCH /api/courses/{course_id}/discipline`, `GET /api/courses/{course_id}/project`, `POST /api/courses/{course_id}/project/suggestions`, `POST /api/courses/{course_id}/project/select`, `POST /api/courses/{course_id}/project/toggle` |
| `documents.py` (documents) | `GET /api/documents`, `GET/DELETE /api/documents/{file_name}`, `POST /api/ingest` (`.md .txt .pdf .pptx .ppt .docx`, max 50 MB), `GET /api/documents/{file_name}/ingestion-status`, `POST /api/documents/{file_name}/prioritize`, `GET /api/documents/{file_name}/sections`, `GET /api/documents/{file_name}/graph`, `POST /api/documents/{file_name}/concepts/learn`, `GET/DELETE /api/documents/{file_name}/session`, `GET /api/documents/{file_name}/briefing`, `POST /api/documents/{file_name}/simulation`, `POST /api/quiz/generate`, `POST /api/quiz/grade` |
| `chat.py` | `POST /api/chat`, `GET/DELETE /api/chat/history` |
| `users.py` | `GET/POST /api/users`, `PATCH /api/users/{user_id}/language`, `DELETE /api/users/{user_id}`, `POST /api/users/{user_id}/reset`, `GET /api/fsrs/due`, `POST /api/fsrs/review` |
| `project_studio.py` | `GET /api/project-studio/workspaces`, `POST /api/project-studio/sync`, `PUT /api/project-studio/draft`, `POST /api/project-studio/deliverables`, `POST/DELETE /api/project-studio/building-blocks[/{block_id}]`, `GET /api/project-studio/export` (mutating routes reject tutor actors with `403`) |
| `ws.py` | `WS /api/ws/session/{session_id}` |

**WebSocket inbound events (`api/routes/ws.py`):** `STREAM_LESSON`, `RESUME_LESSON`, `INTERRUPT_LESSON`, `POP_STACK_FRAME`, `CHAT_STREAM` (aliases `USER_QUESTION`, `CHAT_QUERY`), `CHECKPOINT_STRUGGLE`, `SCRATCHPAD_WATCH`, `WIDGET_CHANGE`, `PING_IDLE`, `WORKSPACE_TELEMETRY`, `TELEMETRY_SIGNAL`, `AMBIENT_COPILOT_TOGGLE`, `PRIORITIZE_SECTION`, `UI_ACTION_CONFIRM`, `UI_ACTION_RESULT`, `HUMAN_BARGE_IN`, and a legacy `VIDEO_SEEK` stub with no frontend caller.

**Key outbound events:** `CHAT_STREAM_EVENT`, lesson stream events (`token_delta`, `board_action`, `ui_action`, checkpoints), `AMBIENT_BOARD_FEEDBACK`, `IMPLICIT_OBSERVATION`, `PROACTIVE_NUDGE`, `UI_ACTION`, `UI_ACTION_CONFIRMED`, `UI_ACTION_CANCELLED`, `UI_ACTION_RESULT_ACK`, `BARGE_IN_ACK`, `INGESTION_PROGRESS`.

---

## 4. Repository Directory Structure

```
your-learning/
├── agents/                       # Blackboard agents
│   ├── assessment_agents.py      # QuizAgent (figure-grounded MCQ) and GraderAgent (deterministic scoring)
│   ├── base.py                   # BaseAgent abstraction
│   ├── critic_agent.py           # 3-mode Critic: KaTeX/board repair, prerequisite bridge, verify/replace/retry
│   ├── graph_agent.py            # Prerequisite and 1-hop graph retrieval
│   ├── memory_agent.py           # Episodic memory retrieval and persistence
│   ├── professor_agent.py        # Streaming Socratic professor with ReAct tools and side frames
│   ├── simulation_agent.py       # HTML5/Canvas parameter micro-labs
│   └── supervisor_agent.py       # Pure-Python workflow mode tagger
├── api/
│   ├── routes/                   # health, llm_settings, documents, chat, users, project_studio, ws
│   ├── app.py                    # FastAPI app, CORS, /api/assets mount
│   └── dependencies.py           # Container-backed dependency providers
├── application/
│   ├── contracts.py, events.py, exceptions.py, mappers.py
│   ├── discipline_profiler.py    # Course discipline detection and pedagogy blocks
│   ├── facade.py                 # LearningApplication facade
│   ├── ingestion_service.py      # Consolidation, <= 4-page windows, beat planning, HyDE
│   ├── mode_switch_service.py    # Lossless Deep/Express switching
│   ├── project_studio_service.py # Milestones, building blocks, dual-quote rubric critique
│   └── syllabus_merger.py        # Unified multi-file course syllabus
├── config/settings.py            # Pydantic settings (.env)
├── core/
│   ├── container.py              # Thread-safe singleton container
│   ├── evidence_guard.py         # Literal Evidence Contract
│   ├── extension_contracts.py, interfaces.py, i18n.py
│   ├── fsrs_scheduler.py         # FSRS-4.5 + implicit prerequisite credit
│   ├── schemas.py                # Pydantic schemas, BoardOpType, UIActionOp tiers
│   └── visual_practice.py        # Source-cropped visual exercises
├── data/                         # Local persistence (gitignored): graph_local.json, qdrant_local/, llm_settings.json
├── database/
│   ├── asset_store.py            # 180-DPI pages, 250-DPI figure crops
│   ├── document_processor.py     # Offline Markdown/PDF fallback processor
│   ├── document_router.py        # PDF / PPTX / PPT / DOCX / MD / TXT routing
│   ├── entity_resolver.py        # AnchorEntityResolver + Sibling Contrast Guard
│   ├── gemini_extractor.py       # Gemini structured TOC extraction
│   ├── page_validator.py         # Deterministic page bounds and full coverage
│   ├── ppt_ole_parser.py         # Pure-Python CFBF/OLE2 .ppt parser
│   ├── semantic_dag.py           # Neo4jManager with local JSON fallback
│   └── structural_db.py          # QdrantVectorStore (remote + embedded, dual-write)
├── docs/                         # Architecture docs; docs/world-model/ holds Learner World Model R&D specs
├── frontend/
│   ├── src/components/canvas/    # MainCanvas, ChalkboardScratchpad, BoardVisualRenderers, StudentReferenceReader,
│   │                             # SimulationSandbox, ProjectStudioPanel, CourseProjectPanel, CourseHubGrid,
│   │                             # CourseOutlinePopover, CourseUploadModal, PinnedTakeawayRail
│   ├── src/components/tutor/     # TutorCompanion, ImplicitHintBanner
│   ├── src/components/layout/    # AppHeader, LLMSettingsModal
│   ├── src/hooks/                # useUIActionBus, useWorkspaceTelemetry, useImplicitObserver, useGuidedStepper
│   ├── src/services/             # api.ts, ws.ts, uiActionDispatcher.ts
│   ├── src/types/, src/utils/    # uiActions, telemetry, tutorStreamBlocks, workspaceTelemetry, stage2CourseState, ...
│   └── tests/                    # 5 files, 23 suites, 75 tests
├── orchestrator/
│   ├── key_pool.py               # KeyPoolManager + RotatingLLMProxy (6 providers)
│   ├── llm_factory.py            # Direct ChatModel factory (settings overrides)
│   ├── llm_service.py            # Extraction, multimodal analysis, HyDE, rerank, briefing
│   └── rate_limiter.py           # Per-key sliding-window RPM limiter
├── ppcm_research/                # Isolated Pre-Play Causal Memory research package (not imported by the app)
├── runtime/
│   ├── agent_runtime.py          # MultiAgentRuntime: call stack, checkpoints, critic, handovers
│   ├── engine.py                 # RuntimeEngine + SupportAgent, scratchpad observer, prerequisite inspection
│   ├── protocols.py              # StreamingBeatExtractor, board reducer, KaTeX helpers
│   ├── react_tools.py            # AST math sandbox and 4 ReAct tools
│   ├── sleep_consolidator.py     # Debounced background consolidation
│   ├── telemetry_observer.py     # Implicit signals and proactive gate
│   ├── tracing.py                # JSONL runtime traces
│   └── ui_action_bus.py          # UI action normalization, tiers, confirmations, anti-ghostwriting
├── tests/
│   ├── unit/                     # 387 backend unit tests
│   ├── e2e/                      # Tiers 1-5 (features, boundaries, pairwise, Playwright browser, adversarial)
│   └── test_learning_eval.py, test_ablation_study.py, ...  # evaluation harness (benchmark being rebuilt)
├── main.py
└── requirements.txt
```


---

## 4.5. Phase 8 — Cognitive Tutor v2.0 Architecture

1. **Unified `ProfessorAgent` & Streamed ReAct Loop (`agents/professor_agent.py`, `runtime/protocols.py`, `runtime/agent_runtime.py`)**:
   - Consolidated legacy specialist/planner/composer agents into a single unified `ProfessorAgent` driving structured streaming beats (`[[BOARD]]`, `[[VISUAL]]`, `[[CHECKPOINT]]`, `[[SPAWN_SIMULATION]]`, `[[LOOKUP_SECTION]]`, `[[LESSON_COMPLETE]]`).
   - Parallelized `GraphAgent` + `MemoryAgent` pre-flight retrieval via `ThreadPoolExecutor` and disabled synchronous `CriticAgent` blocking by default at the time (`critic_enabled: bool = False`). *Current code: `config/settings.py` sets `critic_enabled = True`; the Critic runs once after each main lesson beat.*
2. **Call-Stack Context Engineering (`PUSH/POP`), Auto-Compaction & 1-Hop Lookup (`core/schemas.py`, `runtime/agent_runtime.py`, `TutorCompanion.tsx`, `ChalkboardScratchpad.tsx`)**:
   - Student side-questions push an isolated `side` frame + `Nháp phụ:` scratchpad sheet while preserving the main lesson sheet clean; clicking `"Đã hiểu, quay lại bài chính"` pops the frame with a synthesized Return Digest and restores the primary sheet.
   - Added 1-hop `[[LOOKUP_SECTION]]` / `lookup_past_section` cross-section retrieval and compact section handover summaries.
3. **Sleep-Time Consolidation (`runtime/sleep_consolidator.py`, `api/routes/ws.py`, `database/semantic_dag.py`)**:
   - `SleepTimeConsolidator` debounces background graph/memory consolidation on `lesson_complete`, `idle_90s`, and `ws_disconnect` signals.
4. **Canonical English Naming, Sibling Contrast Guard & Bilingual UI (`orchestrator/llm_service.py`, `database/entity_resolver.py`, `database/semantic_dag.py`, `MainCanvas.tsx`)**:
   - Concept extraction outputs canonical English identifiers paired with localized `display_label` strings; `EntityResolver` prevents over-merging contrasting concepts (`has_sibling_contrast`) and emits explicit `VERSUS` edges rendered in the bilingual Neo4j Node Inspector.

---

## 4.6. Phase 9 — Cognitive Tutor v2.1 Architecture

1. **Dual-Write Local Disk Persistence & Auto-Sync (`database/semantic_dag.py`, `database/structural_db.py`, `api/routes/health.py`, `AppHeader.tsx`)**:
   - Persists Graph/Profile/FSRS snapshots atomically to `data/graph_local.json` and dense vectors to `data/qdrant_local/` on every mutation, bidirectional auto-syncing with Docker Neo4j/Qdrant whenever available (`"connected"` vs `"local_disk"` `· Local` header pills).
2. **Performance & Bundle Optimizations (`database/semantic_dag.py`, `runtime/engine.py`, `api/routes/ws.py`, `frontend/vite.config.ts`)**:
   - Replaced N+1 Neo4j prerequisite lookups with single-query `UNWIND` batch resolution (`get_batch_prerequisites`), streamed `GLOBAL_QA`/`LOCAL_QA`/`side_qa` over WebSocket (`CHAT_STREAM` -> `CHAT_STREAM_EVENT`) with non-blocking background memory writes, added `coerce_text_content` multi-part Gemini list handling across `runtime/protocols.py` & LLM callers, and split Vite Rolldown vendor chunks + `React.lazy` routes (`< 500 kB` per chunk).
3. **Multi-Learner Profiles & Scoped Clear Chat (`api/routes/users.py`, `api/routes/chat.py`, `AppHeader.tsx`, `TutorCompanion.tsx`)**:
   - Password-free 1-click Profile Switcher sharing uploaded curriculum documents while isolating per-user mastery, cognitive profile, chat turns, sessions, and FSRS cards (`guest_01` default + `localStorage` `yl_active_user_id`), paired with inline-confirmed section chat cleanup (`DELETE /api/chat/history`) that preserves graph mastery & FSRS states.
4. **Graph-based Spaced Repetition (`core/fsrs_scheduler.py`, `database/semantic_dag.py`, `application/facade.py`, `MainCanvas.tsx`)**:
   - Implemented pure-Python FSRS-4.5 scheduling ($R(t, S) = (1 + t/(9S))^{-1}$), automatic lapse/pass updates from Socratic Checkpoints & diagnostic quizzes (`grade_quiz`), `0.35x` 1-hop `PREREQUISITE_OF` stability propagation, misconception-prioritized `Ôn Tập FSRS` flashcards, Node Inspector `R%` telemetry, and `TutorCompanion` due reminders.

---

## 4.7. Phase 10 — Cognitive Tutor v2.2 Architecture (Auto-Scope & Contextual Chips)

1. **3-Tier Auto-Scoped Q&A (`AUTO_QA`, `database/structural_db.py`, `runtime/engine.py`, `runtime/protocols.py`)**:
   - Escalates transparently along `section` (instant active section + board context) $\to$ `document` (zero-LLM `5ms` `probe_candidate_sections` vector probe across the open document) $\to$ `library` (`[[ESCALATE_GLOBAL:{query,scope}]]` streaming sentinel cascading across all ingested documents when needed), preserving Call-Stack Frame 1 (`Nháp phụ:`) routing during paused lessons (`runtime/agent_runtime.py`, `agents/professor_agent.py`).
2. **Thread-Safe Cold Startup (`core/container.py`, `api/dependencies.py`)**:
   - Guarded singleton initialization with `threading.RLock()` / `threading.Lock()` to prevent concurrent local `qdrant_local` portalocker collisions during parallel initial browser fetches.
3. **Vietnamese HyDE & `0ms` 4-State Contextual Chips (`orchestrator/llm_service.py`, `application/facade.py`, `TutorCompanion.tsx`, `FormattedContent.tsx`)**:
   - Generates Vietnamese HyDE `qa_pairs` at ingestion, exposes `next_section` + `anticipatory_bridge` metadata, removes the manual `[Toàn tài liệu | Mục đang học]` toggle and top nudge card, and renders a 4-state (`paused_checkpoint`, `remediation`, `completed`, `pre_learning`) 1-click chip strip (later extended with `hub:*`, `course:*`, and `side:*` states) directly above `#tutor-chat-input` paired with flat provenance pills under tutor replies.

---

## 4.8. Phase 11 & Phase 12 — Living Chalkboard, UX Fixes & Student Personal Scratchpad (v2.3–v2.4)

1. **Living Line-by-Line Chalkboard & Dual-Mode Exercises (`core/schemas.py`, `runtime/protocols.py`, `ChalkboardScratchpad.tsx`)**:
   - Added sequential `step_no` numbering, automatic trailing-prose-to-`narration` pairing (`Lời giảng của Thầy` well beneath each equation/excerpt/table), live spotlight + smooth auto-scroll, mandatory `fill_blank` interactive board exercises (`has_exercise_intent()` + deterministic fallback), KaTeX choice pills (`renderMathOrText`), and dual-mode solving (on-board submit OR Left Chat reply with `insert_after` grading derivations).
2. **4 Live UX Fixes & Bilingual Remediation (`runtime/protocols.py`, `runtime/engine.py`, `FormattedContent.tsx`, `TutorCompanion.tsx`, `MainCanvas.tsx`)**:
   - Auto-wrapped and coalesced bare LaTeX in prose/narrations (`wrap_bare_latex_in_prose` + `autoWrapBareLatex`) while preserving subscript commands like `\lambda_1`.
   - Emitted clickable inline `[↗ #id](board:id)` Markdown step links rendered as `[↗ Bước N]` Cobalt buttons directly inside Left Chat sentences (deduplicated from the bottom pill bar).
   - Added `sheet_kind` (`teacher | side | student`) and `_prepare_auto_topic_sheet()` so exercises and remediation auto-open clean topic sheets without overwriting `Tờ 1` or `Nháp của em`.
   - Mapped canonical English node IDs on Quiz badges and remediation prompts to friendly Vietnamese `display_label`s via `resolveNodeLabel()`.
3. **Student Personal Scratchpad (`Nháp của em`, `ChalkboardScratchpad.tsx`, `App.tsx`)**:
   - Added `+ Nháp của em` (`#create-student-sheet-btn`), removable `Nháp của em N` sheet tabs, math-aware Student Scratch Composer (`#student-scratch-input` with `=>` / `<=>` normalization & `write_eq`/`note` classification), per-sheet persistent `<canvas>` freehand ink (`sheetInkMapRef`) + `Tẩy nét` stroke eraser + 3 pen colors, and `Nhờ Thầy chấm nháp` composite snapshot review.

---

## 4.9. Phase 13 — Omni-Interaction v3.0 & Quiet Luxury Studio

1. **Lab-on-Board (`pin_simulation`, `core/schemas.py`, `runtime/protocols.py`, `agents/simulation_agent.py`, `runtime/agent_runtime.py`, `SimulationSandbox.tsx`, `ChalkboardScratchpad.tsx`)**:
   - Registered `"pin_simulation"` across backend board schemas/protocols/dedup (`simulation_id`), Light Studio simulation generation (`#F8FAFC`/`#FFFFFF`/`#1D4ED8`/`#15803D`) with optional `focus` targeting (`POST /api/documents/{file_name}/simulation`), bidirectional `OMNI_SET_PARAMS` smooth parameter demonstration (`[Xem Thầy kéo mẫu]`), Discovery Mission target detection unlocking `[Ghi vào bảng]` (`trace_step` table insertion directly beneath the simulation), and runtime `[[SPAWN_SIMULATION]]` board folding.
2. **Textbook Spotlight & 3-Button Magic Lens (`StudentReferenceReader.tsx`, `App.tsx`)**:
   - Synchronized the active board step's source page/section into an interactive Textbook Spotlight banner (`Đang đối chiếu Bước N` with manual browse override and `Đồng bộ (Tr.X)` snapback), and attached a contextual 3-button **Magic Lens** (`Tách bước · Mô phỏng · Ví dụ nhỏ`) to PDF rectangular crops and Markdown text highlights.
3. **1-Click Step Bridges, `vi-VN` Voice & Red/Green Chalk Grading (`runtime/engine.py`, `ChalkboardScratchpad.tsx`, `TutorCompanion.tsx`, `App.tsx`)**:
   - Turned connectors between formula cards into clickable `↓ ... · Tại sao?` bridge buttons (`insert_after`), added optional header `Volume2`/`VolumeX` `vi-VN` speech synthesis (`speakBoardText`) synced with active steps, enforced Red/Green Chalk grading rules (`emphasize` emerald / `strike_out` red + `insert_after` corrections + `[Phản ví dụ Mô phỏng]`) in `SupportAgent._build_student_scratch_rule`, and unified Left Chat with a 1-line checkpoint bar whenever an on-board `fill_blank` card is active.
4. **0ms Cold-Open Stage & Quiet Luxury Studio Decluttering (`AppHeader.tsx`, `MainCanvas.tsx`, `FormattedContent.tsx`, `App.tsx`)**:
   - Added a `0ms` Cold-Open Intuition Stage on empty teacher sheets (`Chạm Mô phỏng trước`, `Nghe Thầy giảng từng bước`, `Tự nháp giải thử`); collapsed the 3 header status pills into 1 System Pulse popover (`#system-pulse-btn`); reduced primary tabs to `Bảng · Bản đồ · Ôn tập`; removed `#item.id`, `"Lời giảng của Thầy"`, and `"Neo4j"`/`"PROFESSOR"` jargon; flattened outer containers to edge-to-edge `1px` `#E2E7F0` hairline dividers (`impeccable detect` `[]`, `DETECT_EXIT:0`).

---

## 4.10. Phase 14 — Cognitive Tutor v3.1: Adaptive Syllabus Beats, Dual-Depth Teaching & Continuous 3-Tier Course Call-Stack

1. **Stitch-Then-Segment Adaptive `TeachingBeat`s (`core/schemas.py`, `runtime/protocols.py`, `orchestrator/llm_service.py`, `application/ingestion_service.py`)**:
   - Replaced verbatim `teaching_roadmap` extraction quotes and retired redundant `curriculum_group` Qdrant writes in favor of lightweight `TeachingBeat` anchors. *Current code: `BeatArchetype` has 7 values (`intuition`, `definition_formula`, `derivation_proof`, `worked_example`, `algorithm_trace`, `comparison`, `synthesis`).*
   - Stitches multi-window (`> 4-page`) sections first (across both multimodal vision and text-fallback windows), runs 1 whole-section `plan_section_beats()` pass forbidding mid-proof/mid-example splits, and slices Markdown deterministically via `slice_section_into_beats()` / `fallback_slice_markdown_beats()` (never cutting inside `$$...$$` or fenced code blocks).
2. **Dual-Depth Pacing (`Chuyên sâu` vs `Cấp tốc`, `agents/professor_agent.py`, `runtime/agent_runtime.py`, `MainCanvas.tsx`)**:
   - `Chuyên sâu` (`deep`): expands macro/micro context budgets (`12,000` / `10,000` chars), enforces Archetype Rigor Rules (symbol unpacking, zero step-skipping, auto-invented numerical dry-run/`trace_step` when textbook lacks examples), iterates beat `0 .. N-1` onto relay chalkboard sheets with intermediate `[[CHECKPOINT]]` pauses (reusing existing unsolved `fill_blank` items), and reserves `[[LESSON_COMPLETE]]` for the final beat.
   - `Cấp tốc` (`express`): synthesizes core intuition, boxed canonical equations, and 1 closing `fill_blank` verification onto a single `"Tờ tổng hợp: <Section>"`.
3. **Continuous 3-Tier Course Call-Stack & Hybrid 2-Layer Global Escalation (`database/semantic_dag.py`, `application/facade.py`, `runtime/agent_runtime.py`, `runtime/engine.py`, `api/routes/ws.py`, `TutorCompanion.tsx`, `App.tsx`)**:
   - **Hybrid 2-Layer Global Delegation (Zero Separate Classifier LLM)**: Layer 1 runs a `~5ms` zero-LLM Qdrant vector probe (`probe_candidate_sections` + cross-doc heuristics); Layer 2 catches first-token `[[ESCALATE_GLOBAL:{"query":...,"scope":...}]]` sentinels emitted by the answering LLM itself when local section context lacks global facts. Upward delegation executes on **`Frame 0` (Course Trunk)** enriched with `list_section_handovers`, persists turns with `section=""` + `"Mạch chính toàn môn"` provenance, and leaves `Frame 1`'s active `LessonSession` & chalkboard 100% unpolluted.
   - **Continuous Document-Wide Stream**: Loads continuous history (`targetSection=""`, `limit=150`) without wiping chat on section transitions, caches per-section `BoardStateData` (`sectionBoardsRef`), collapses finished sections into inline KaTeX-formatted **Milestone Capsules** (`Đã chốt mục: <Section>` + `Xem lại (N)` + `Mở bảng`), surfaces a **Parked Section Strip** (`Đang tạm gác` + `Tiếp tục`), and offers a 1-click cross-chapter **`Học tiếp mục kế: <Next Section>`** rollover CTA.

### 4.11. Phase 15 (`v1.0-A`) — True Streaming ReAct Agent & Event-Driven Ambient Co-Pilot

1. **Inline Streaming ReAct Loop (`_MAX_REACT_STEPS = 3`) & Deterministic Sandbox ([react_tools.py](file:///c:/Users/nguye/Project/your-learning/runtime/react_tools.py), [protocols.py](file:///c:/Users/nguye/Project/your-learning/runtime/protocols.py), [professor_agent.py](file:///c:/Users/nguye/Project/your-learning/agents/professor_agent.py), [engine.py](file:///c:/Users/nguye/Project/your-learning/runtime/engine.py))**:
   - Added AST-whitelisted `SymPy` + `NumPy` math evaluator (`safe_eval_math`, `check_math_equivalence`) and `ReActToolExecutor` (`verify_math`, `diagnose_gap`, `lookup_section`; Stage 3 later added read-only `inspect_project_studio`) called mid-stream via `[[TOOL_CALL:{...}]]` with zero extra TTFT latency on pure conceptual turns.
2. **Event-Driven Ambient Co-Pilot & Struggle Remediation ([ws.py](file:///c:/Users/nguye/Project/your-learning/api/routes/ws.py), [facade.py](file:///c:/Users/nguye/Project/your-learning/application/facade.py), [agent_runtime.py](file:///c:/Users/nguye/Project/your-learning/runtime/agent_runtime.py), [ChalkboardScratchpad.tsx](file:///c:/Users/nguye/Project/your-learning/frontend/src/components/canvas/ChalkboardScratchpad.tsx), [MainCanvas.tsx](file:///c:/Users/nguye/Project/your-learning/frontend/src/components/canvas/MainCanvas.tsx), [App.tsx](file:///c:/Users/nguye/Project/your-learning/frontend/src/App.tsx))**:
   - **`Tự quan sát (10s)` on `Nháp của em`**: `10s` inactivity watcher (typed items + canvas ink) emits `SCRATCHPAD_WATCH` -> `AMBIENT_BOARD_FEEDBACK` for silent emerald checks or inline Socratic `strike_out` + `insert_after` notes with zero Left Chat clutter.
   - **Proactive Struggle Gap & Simulation Critical-Point Coaching**: `1st` wrong blank try gives non-spoiling `Gợi ý lần 1`; `2nd` wrong try or `35s` focus-idle triggers `diagnose_gap` (including `skipped_prerequisites`) to auto-PUSH `Nhánh phụ (Frame 2)` or insert procedural scaffolding; simulation sliders use `2s` settle debounce + `45s` cooldown (`0` LLM calls off-critical).

### 4.12. Phase 16 (`v1.0-B`) — Full Bilingual Architecture (`VI | EN`)

1. **Core Bilingual Engine & Cross-Language Q&A Rule ([i18n.py](file:///c:/Users/nguye/Project/your-learning/core/i18n.py), [schemas.py](file:///c:/Users/nguye/Project/your-learning/core/schemas.py), [contracts.py](file:///c:/Users/nguye/Project/your-learning/application/contracts.py), [semantic_dag.py](file:///c:/Users/nguye/Project/your-learning/database/semantic_dag.py), [users.py](file:///c:/Users/nguye/Project/your-learning/api/routes/users.py))**:
   - Added `normalize_lang`, `has_vietnamese_diacritics`, `resolve_qa_response_lang` (preserving `"vi"` for short greetings like `"hello"`, `"hi"`, `"ok"` while allowing opposite-language single-turn replies on multi-word English/Vietnamese queries without mutating the header toggle), and `tutor_language_rule` directives across `ProfessorAgent`, `SupportAgent`, `SimulationAgent`, `QuizAgent`, `GraderAgent`, `SleepConsolidator`, `RuntimeEngine`, and `MultiAgentRuntime`.
   - Persisted `preferred_language` (`"vi" | "en"`) per `:User` profile (`PATCH /api/users/{user_id}/language`) and exposed bilingual `canonical_name` + `display_label` on FSRS cards.
2. **Ingest-Once Bilingual Metadata & Instant `0ms` Frontend Switching ([protocols.py](file:///c:/Users/nguye/Project/your-learning/runtime/protocols.py), [llm_service.py](file:///c:/Users/nguye/Project/your-learning/orchestrator/llm_service.py), [frontend/src/i18n/](file:///c:/Users/nguye/Project/your-learning/frontend/src/i18n/index.ts), [AppHeader.tsx](file:///c:/Users/nguye/Project/your-learning/frontend/src/components/layout/AppHeader.tsx), [App.tsx](file:///c:/Users/nguye/Project/your-learning/frontend/src/App.tsx))**:
   - Extended `TeachingBeat` and ingestion prompts (`title_en` + `3 VI + 3 EN` HyDE pairs, `0` extra LLM calls) with `_ARCHETYPE_EN_TITLES` zero-latency legacy fallback.
   - Added `LanguageProvider` + `useI18n()` (`core.ts`, `LanguageProvider.tsx`, `index.ts`) and unified Quiet Luxury **`VI | EN`** header switcher (`#lang-toggle-vi`, `#lang-toggle-en`), switching UI chrome, Knowledge Graph node labels (`canonical_name` vs `display_label`), FSRS flashcards, Cold-Open Intuition Stage, Contextual Chips, and Web Speech STT/TTS (`vi-VN` ↔ `en-US`) in `0ms` while keeping original textbook TOC and prior history verbatim.

### 4.13. Phase 17 (Stage 0 `v1.0.1`) — ReAct Scale Normalization, Severity Ranking & Prefix-Cached Multi-Turn Continuation

1. **FSRS Retrievability Scale Normalization & Gap Severity Ranking (`runtime/react_tools.py`)**:
   - Added `ReActToolExecutor._normalize_retrievability()` converting both `[0..100]` integer percentages (from `Neo4jManager.get_due_fsrs_cards`) and `[0.0..1.0]` float ratios cleanly into `[0.0, 1.0]` without masking `0%` decay, excluding self-referential target concepts from `weak_prerequisites`, and ranking candidate bottlenecks by `(misconception > unlearned > skipped > lowest retrievability)`.
2. **Append-Only Multi-Turn Prefix Caching (`agents/base.py`, `agents/professor_agent.py`, `runtime/engine.py`)**:
   - Upgraded `ProfessorAgent.stream_run`, `ProfessorAgent.run`, and `SupportAgent.stream_answer` from re-concatenating `human_prompt` on continuation steps to an immutable `[("system", ...), ("human", ...)]` prefix followed by `("assistant", trimmed_step)` and `("human", tool_observation)` turns, preserving 100% LLM KV-cache hits across multi-step ReAct chains.

### 4.14. Phase 18 (`v1.1` Final Closure) — Literal Evidence Contract, Source-Cropped Visual Practice & 6-Format Lossless Ingestion

1. **Literal Evidence Contract ([core/evidence_guard.py](file:///c:/Users/nguye/Project/your-learning/core/evidence_guard.py), [database/semantic_dag.py](file:///c:/Users/nguye/Project/your-learning/database/semantic_dag.py), [runtime/agent_runtime.py](file:///c:/Users/nguye/Project/your-learning/runtime/agent_runtime.py), [runtime/engine.py](file:///c:/Users/nguye/Project/your-learning/runtime/engine.py), [application/facade.py](file:///c:/Users/nguye/Project/your-learning/application/facade.py), [runtime/sleep_consolidator.py](file:///c:/Users/nguye/Project/your-learning/runtime/sleep_consolidator.py))**:
   - Enforced `Verified vs Tentative` persistence across all 4 learner memory write paths (`Socratic chat/blank`, `Ambient Scratchpad Co-Pilot`, `Quiz distractor grading`, and `SleepTimeConsolidator` cognitive profile updates).
   - Pure uncertainty replies (`"em không biết"`, `"quên rồi"`) and hallucinated/unquoted LLM assertions never write phantom `HAS_MISCONCEPTION` edges or alter `learning_style`; verified quotes are stored with `evidence_quote` + `source` in both Neo4j and `graph_local.json`.
2. **Source-Cropped Visual Practice ([database/asset_store.py](file:///c:/Users/nguye/Project/your-learning/database/asset_store.py), [core/visual_practice.py](file:///c:/Users/nguye/Project/your-learning/core/visual_practice.py), [agents/assessment_agents.py](file:///c:/Users/nguye/Project/your-learning/agents/assessment_agents.py), [MainCanvas.tsx](file:///c:/Users/nguye/Project/your-learning/frontend/src/components/canvas/MainCanvas.tsx))**:
   - Added on-demand `AssetStore.crop_from_page_image()` (normalized `[ymin, xmin, ymax, xmax]` over rendered `page_N.png`), `reference_quote` provenance validation, and `answer_cues` caption-strip trimming so cropped PDF/slide visuals render directly on `ChalkboardScratchpad` situational checkpoints and section `Quiz` cards.
3. **6-Format Lossless Ingestion Hardening ([database/page_validator.py](file:///c:/Users/nguye/Project/your-learning/database/page_validator.py), [database/ppt_ole_parser.py](file:///c:/Users/nguye/Project/your-learning/database/ppt_ole_parser.py), [database/document_router.py](file:///c:/Users/nguye/Project/your-learning/database/document_router.py), [application/ingestion_service.py](file:///c:/Users/nguye/Project/your-learning/application/ingestion_service.py))**:
   - Added `PageBoundsValidator.ensure_full_page_coverage()` to close physical page gaps on `BOOK`/`PAPER`/`SLIDE` PDFs, column-aware block ordering, `PAPER` TOC-to-VectorStore key alignment, offline landscape Slide PDF + `page_images` preservation, non-overlapping `_merge_non_overlapping_text()` consolidation, DOCX heading-adjacent & table image attribution, PPTX `(top, left)` visual shape sorting, and zero-dependency pure-Python CFBF OLE2 `.ppt` parsing + `/api/ingest` upload support.

---

## 5. Getting Started & Operations Guide

### 5.1. Prerequisites
- **Python** 3.11+ (tested on 3.13) and **Node.js** 20+.
- **Docker is optional.** Without it, Lemma runs on embedded Qdrant (`data/qdrant_local`) and the local graph snapshot (`data/graph_local.json`). With it, `docker compose up -d` starts Qdrant (`:6333`) and Neo4j (`:7687`), and both stores are synced two ways.

### 5.2. Environment Setup
Create `.env` in the project root. Without `.env`, settings default to local Ollama (`qwen2.5:7b`).
```env
LLM_PROVIDER=gemini
LLM_MODEL_NAME=gemini-3.5-flash
GOOGLE_API_KEY=key_1,key_2

LLM_MAX_RPM=12
LLM_MAX_RETRIES=3
```
Keys for `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, and `GROQ_API_KEY` accept comma-separated lists. Keys and per-role models can also be managed at runtime from **Profile → AI & Keys** (`/api/settings/llm`, persisted to `data/llm_settings.json`).

### 5.3. Running
```powershell
python main.py                 # backend on :8000 (API docs at /docs)
cd frontend; npm install; npm run dev   # frontend on :5173
```

---

## 6. Verification & Automated Testing

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit -q          # 387 tests, offline, no API keys
.\.venv\Scripts\python.exe -m pytest ppcm_research/tests -q # 6 PPCM research tests
cd frontend
npm run lint                                                # oxlint
node --experimental-strip-types --test tests/*.test.ts      # 75 tests, 23 suites
npm run build                                               # tsc -b && vite build
```
Browser E2E tiers live in `tests/e2e/` (`run_e2e.py`, Playwright for the `*_browser*` tiers) and need running backend and frontend servers.

---

## 7. Next Steps & Development Roadmap

1. **Re-run retrieval and tutoring evaluation on the current pipeline** (retrieval, grounding, assessment accuracy, pedagogy) and publish per-component ablations. The previous RAGAS figures came from the predecessor project and were retired.
2. **Learner World Model (G-LWM)** per `docs/world-model/`, replacing heuristic gap ranking with a learned graph-grounded learner state.
3. **Integrate PPCM** (`ppcm_research/`) as a candidate replacement for heuristic context routing once its experiments mature.
4. **Streaming voice**: the current voice layer uses the browser Web Speech API; a duplex speech pipeline is not implemented.
