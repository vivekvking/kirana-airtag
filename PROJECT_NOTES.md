# Kirana Agent — living project notes

## Instructions for every AI agent

**Read this file before working and keep it updated whenever you make meaningful
changes.** Update the relevant sections below and append a dated change-log entry
before finishing a task. Describe the change, reason, affected files, tests run,
and outstanding limitations. Do not erase unresolved issues or confuse mocked
tests with live-provider validation. `AGENTS.md` reinforces this instruction.

Never include API keys, real customer details, or raw audio in this document.

## Product goal and scope

A small local demo for an Indian kirana store. A customer types a WhatsApp-style
message or supplies a voice note in Hindi, English, Hinglish, or another language.
The assistant structures the order, matches it to store inventory, checks stock,
and replies with confirmation or clarification questions. The owner sees orders
and manages inventory. Customer replies resolve the same draft, not a new order.

The backend is Python, the browser uses plain HTML/CSS/JavaScript, and durable
state is JSON in `data/`. No login, database, OCR, priced billing, real WhatsApp
integration, external messaging, or deployment has been requested.

## User requirements and accepted decisions

- Models must have published open weights and run through OpenRouter. One
  server-side `OPENROUTER_API_KEY` is used for text, replies, and transcription.
- Text model: `qwen/qwen3.5-35b-a3b`, with strict JSON Schema and local validation.
- Voice model: `openai/whisper-large-v3-turbo` through OpenRouter's dedicated
  `/api/v1/audio/transcriptions` endpoint. Despite its publisher prefix, this
  Whisper checkpoint has open weights (MIT). `openai/whisper-large-v3` is the
  allowed alternative. No local model runtime is part of the final design.
- Local `faster-whisper` was initially implemented, then replaced after the user
  clarified the preference for OpenRouter-hosted voice. Do not reintroduce it.
- Record/upload → hosted transcription → editable text → explicit send → the
  same order flow. Do not automatically submit a transcript as an order.
- Store defaults: generic milk/doodh → full cream milk; toned milk → toned milk;
  generic Maggi → basic Maggi Masala Noodles; Campa → Campa Cola.
- The sample catalogue's default milk brand is Amul, Maggi packet is 70 g, and
  Campa bottle is 500 ml. These are demo store choices, not universal defaults.
- Inventory groups products by category with search and category filtering. Manual
  entry accepts category (including a new free-text category), brand, variant/type/
  pack size, quantity, stock unit, and aliases. Each brand/type is a separate SKU.
  Category, brand, and type can be edited on existing items. New categories are
  created with items; empty standalone categories are not persisted.
- An explicit demo-import button adds Mother Dairy low-fat/high-fat milk, bread,
  and butter. Never silently add sample stock to an existing store.
- Respect explicit brands, variants, and sizes. Do not replace unavailable or
  unknown products without customer agreement. Ambiguous counts need questions.

## Architecture and files

- `app.py`: local standard-library HTTP server, routes, configuration loading.
- `parser.py`: Qwen prompts, schemas, OpenRouter calls, response validation,
  natural-language replies based on server-checked facts.
- `inventory.py`: catalogue matching/defaults, unit conversion, stock accounting,
  inventory updates and adding products, deterministic safe reply fallback.
- `orders.py`: extraction → reconciliation → reply → final stock/revision check
  → atomic save. Handles multi-turn draft conversations.
- `voice.py`: hosted Whisper client, format/size checks, transcript validation.
- `storage.py`: atomic JSON replacement, single-process thread lock, order reads
  and status updates.
- `static/`: customer composer/chat, structured preview, owner inbox, inventory.
- `data/catalog.seed.json`: tracked starter catalogue. Seeds runtime inventory
  only when the latter does not exist; changing seeds never resets user stock.
- `data/catalog.examples.json`: opt-in synthetic example stock; repeated imports
  skip existing SKUs/names and preserve all existing stock and order allocations.
- `data/inventory.json`: ignored runtime catalogue, mutable stock capacity. Products
  now include `category` and `variant` alongside `brand`. Older products gain missing
  metadata from seed SKU defaults or Uncategorized/empty type, preserving stock,
  aliases and all other fields. Metadata migration is saved on catalogue read.
