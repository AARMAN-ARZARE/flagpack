# FlagPack — Final 2-Minute Demo Script

**Target Duration:** ~2 minutes (adjust if official portal specifies a shorter limit)  
**Pre-flight Check:**
- Self-hosted Flagsmith running on `http://127.0.0.1:8000`
- FlagPack Streamlit running on `http://127.0.0.1:8501`
- `QA` fixture reset via **Demo Rehearsal Reset (QA Fixture Only)** so `QA` starts at `1 / 3` passing
- No tokens, passwords, or unrelated tabs visible on screen

---

### 0:00–0:15 — Opening Hook & Problem
- **Screen:** FlagPack landing page (`http://127.0.0.1:8501`, disconnected or just connected) + brief mention of Flagsmith issue `#7072`.
- **Say:**
  > "Moving a feature flag from Development to QA often means recreating segment overrides by hand—and a green toggle alone doesn't tell you whether your intended users actually get the right flag value. Flagsmith issue #7072 highlights this exact pain. FlagPack solves it with one workflow: Pack, Preview, Apply, and Verify."

### 0:15–0:35 — Connect & Pack (`Development`)
- **Screen:** Connect in sidebar (`CONNECTED v2.295.2`), show `1. Pack` with `flagpack-demo` / `Development` / `premium_checkout` and the 3 synthetic personas (`premium`, `free`, `staff`). Click **Pack Source Feature**.
- **Say:**
  > "FlagPack connects to our self-hosted Flagsmith instance. We pack `premium_checkout` from Development—capturing its default OFF state, its priority-ordered `premium` and `staff` overrides, and three synthetic test personas into a secret-free JSON package."

### 0:35–1:00 — Preview & Pre-Transfer Verification (`QA` fails `2/3`)
- **Screen:** Scroll to `2. Preview`, click **Preview Destination Diff (Read-Only)** and **Verify Destination Before Transfer**.
- **Say:**
  > "Next, we preview against our disposable QA environment—completely read-only. FlagPack shows the exact before-and-after changes for each segment. When we verify QA right now using Flagsmith's real evaluation API, only 1 of 3 checks passes: `free` passes, while `premium` and `staff` fail."

### 1:00–1:25 — Confirm & Apply
- **Screen:** Scroll to `3. Apply`, check the confirmation box, click **Apply Changes to Destination**.
- **Say:**
  > "After explicit confirmation, FlagPack checks that QA hasn't changed since our preview, applies the 2 segment-override updates sequentially, and re-reads QA to confirm the actual state."

### 1:25–1:45 — Post-Transfer Verification (`1/3 → 3/3`)
- **Screen:** Scroll to `4. Verify`, click **Verify Destination Personas Now**. Show `Before Transfer: 1 / 3`, `After Transfer: 3 / 3`, `Resolved: 2`, and the 3 green `PASS` rows.
- **Say:**
  > "Now we re-verify the same synthetic personas through Flagsmith. All 3 checks pass—a live improvement from 1/3 to 3/3. This verifies these specific personas at evaluation time, not every possible user."

### 1:45–2:00 — Safeguards, Open Source & Closing
- **Screen:** Show `README.md` and `pytest` output (`27` unit + `2` live integration tests).
- **Say:**
  > "FlagPack keeps credentials out of packages, restricts writes to allowlisted disposable environments, and ships with unit and live integration tests under the MIT License. Move feature flags, not uncertainty."
