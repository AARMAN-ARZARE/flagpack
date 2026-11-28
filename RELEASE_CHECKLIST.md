# FlagPack — Release Checklist (Gate 3)

**Date:** 2026-11-28  
**Deadline:** 2026-11-29 20:00 IST (Target submission: 19:00 IST)

| Check | Status | Evidence |
|---|---|---|
| Core MVP (`Pack → Preview → Apply → Verify`) complete | **DONE** | `flagpack/` + `app.py` |
| Targeted UI polish & reset-state / connection-change invalidation | **DONE** | `flagpack/ui_state.py`, `app.py` |
| Mocked unit tests passing | **DONE** | `27 passed in 0.11s` (`tests/unit`) |
| Live integration tests passing + QA restored | **DONE** | `2 passed in 3.92s` (`tests/integration`) |
| Isolated README E2E install on fresh Flagsmith instance | **DONE** | `seed_demo.py` + `2 passed in 1.67s` on isolated Docker Compose (`18000`/`18001`) |
| Localhost-only port bindings (`127.0.0.1`) | **DONE** | `lsof` confirmed `8000`, `8001`, `8501` on `127.0.0.1` |
| Final sanitized screenshots in `docs/assets/` | **DONE** | `landing.png`, `preview.png`, `verify_hero.png` |
| Secret scan (`gitleaks`) on publishable files | **DONE** | `0 leaks found` |
| Active demo credentials & personal paths excluded from public files | **DONE** | `scripts/seed_demo.py`, env-var-gated live tests, `.gitignore` |
| Clean-checkout isolated install test | **DONE** | Fresh `.venv`: `27 passed in 0.29s` |
| Open-source `LICENSE` (MIT) & polished `README.md` | **DONE** | `LICENSE`, `README.md` |
| Final 2-minute demo script | **DONE** | `FINAL_DEMO_SCRIPT.md` |
| Historical research & internal reports excluded from public repo | **DONE** | Excluded via `.gitignore`; preserved locally |
| Public GitHub push & hackathon portal submission | **USER ACTION** | Pending user & research assistant review |
