# DESIGN.md — Your-Learning Cognitive Studio

## 1. Visual Philosophy
**Direction:** Executive Monochrome + Cobalt Blue  
The frontend adopts a crisp academic editorial aesthetic built around high-clarity white paper surfaces, deep Carbon Black structural anchors, and restrained Cobalt Blue interactive focal points. Every UI surface minimizes visual noise so dense STEM prose, KaTeX mathematics, Neo4j knowledge graphs, and PDF textbooks remain the primary hierarchy.

---

## 2. Color System

| Role | Hex | Usage |
| :--- | :--- | :--- |
| **Canvas Ground** | `#F5F7FA` | Application viewport backdrop (`<body />`, `App.tsx`, `theme-color`) |
| **Paper Surface** | `#FFFFFF` | Primary cards, professor bubbles, whiteboards, modals, popovers |
| **Architectural Wells** | `#F8FAFC`, `#F1F5F9`, `#FAFBFD` | Secondary panels, switcher trays, SVG DAG well, metadata strips |
| **Carbon Black (Primary Ink & Anchor)** | `#0B0D12` | Primary typography, active mode tabs, student chat bubbles, code blocks, brand mark |
| **Cobalt / Royal Blue (Primary Accent)** | `#1D4ED8`, `#2563EB` | Primary CTAs (`Giảng bài`), focus rings (`#2563EB`), inline code, live progress, SVG spotlights |
| **Cobalt Tints** | `#EFF6FF`, `#DBEAFE`, `#BFDBFE` | Subtle callouts, selection highlight (`::selection` `#DBEAFE`), border highlights |
| **Hairline & Frame Borders** | `#E2E7F0`, `#E9EEF6`, `#CBD5E1` | Hairline dividers (`#E2E7F0`), PDF reader bezel (`#E9EEF6`), dot-matrix grid & sandbox frame (`#CBD5E1`) |
| **Semantic Status (Restrained)** | `#15803D` (Success), `#BE123C` (Danger), `#B45309` (Warning) | Mastery verification, destructive confirmation states, mastery gaps |

---

## 3. Typography & Numeric Discipline

- **Primary Sans (`font-sans`):** `Be Vietnam Pro` — selected for sharp Vietnamese diacritic rendering and clean geometric proportion across body copy, labels, and headings.
- **Monospace (`font-mono`):** `Fira Code` — used for Carbon Black code blocks, LaTeX source previews, and system telemetry.
- **Numeric Alignment:** Interactive counters, token/page telemetry, stage indices, and simulation parameters use `.tabular-nums` (`font-variant-numeric: tabular-nums`) to prevent horizontal jitter during live updates.
- **Mathematics Rendering:** `KatexMath` (`katex.min.css`) inherits text color cleanly against `#FFFFFF` and `#FAFBFD` surfaces (`color: inherit`).

---

## 4. Surface & Component Grammar

