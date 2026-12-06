# DESIGN.md: Lemma Quiet Monograph Studio

## 1. Visual Philosophy

**Direction:** The Quiet Monograph Studio. A calm academic monograph aesthetic that keeps chrome out of the way of dense STEM content: KaTeX derivations, the prerequisite graph, interactive simulations, scanned PDF pages, and long-form Project Studio drafts.

---

## 2. 5-Theme Material System (`[data-theme]`)

Synced via `document.documentElement.dataset.theme` and persisted in `localStorage["yl_studio_theme"]`. The theme selector lives inside the `#profile-switcher-trigger` System Popover in `AppHeader.tsx` (`StudioTheme` in `frontend/src/types/index.ts`). Source of truth: `frontend/src/index.css`.

| Token | `swiss` (Default, Soft Mist) | `sage` (Soft Sage) | `ivory` (Warm Ivory Paper) | `slate` (Slate Charcoal) | `dark` (Deep Graphite) | Usage |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`--bg-canvas`** | `#E9EEF5` | `#E6EFE9` | `#F5F1E8` | `#1D212A` | `#0B0E14` | Viewport canvas, chat stream backdrop |
| **`--surface-primary`** | `#F1F5FA` | `#EFF5F1` | `#FAF7F0` | `#232832` | `#0E1117` | Header, primary panels, reader |
| **`--surface-elevated`** | `#F7F9FC` | `#F6FAF7` | `#FCF9F2` | `#2B313D` | `#151B24` | Active step cards, popovers, `.bg-white` harmonization |
| **`--surface-subtle`** | `#EAEFF6` | `#E8F0EB` | `#F2ECE0` | `#262B36` | `#121720` | Segmented tray wells, hover surfaces |
| **`--surface-muted`** | `#DFE6F0` | `#DCE7E0` | `#EAE3D2` | `#323947` | `#1C2331` | Muted fills, disabled wells |
| **`--ink-primary`** | `#0B0D12` | `#101C15` | `#16181D` | `#ECEFF4` | `#E6EDF3` | Primary prose, headings |
| **`--ink-secondary`** | `#1E2430` | `#203127` | `#2A2D35` | `#D2D8E2` | `#C5D0DC` | Narration, captions, icons |
| **`--ink-muted`** | `#4B5565` | `#4A5F52` | `#565963` | `#9CA6B5` | `#9DA7B3` | Meta labels, counters |
| **`--accent-ink`** | `#1D4ED8` | `#0F766E` | `#1E40AF` | `#7AA2F7` | `#60A5FA` | Focal links, active spine numbers, CTAs |
| **`--border-hairline`** | `#D5DFEC` | `#CEDDD4` | `#E5DEC9` | `#363E4D` | `#212835` | `1px` seams and hairlines |
| **`--spine-line`** | `#CFD9E6` | `#C8D9CE` | `#DDD4BE` | `#363E4D` | `#212835` | Monograph spine connectors |

`.pdf-figure-mat` keeps a daylight mat behind textbook figures (`#F8FAFC` in light themes, `#F6F8FB` in `slate` and `dark`) so black-ink diagrams stay legible on dark surfaces.

---

## 3. Typography & Numeric Discipline

- **Monograph Display Serif (`.font-monograph`):** `Newsreader` for monograph headings, chapter bookmarks, and studio titles.
- **Primary Sans:** `Be Vietnam Pro` for sharp Vietnamese diacritics across body copy, labels, and UI chrome.
- **Monospace (`font-mono`):** `Fira Code` for code blocks, LaTeX sources, and spine indices (`01`, `02`, `03`).
- **Numeric Alignment:** Counters, page telemetry, stage indices, and simulation parameters use `.tabular-nums` to avoid jitter during live updates.
- **Mathematics:** `KatexMath` (`katex.min.css`) inherits `color` across all five themes.

---

## 4. Workspace Architecture

1. **3-Zone Header (`AppHeader.tsx`, `h-14` / `56px`) + `3px` Beat Hairline (`MainCanvas.tsx`):**
   - Left Zone: Lemma brand mark, Courses & Files popover (Unified Syllabus, file switcher, upload), and `CourseOutlinePopover`.
   - Center Zone: Segmented mode pill with 4 tabs `Board · Graph · Review · Project` (`Bảng · Bản đồ · Ôn tập · Dự án`), a due-FSRS badge, and the textbook toggle. A fifth `OmniBoardTab`, `simulation`, is reachable through `switch_omni_tab` / `generate_simulation` and renders `SimulationSandbox.tsx` with a Back to Board button.
   - Right Zone: Course mode, discipline and Deep/Express controls, Project topic button, split `[▶ Teach | ▾]` CTA, `#llm-settings-trigger`, and `#profile-switcher-trigger` (language `VI | EN`, 5-theme selector, Neo4j/Qdrant/LLM health dots, learner profiles).
   - A hover-revealed Center Seam Handle in `App.tsx` sets `stageLock` (`auto · dialogue · split · board`, i.e. `60/40`, `38/62`, `28/72`) and collapses the Tutor column.