- `data/orders/KR-<uuid>.json`: ignored runtime orders and conversations.
- `tests/`: local validation, API/storage, stock/reservations, conversation, and
  hosted voice-contract tests with mocked provider responses and temporary data.

## Data and business rules

Order JSON includes original message, customer name, timestamps, model, source,
items, language, delivery notes, warnings, fulfilment status, `availability_status`,
`allocations`, `customer_reply`, `reply_source`, `revision`, and `conversation`.
Items retain original phrases and include SKU, canonical name, quantity/unit,
brand, notes, requested name, availability and converted stock quantity/unit.

`availability_status` is `ready` or `needs_clarification`. Only complete, clear,
in-stock orders have allocations. A draft reserves nothing, including available
lines, to avoid partial reservations without agreement. Replies update the same
order ID and include full prior conversation context. Ready or cancelled orders
cannot accept clarification messages; customers start a new order instead.

Available stock = catalogue stock capacity minus allocations from every
non-cancelled order. Active allocations reserve stock; completed allocations
represent consumed stock. Setting available stock adjusts capacity relative to
existing commitments. Cancellation releases active allocations; completed orders
cannot be reopened or cancelled. Duplicate SKU lines are summed before stock
checks. Metric units and dozen-to-piece conversions are supported; incompatible
units or fractional counted products require clarification.

The model runs outside the storage lock. Stock and draft revision are checked
again under the lock before save, preventing concurrent overselling. If inventory
changed during reply generation, a deterministic reply replaces stale model text.
If reply generation fails, a deterministic English fallback is used and recorded.
Atomic files + one process/thread lock are the persistence boundary, not a
cross-process transaction system. Run only one server against this data folder.

## Setup and configuration

Python 3.11+; the final application uses only the standard library. Copy
`.env.example` to `.env` if missing, add `OPENROUTER_API_KEY`, then `python3 app.py`.
Default URL: `http://127.0.0.1:8000`. Server binds to loopback. `.env` is loaded at
startup; environment variables take precedence. Restart after config changes.

Variables: `OPENROUTER_API_KEY`, optional `OPENROUTER_MODEL`, optional
`OPENROUTER_VOICE_MODEL`, and `PORT`. Models have explicit open-weight allowlists.
No model is downloaded locally. Customer audio/text is sent to OpenRouter and its
provider; raw audio is not persisted by the app. Browser recordings stop after 90
seconds. Uploads are capped at 12 MB; duration is not verified server-side.

## API

- `GET /api/config`: configuration flags/model IDs, never API keys.
- `GET /api/orders`: newest-first list; `GET /api/orders/<id>`: one order.
- `POST /api/orders`: message, optional customer_name and source (`text`/`voice`).
- `POST /api/orders/<id>/messages`: customer clarification message for a draft.
- `POST /api/orders/<id>/status`: received/confirmed/packed/completed/cancelled.
- `GET /api/inventory`: catalogue with available and committed quantities.
- `POST /api/inventory`: SKU and desired free `available` quantity.
- `POST /api/inventory/products`: name, category, optional brand/variant, unit,
  available quantity, alias list. Legacy callers default to Uncategorized.
- `POST /api/inventory/metadata`: SKU and category/brand/variant to replace metadata.
- `POST /api/inventory/examples`: empty object; import only missing demo examples.
- Inventory also supports owner-provided category, brand and variant metadata,
  category/search filtering and explicit repeat-safe example import. Existing
  category/variant additions in the workspace were preserved during this work.
- `POST /api/inventory/metadata`: edit SKU category, brand and variant.
- `POST /api/inventory/examples`: import the additional example catalogue without
  replenishing existing SKUs. `data/catalog.examples.json` holds these examples.
- `POST /api/transcribe?language=auto|hi|en&format=...`: raw audio body with MIME
  type, returns transcript for review. No order is created by transcription.

## Verification and remaining limits

- 33 automated tests passed in the final verification on 2026-11-28, including
  existing category/variant extension tests. JavaScript syntax checking passed.