- **Viewport Shell (`App.tsx`):** Uses `min-h-[100dvh]` and `lg:h-[calc(100dvh-57px)]` below a compact sticky `h-14` header (`AppHeader.tsx`) separated by `1px` (`h-px` / `w-px`) sibling `#E2E7F0` hairline dividers for edge-to-edge full-height column scrolling without outer card borders or clipped overflow containers.
- **Quiet Header & System Pulse Popover (`AppHeader.tsx`):** `YL` Carbon Black emblem (`Your Learning`), streamlined document selector + `+ Tài liệu` / `+ Upload` CTA, compact **`VI | EN`** segmented pill switcher (`#lang-toggle-vi`, `#lang-toggle-en`, persisted per profile via `PATCH /api/users/{user_id}/language`), multi-learner profile switcher, single **System Pulse** trigger (`#system-pulse-btn`) unfolding subsystem telemetry on demand, inline `confirmDeleteDoc` confirmation (zero `window.confirm`), and clean `#FFFFFF` upload dialog.
- **Course Outline (`CourseOutlinePopover.tsx`):** Elevated white 3-tier hierarchy tree (`#FFFFFF` / `#F8FAFC`), Cobalt Blue live progressive ingestion indicator, Carbon Black selected subsection row, and `lucide-react` status icons (preserving original textbook chapter/section titles verbatim across `VI ↔ EN` switches).
- **Main Canvas & Knowledge Graph (`MainCanvas.tsx`):** Three quiet primary surfaces (`Bảng | Bản đồ | Ôn tập` / `Board | Graph | Review`), inline `Sách`/`Text` · `Mô phỏng`/`Simulate` · Dual-Depth (`Chuyên sâu | Cấp tốc` / `Deep | Express`) · `Giảng bài`/`Start Lesson` controls, Subsection & Adaptive Beat Stage Bars (`Chặng k/N` / `Beat k/N` via `title`/`title_en` or `_ARCHETYPE_EN_TITLES`), light Neo4j SVG DAG canvas (`#1D4ED8`, `#0B0D12`, `#15803D`, `#BE123C`) resolving `canonical_name` in `EN` vs `display_label` in `VI`, and structured Quiz, FSRS flashcard, & Briefing paper cards.
- **Architectural Dot-Matrix Whiteboard (`ChalkboardScratchpad.tsx`):** `#FFFFFF` drawing board overlaid with `#CBD5E1` dot-matrix grid when active; `0ms` Cold-Open Intuition Stage (language-matched curiosity hook, bilingual concept chips, and 3 entry cards); inline `pin_simulation` micro-labs; interactive `↓ ... · Tại sao?` / `Why?` bridge connectors (`insert_after`); hairline-separated narration text; `Nháp của em` / `My Scratchpad` Red/Green Chalk feedback (`strike_out` + counterexample simulation / `emphasize`) plus opt-outable **`Tự quan sát (10s)` / `Auto-Watch (10s)`** silent ambient co-pilot toggle pill; and `#EFF6FF`/`#1D4ED8` SVG spotlight highlights.
- **Textbook Reader (`StudentReferenceReader.tsx`):** Flat white reader column, `#0B0D12` active mode switcher, `#E9EEF6` PDF bezel, live board-item **Spotlight** banner (`Đang đối chiếu Bước N` / `Matched Step N` with manual browse override & snapback), and 3-action **Magic Lens** on PDF crops and Markdown text highlights.
- **Tutor Companion (`TutorCompanion.tsx`):** Quiet `Gia sư` / `Tutor` header with optional `vi-VN` / `en-US` speech-synthesis toggle (`Volume2` / `VolumeX`) + `detectSpeechLang` STT/TTS switching, slim **3-Tier Course Call-Stack Breadcrumb Bar** (`Mạch chính` / `Main Trunk` ↔ `<Section>` ↔ `Nhánh phụ` / `Side Branch`), high-contrast **Parked Section Strip**, flat continuous course stream (`#0B0D12` student messages vs. `#F5F7FA` tutor prose with borderless KaTeX math in `FormattedContent.tsx`, preserving prior chat items verbatim on language switch), single-layer collapsible **Milestone Capsules**, Global Q&A delegation indicator, and single unified checkpoint bar when `pending_blank` is active.
- **Light Studio Simulation Lab (`SimulationSandbox.tsx`):** Light Studio (`#F8FAFC`/`#FFFFFF`/`#1D4ED8`/`#15803D`) HTML5 Canvas sandbox embedded cleanly inline inside `pin_simulation` cards (or expanded full overlay), bidirectional `OMNI_SET_PARAMS` `[Xem Thầy kéo mẫu]` animation, Emerald Discovery Mission `[Ghi vào bảng]` (`trace_step` logger), and `tabular-nums` live parameter pills.

---

## 5. Craft Floor & Browser Surface Rules

1. **Light Browser Integration:** `color-scheme: light` (`index.css`), subtle light scrollbars, `#DBEAFE` selection tint, and `#2563EB` `:focus-visible` keyboard focus rings.
2. **Iconography Discipline:** Consistent `lucide-react` stroke icons across controls, tabs, and stage markers — raw emoji glyphs and Unicode symbol substitutes are excluded from UI chrome.
3. **Motion Restraint:** Zero `animate-bounce` physics; full `@media (prefers-reduced-motion: reduce)` safeguard disabling non-essential transitions and animations.
4. **Edge & Elevation Hygiene:** Equal hairline border geometry (no `border-l-4` accent stripes) and clean single-layer card elevation.
