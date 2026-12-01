# DESIGN.md — Your-Learning Quiet Monograph Studio

## 1. Visual Philosophy
**Direction:** The Quiet Monograph Studio (Editorial Swiss Studio by default, with Warm Ivory Monograph & Deep Graphite Dark materials)  
The frontend adopts a calm, high-craft academic monograph aesthetic designed to eliminate chrome fatigue across dense STEM notebooks, KaTeX derivations, Neo4j knowledge graphs, interactive simulations, and scanned PDF textbooks.

---

## 2. 3-Theme Material System (`[data-theme]`)

Synced via `document.documentElement.dataset.theme` (`yl_studio_theme` in `localStorage`, switched cleanly via the Header 3-way pill):

| Token | `swiss` (Default · Hướng A) | `ivory` (Hướng B · Warm Vellum) | `dark` (Deep Graphite Chalkboard) | Usage |
| :--- | :--- | :--- | :--- | :--- |
| **`--bg-canvas`** | `#F6F8FB` | `#FAF7F0` | `#0E1117` | Viewport canvas, chat stream backdrop |
| **`--surface-primary`** | `#FFFFFF` | `#FFFCF5` | `#11161E` | Header, primary studio panels, reader |
| **`--surface-elevated`** | `#FFFFFF` | `#FFFDF9` | `#151B24` | Active step cards, floating pills, popovers |
| **`--surface-subtle`** | `#F1F5F9` | `#F3EFE3` | `#1B2330` | Segmented tray wells, hover surfaces |
| **`--ink-primary`** | `#0B0D12` | `#16181D` | `#E6EDF3` | Primary prose, headings, student bubbles |
| **`--ink-secondary`** | `#475569` | `#4E525E` | `#A7B4C4` | Secondary narration, captions, icons |
| **`--accent-ink`** | `#1D4ED8` | `#1E40AF` | `#60A5FA` | Primary focal links, spine active numbers, CTAs |
| **`--border-hairline`** | `#E2E7F0` | `#E7E1D3` | `#253041` | `1px` architectural seams and hairlines |
| **`.pdf-figure-mat`** | `#F6F8FB` | `#F6F8FB` | `#F6F8FB` | Protective daylight mat behind textbook figures so black-ink diagrams stay glare-free in Dark mode |

---

## 3. Typography & Numeric Discipline

- **Monograph Display Serif (`font-serif` / `.font-monograph`):** `Newsreader` — used for Cold-Open monograph headings, chapter bookmarks, and studio titles.
- **Primary Sans (`font-sans`):** `Be Vietnam Pro` — selected for sharp Vietnamese diacritic rendering and clean geometric proportion across body copy, labels, and UI chrome.
- **Monospace (`font-mono`):** `Fira Code` — used for Carbon/Graphite code blocks, LaTeX sources, and tabular spine indices (`01`, `02`, `03`).
- **Numeric Alignment:** Interactive counters, token/page telemetry, stage indices, and simulation parameters use `.tabular-nums` (`font-variant-numeric: tabular-nums`) to prevent horizontal jitter during live updates.
- **Mathematics Rendering:** `KatexMath` (`katex.min.css`) inherits `color: inherit` cleanly across Swiss, Ivory, and Dark themes.

---

## 4. 4-Move Decluttered Architecture

1. **Single `48px` (`h-12`) 3-Zone Whisper Header (`AppHeader.tsx`) + `3px` Beat Hairline (`MainCanvas.tsx`):**
   - Left Zone: Brand mark, Unified Courses & Files popover (`Unified Syllabus`, file switcher, remove confirm, upload modal), and `CourseOutlinePopover`.
   - Center Zone: Segmented `Board · Graph · Review` mode pill (`Tabular` due FSRS badge) and `Text` textbook toggle.
   - Right Zone: Split `[▶ Teach | ▾]` primary CTA (Deep / Express depth toggle, Simulate, Section Agenda), 3-Theme Material Switcher (`swiss` | `ivory` | `dark`), and unified `#profile-switcher-trigger` System Popover housing `#lang-toggle-vi`, `#lang-toggle-en`, `#llm-settings-trigger`, Neo4j/Qdrant/LLM health dots, and Learner Profiles.
   - The old 40px Deep Beats bar becomes a **`3px` Interactive Progress Hairline** flush above the board (`hover` reveals current beat metadata).
   - `App.tsx` replaces the static vertical divider with a **hover-revealed Center Seam Handle** (`Auto · Theory · Split · Board` + Collapse Tutor).
2. **Borderless Monograph Spine Chalkboard (`ChalkboardScratchpad.tsx` & `BoardVisualRenderers.tsx`):**
   - Inactive steps sit cleanly on the studio surface (`border-transparent`, separated vertically by `01`, `02`, `03` left Monograph Spine indices connected by `1px` `--spine-line` hairlines); only the active/selected step elevates with Doppelrand `--active-card-shadow`.
   - Step actions (`Ask`, `Listen`, `Unfold`, `p.N`, `Delete`) remain hidden until card hover/focus (`group-hover`). Dot-grid appears **only** in Pen drawing mode or Student Scratchpad mode.
   - Sheet switching & drawing tools float in a Top-Left pill (`#create-student-sheet-btn`, `#toggle-pen-mode-btn`), while Guided Stepper playback controls float at bottom-center **only** while stepping or when unrevealed steps remain.
3. **Single Magnetic Omni-Composer & Inline Socratic Checkpoints (`TutorCompanion.tsx` & `App.tsx`):**
   - Eliminates redundant per-step and on-board Q&A inputs plus pinned top checkpoint forms.
   - Active Socratic Checkpoints render inline at the bottom of the seminar chat stream and bind into the single `#tutor-chat-input` Omni-Composer (`Checkpoint k/N` + `✓ Region selected` + ghost `Hint · Continue · Restart`), while clicking any board card or `Ask` snaps `[↗ Step #k ×]` directly into `#tutor-chat-input`.
   - When the Tutor column is collapsed (`isTutorCollapsed`), a centered bottom Floating Omni-Composer & Expand Pill preserves uninterrupted full-board interaction.
4. **Purified Seminar Column & Monograph Bookmarks (`TutorCompanion.tsx` & `FormattedContent.tsx`):**
   - Removes redundant multi-tier breadcrumb bars (retaining a slim contextual strip only inside active `Side Branch` calls or `Course Trunk` when a Pop can be resumed).
   - `[BOARD_SESSION]` summaries render as restrained hairline-bordered monograph chapter bookmarks, and suggestion prompts below the stream appear as borderless ghost text links.

---

## 5. Craft Floor & Browser Surface Rules

1. **Theme Browser Integration:** Smooth CSS transitions respecting `--border-hairline` and crisp `:focus-visible` accent rings (`var(--accent-ring)`).
2. **Iconography Discipline:** Consistent `lucide-react` stroke icons across controls, tabs, and stage markers — raw emoji glyphs and Unicode symbol substitutes are excluded from UI chrome.
3. **Motion Restraint:** Zero `animate-bounce` physics; full `@media (prefers-reduced-motion: reduce)` safeguard disabling non-essential transitions and animations.
4. **Edge & Elevation Hygiene:** Equal hairline border geometry (no side-tab `border-l-*` accent stripes on rounded boxes) and clean single-layer card elevation.
