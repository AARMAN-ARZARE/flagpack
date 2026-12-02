# FlagPack

**Move feature flags, not uncertainty.**

FlagPack packages a Flagsmith feature flag's configuration alongside synthetic persona expectations, previews destination differences, applies supported updates to a disposable `QA` environment, and verifies live evaluation outcomes through Flagsmith itself.

![Python 3.14](https://img.shields.io/badge/Python-3.14.10-3776AB?logo=python&logoColor=white)
![Flagsmith 2.295.2](https://img.shields.io/badge/Flagsmith-2.295.2%20%28pinned%29-6633FF)
![Streamlit 1.67](https://img.shields.io/badge/Streamlit-1.67.0-FF4B4B?logo=streamlit&logoColor=white)
![Unit Tests](https://img.shields.io/badge/Unit%20Tests-27%20passed-10B981)
![Live Integration](https://img.shields.io/badge/Live%20Integration-2%20passed-10B981)
![License: MIT](https://img.shields.io/badge/License-MIT-14B8A6)

> **Demo Video:** [Watch the 2-Minute FlagPack Demo on Loom](https://www.loom.com/share/ab518f41e36e406b97bd246054b0385a)

![FlagPack Verification Hero — Before vs. After QA Persona Evaluation](docs/assets/verify_hero.png)

Built for **Toggle Wars Hackathon — Track 03: Build on open-source Flagsmith**.

---

## Why FlagPack?

Developers promoting a feature flag from **Development** to **QA** often have to recreate targeting rules and segment overrides manually—and a green toggle alone does not confirm that intended users receive the right flag value.

- **Real-world motivation:** [Flagsmith issue #7072](https://github.com/Flagsmith/flagsmith/issues/7072) highlights developer friction when transferring individual feature configurations and segment overrides between environments.
- **How FlagPack differs from a basic migration script:** Instead of only copying settings, FlagPack bundles the flag configuration with **executable synthetic persona expectations** and runs live **before-and-after evaluations** against Flagsmith's own evaluation API (`POST /api/v1/identities/` with `transient=True`).

---

## Workflow: `Pack → Preview → Apply → Verify`

1. **Connect:** Authenticate to your local self-hosted Flagsmith instance (`http://127.0.0.1:8000`) using a Management API token or local email/password. Credentials stay in server memory and are redacted from errors and exports.
2. **1. Pack:** Read one `STANDARD` feature's default state and priority-ordered segment overrides from `Development`, attach synthetic persona expectations, and export a versioned, secret-free `.flagpack.json` file (or upload an existing validated package).
3. **2. Preview:** Select an allowlisted disposable destination (`QA`), inspect a **read-only** before-and-after diff (default + each segment override + priority), and optionally run **Pre-Transfer Verification**.
4. **3. Apply:** Confirm explicitly before writing. FlagPack re-reads the destination to abort if state changed since Preview (`StalePreviewError`), executes writes sequentially, stops on first failure, and re-reads actual destination state.
5. **4. Verify:** Evaluate the synthetic personas through Flagsmith and compare `enabled` and typed `value` (`false`, `0`, `null`, `""` kept distinct), showing `PASS`, `FAIL`, `MISSING_FLAG`, or `ERROR` alongside Before vs. After metrics.

<details>
<summary>Additional Screenshots (Disconnected Landing Page &amp; Read-Only Preview)</summary>

- **Disconnected Landing Page:** `docs/assets/landing.png`  
  ![FlagPack Disconnected Landing Page](docs/assets/landing.png)
- **Read-Only Preview & Pre-Transfer Verification:** `docs/assets/preview.png`  
  ![FlagPack Read-Only Preview](docs/assets/preview.png)

</details>

---

## Prerequisites & Tested Platform

- **Tested platform:** macOS (Apple Silicon `arm64`), Docker Desktop `29.9.3`, Docker Compose `v5.7.1`, Python `3.14.10`. *(Other architectures and operating systems have not been tested.)*
- **Pinned Flagsmith image:** `docker.flagsmith.com/flagsmith/flagsmith@sha256:48905c664152d8ae2c843ec9cee72ff197e7caff6e91b959bb851a235915ea35` (`Flagsmith-Version: 2.295.2`, native `arm64 linux`), bound strictly to `127.0.0.1:8000` and `127.0.0.1:8001`.

---

## Setup & Installation

Run all commands from the repository root directory:

### 1. Start Self-Hosted Flagsmith
```bash
cd flagsmith-docker
docker compose up -d
cd ..
```
Wait until all containers (`flagsmith`, `flagsmith-task-processor`, `flagsmith_postgres`) report `healthy` (`http://127.0.0.1:8000/health`).

### 2. Create Python Virtual Environment & Install Dependencies
```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 3. Seed the Disposable Demo Fixture
Run the helper script with your own local demo credentials (or leave the password blank to auto-generate one):
```bash
.venv/bin/python scripts/seed_demo.py
```
This creates `FlagPack Demo Org` → `flagpack-demo` → `Development` & `QA` environments → `premium` (`plan == "premium"`) & `staff` (`role == "staff"`) segments → `premium_checkout` feature (`Development`: `premium`/`staff` ON/`"modern"`, `QA`: all OFF/`"legacy"`).

### 4. Launch FlagPack UI
```bash
PYTHONPATH=. .venv/bin/streamlit run app.py
```
Open `http://127.0.0.1:8501` in your browser.

### 5. Step-by-Step UI Usage Walkthrough
1. **Connect:** In the sidebar under **Connect to Flagsmith**, choose **Local Email & Password** (or **Management API Token**), enter the local credentials you used with `scripts/seed_demo.py`, and click **Connect to Flagsmith**.
2. **1. Pack:** Keep `flagpack-demo` / `Development` / `premium_checkout` selected (with the 3 synthetic personas) and click **Pack Source Feature** to generate a `.flagpack.json` package.
3. **2. Preview:** Select `QA`, click **Preview Destination Diff (Read-Only)** to inspect the before-and-after changes, and click **Verify Destination Before Transfer** to confirm `QA` starts at `1 / 3` passing.
4. **3. Apply:** Check the confirmation box under **Apply — Confirmed Transfer to Disposable Destination** and click **Apply Changes to Destination**.
5. **4. Verify:** Click **Verify Destination Personas Now** to evaluate the same 3 synthetic personas via Flagsmith and observe the before-and-after improvement (`1 / 3` → `3 / 3` passing).
6. **Rehearse Again:** Expand **Demo Rehearsal Reset (QA Fixture Only)** in the sidebar, check the confirmation box, and click **Reset QA Demo Fixture** to restore `QA` to `OFF / legacy` and clear previous preview/verification state.

---

## Architecture

```
Browser (http://127.0.0.1:8501)
  └─ app.py (Streamlit UI + flagpack/ui_state.py)
       ├─ flagpack/pack.py       -> Read source config + export .flagpack.json
       ├─ flagpack/planner.py    -> Pure read-only diff + safety checks
       ├─ flagpack/apply.py      -> Stale check + sequential writes + re-read
       ├─ flagpack/verify.py     -> Live Flagsmith persona evaluation (transient=True)
       ├─ flagpack/normalize.py  -> Typed FeatureStateValue normalization & SHA-256 fingerprint
       ├─ flagpack/models.py     -> Pydantic v2 schema + secret/unsupported-field rejection
       └─ flagpack/client.py     -> Localhost-allowlisted HTTP client + secret redaction
            └─ Self-hosted Flagsmith (http://127.0.0.1:8000)
```

---

## Running Tests

### Mocked Unit Tests (No network or live Flagsmith required)
```bash
PYTHONPATH=. .venv/bin/pytest tests/unit -v
```
Observed result: **`27 passed in 0.11s`**.

### Live Integration Tests (Against local self-hosted Flagsmith)
```bash
FLAGSMITH_DEMO_EMAIL="<your-email>" FLAGSMITH_DEMO_PASSWORD="<your-password>" \
  PYTHONPATH=. .venv/bin/pytest tests/integration -v
```
Observed result: **`2 passed in 3.92s`** (verifies full `Pack → Preview → Apply → Verify`, idempotency, `0` persisted identities, stale-preview abort, overlapping segment priority conflict, and `QA` restoration).

---

## Supported Scope & Known Limitations

- **Supported:** Single `STANDARD` feature, same project, two disposable environments (`Development` → allowlisted `QA`), existing shared trait-based segments, boolean `enabled` state, and scalar values (`str`, `int`, `bool`, `null`).
- **Excluded (explicitly rejected):** Production writes, cross-project/cross-instance migration, segment creation/editing, `float` values, multivariate flags, percentage rollouts, identity overrides, and feature dependencies.
- **No automatic rollback or atomicity:** Multiple Flagsmith API writes are not transactional. If a write fails midway, FlagPack stops immediately, re-reads the actual destination state, and displays the before-snapshot alongside the current state for manual recovery.
- **Verification scope:** Passing persona checks verify only the listed synthetic personas at evaluation time. They do not prove correctness for every user or application code path.

---

## Security Considerations

- Flagsmith and Streamlit bind strictly to `127.0.0.1` (`8000`, `8001`, `8501`).
- `FlagsmithClient` enforces a local host allowlist (`localhost`, `127.0.0.1`) and redacts tokens/keys from error messages.
- `.flagpack.json` packages reject secret-like keys and token patterns.
- `.env` files, virtual environments, historical research archives, and local snapshots are excluded via `.gitignore`.

---

## License

Original FlagPack code is licensed under the [MIT License](LICENSE). Self-hosted Flagsmith is an external dependency subject to its upstream license.

## Hackathon Attribution

Created for **Toggle Wars Hackathon — Track 03: Build on open-source Flagsmith**.
