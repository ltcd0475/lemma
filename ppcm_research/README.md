# PPCM Research Workspace — Pre-Play Causal Memory

Isolated research workspace for **Pre-Play Causal Memory (PPCM)**, completely decoupled from the `your-learning` web application.

## Phase 1 Contents
- `docs/preplay_causal_memory_engine.md`: Full architecture & 2-Phase Counterfactual Graph-JEPA specification.
- `docs/01_theorem_5_1_formal_proof.md`: Formal information-theoretic proof of Proposition 5.1 (Fano lower bound for `/compact`, multi-hop blindness of flat RAG, and horizon-invariant bound for `PPCM`).
- `causal_memory/`: Standalone zero-dependency Phase 1 core package (`EpisodicLog`, `CausalStateGraph` with PyG tensor export, `AnalyticalCausalWorldModel`, `PrePlayRouter`).
- `experiments/verify_theorem_5_1.py`: Reproducible Monte-Carlo verification of Theorem 5.1 across horizons `T = 20..1000`.
- `tests/test_phase1.py`: Unit & theoretical invariant tests.

## Quick Run (Isolated)
```powershell
cd ppcm_research
..\.venv\Scripts\python.exe -m pytest -v
..\.venv\Scripts\python.exe experiments\verify_theorem_5_1.py
```