2. **Course Hub (`CourseHubGrid.tsx`):** Shown when no course is selected. Two views, `Courses` and `Projects` (cross-course portfolio grid with `all | active | completed | frozen | uninitialized` filters, freeze/resume, open-in-Studio, and `.md` export).
3. **Borderless Monograph Spine Chalkboard (`ChalkboardScratchpad.tsx`, `BoardVisualRenderers.tsx`):**
   - 17 board ops (`BoardOpType`) across `teacher`, `side`, and `student` sheets. Inactive steps sit on the surface separated by `01`, `02`, `03` spine indices joined by `--spine-line`; only the active step elevates with `--active-card-shadow`.
   - Step actions (`Ask`, `Listen`, `Unfold`, `p.N`, `Pin Project`, `Delete`) appear on hover/focus. The dot grid appears only in Pen mode or on student sheets.
   - Student sheets (`Nháp của em`) support KaTeX/note lines, per-sheet freehand ink with a stroke eraser, and a `Nhờ Thầy chấm nháp` review request.
4. **Student Reference Reader (`StudentReferenceReader.tsx`):** Opens beside the board (`54% / 46%` of the right pane; the Tutor narrows to `24%`). Modes `pdf` (180-DPI pages, `50%–250%` zoom, drag-crop in `0..1000` normalized coordinates, Magic Lens `steps | simulate | example`), `markdown` (selection highlight), and `figures` (250-DPI crops). Every mode can pin to the board or to Project Building Blocks.
5. **Single Magnetic Omni-Composer & Inline Socratic Checkpoints (`TutorCompanion.tsx`, `App.tsx`):** Checkpoints render inline at the bottom of the chat stream and bind into `#tutor-chat-input`. Clicking any board card or `Ask` snaps `[↗ Step #k ×]` into the composer. With the Tutor collapsed, the left pane is hidden and a centered Floating Omni-Composer plus a compact `ImplicitHintBanner` appear.
6. **Project Studio (`ProjectStudioPanel.tsx`), 2-Stream Quiet Monograph:**
   - Top Project Bar: discipline and template badges (`stem_symbolic | argument_case | balanced`), milestone progress, `Topics`, `Sync Chapters`, `Export Portfolio .md`.
   - Stream A (left, `max-w-4xl`): milestone heading with `Open Chapter ↗`, collapsible concept readiness pill, horizontal `Brief & Goal | Acceptance Criteria` strip, the paper sheet (`Write | Split · KaTeX | Preview`, `Blocks (N)` shelf auto-visible when blocks exist, Starter Template, `550ms` debounced autosave, citation bar, `Submit for Critique`), then the full-width Rubric & Socratic Review ledger (version chips, `Snapshot` toggle, dual-quote evidence cards, ZPD hint card).
   - Stream B (right, sticky `244–264px`): vertical numbered milestone stepper, circles joined by `2px` connectors. `#16A34A` Done, `#F59E0B` Active, muted grey Pending. On mobile it becomes a horizontal strip.
7. **Mixed-Initiative Surfaces:** `UIActionUndoBar.tsx` (1-tap Undo and red Stop for agent-driven UI actions), `UIActionConfirmModal.tsx` (Tier-2 confirmations), `ImplicitHintBanner.tsx` (implicit observations), and `CourseProjectPanel.tsx` (project topic picker).

---

## 5. Craft Floor & Browser Surface Rules

1. **Focus & Transitions:** Theme transitions respect `--border-hairline`; `:focus-visible` uses `outline: 2px solid #2563EB; outline-offset: 2px`.
2. **Iconography:** `lucide-react` stroke icons across controls, tabs, and stage markers.
3. **Motion Restraint:** No bounce physics; `@media (prefers-reduced-motion: reduce)` disables non-essential transitions.
4. **Edge & Elevation:** Equal hairline borders and single-layer elevation. The one deliberate exception is the tutor-highlighted rubric criterion row in Project Studio, which uses a `border-l-2` accent to mark the criterion the tutor is pointing at.