- Live Qwen tests passed using temporary storage: milk/Maggi/Campa canonical
  defaults; toned milk preserved; unclear twin-pack count prompted a question;
  unavailable coriander reported; follow-up removed coriander and resolved Maggi
  without changing the order ID.
- Live hosted Whisper smoke check passed with a public English test recording
  from the official Whisper repository. It returned the expected transcript via
  OpenRouter; no local inference package or model is required. The temporary
  local Whisper environment was removed after switching to hosted transcription.
- Browser verification passed using isolated temporary data: Enter submission,
  ambiguity/out-of-stock reply, clarification on the same order, saved final
  result, and correct inventory reservations (1 L toned milk and 2 Maggi packets).
  Microphone capture and shopper Hindi/Hinglish recordings were not tested.
  Browser QA covered the core flow; additional category UI was not independently
  verified in this task. An existing server on port 8000 was left untouched;
  restart it to load backend changes. Temporary QA servers were stopped.
- No guarantee of Hindi/Hinglish voice accuracy: evaluate recordings from actual
  shoppers, noisy environments, product names, numbers and code-switching.
- Explicit variant/pack-size interpretation and semantically correct SKU matching
  still partly depend on the model. Python verifies stock, count units, direct
  defaults, known SKU IDs, and extracted brands; it is not a complete semantic
  validator of every possible utterance. No automatic fuzzy brand substitutions.
- Reply prose is model-generated and may vary; authoritative item availability,
  warnings, and reservation status are displayed alongside it.
- Historical orders created before inventory allocations were introduced do not
  retroactively reserve stock. Preserve them and do not invent allocations.
- No automatic polling/push updates. Refresh inventory/inbox to read other edits.
- Frontend double-send prevention is local to the page; no API idempotency token.

## Change log

### 2026-11-28 — initial text order demo

Created Python HTTP server, strict Qwen extraction through OpenRouter, customer
message input/order preview, owner inbox/status changes/JSON export, atomic JSON
order persistence, and setup documentation. Initial 11 tests passed. No OCR.

### 2026-11-28 — inventory, conversation, and hosted voice

Added catalogue defaults, owner inventory editing/add-product UI, authoritative
stock checks/reservations, availability replies, clarification conversations,
voice recording/upload and editable transcript. Switched the initial local
Whisper implementation to OpenRouter-hosted open-weight Whisper per user steering.
Added `AGENTS.md` and this living record per the user's documentation requirement.
Affected Python modules, `static/`, seed catalogue, tests, `.env.example` and docs.
Automated and live checks are listed above; keep their status current.

### 2026-11-28 — verification and documentation handoff

Completed live hosted Whisper transcription, live Qwen extraction/clarification,
and browser chat-to-reservation checks with isolated data. Added API tests for
inventory editing, voice returning text without creating orders, and same-ID
clarification updates. Aggregate suite: 33 passing tests. Removed the superseded
local voice environment/dependency and documented hosted-only setup. Preserved
existing concurrent category/variant inventory extensions and recorded their API.


### 2026-11-28 — categorized inventory and manual variant entry

Extended the existing inventory screen with category groups, category filtering,
name/brand/type search, manual category/brand/type entry, metadata editing and
opt-in Mother Dairy low-fat/high-fat milk, bread and butter examples. Added safe
legacy metadata migration and repeat-safe example import, preserving existing
stock and orders. Retained authoritative Python reservations/deduction and added
post-order inventory refresh. Brand-specific known SKUs can override a conflicting
generic default only when their brands agree; no substitute brand is inferred.

Affected inventory.py, app.py, static/index.html, static/app.js, static/style.css,
data/catalog.seed.json, new data/catalog.examples.json, tests/test_inventory.py,
README.md and these notes. Validation: 33 unit/API tests passed using temporary
files and mocked providers; node --check static/app.js passed. Browser checks above
ran against an isolated temporary-data server. No live provider checks ran.
Restarted the existing local app and imported the four requested demo examples
through its API (HTTP 200, 14 total items); existing quantities were preserved.
Category spelling/case is owner-controlled. Empty standalone categories are not
stored. Pack size is descriptive; stock unit remains the authoritative unit and
existing semantic model-matching limits apply.
