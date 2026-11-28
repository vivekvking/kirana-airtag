# Instructions for coding agents

Read `PROJECT_NOTES.md` before changing this project. It is the shared, persistent
record of requirements, decisions, implementation status, and verification limits.

**Keep `PROJECT_NOTES.md` updated as part of every meaningful change.** Before
finishing work, update the relevant current-state sections and add a dated entry
to the change log describing what changed, why, files affected, validation done,
and any remaining limitations. Record changed requirements, model/API decisions,
environment variables, setup commands, data schemas, user flows, and known issues.
Keep `README.md` in sync when setup or public behavior changes. Do not claim a
test or live-provider check passed unless it actually ran successfully.

Preserve existing user data. Never store API keys, raw audio, credentials, or real
customer messages in documentation, test fixtures, or tracked files. Use synthetic
examples and temporary directories for tests. Runtime data belongs under `data/`.

Project constraints: Python backend; JSON-file persistence; no database or login;
open-weight models only, hosted through OpenRouter with a server-side API key.
Use the existing checkout and UI. Invoice images are uploaded in customer chat
using Qwen3 VL 30B, with catalogue/unit validation, explicitly selectable inventory
suggestions, catalogue-price totals and customer confirmation into received orders.
External message sending remains out of scope.
Stock arithmetic and reservations must remain authoritative Python logic; an LLM
must not invent stock, product variants, quantities, or automatic substitutions.

Run appropriate tests for functional changes (`python3 -m unittest discover -s
tests -v`, plus `node --check static/app.js` for JavaScript). For provider/model
changes, distinguish mocked tests from actual live checks and record both.
