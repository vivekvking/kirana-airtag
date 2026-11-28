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
state is JSON in `data/`. Owner invoice-image extraction and customer text demo
invoices with stored inventory prices are in scope. No login, database, real
WhatsApp integration, external messaging, deployment, payment collection or tax
billing integration has been requested.

## User requirements and accepted decisions

- Customer chat accepts invoice images (JPEG/PNG/WebP, 10 MB) alongside text and
  voice, using fixed Qwen3 VL 30B A3B Instruct. Removed the separate owner upload
  panel and saved-run picker; extraction files and compatibility APIs remain.
  Additional images append to an active draft; confirmed chats start anew.
- Adapted the direct multimodal extraction approach from the read-only reference
  `D:/Projects/Invoice_pipeline/extract.ts` and PRD, using this app's schema rather
  than the TypeScript tax-invoice schema. No changes to the reference project.
- Hindi/English/Hinglish source invoices should yield English normalized fields;
  source `language` and exact `original_text` retain provenance. Image-written prices,
  totals, buyer/seller data, invoice numbers and taxes stay outside the extraction
  schema; the order estimate uses catalogue prices and Python arithmetic.
- New extractions automatically receive deterministic catalogue/unit/stock
  validation. Raw extraction remains unchanged; validation.result contains normalized
  items, assigned catalogue SKUs, review warnings, availability and proposed allocations.
  Image chats have submitted=false/status=draft, reserve nothing and stay out of
  the owner inbox until customer Confirm order. Unresolved image drafts cannot
  be confirmed through the chat flow.
- Unmatched lines offer three closest inventory products using name/alias similarity
  with brand/unit bonuses. Customers select a SKU explicitly or undo a choice.
  Keep original extraction, stored selections and all unit/stock checks; never
  automatically substitute. Stale revisions and changes after confirmation fail.
- Image drafts have quote, quote_complete and quote_excluded_lines. Use catalogue
  prices and the existing Decimal/paise quote_order arithmetic. Partial pricing is
  labelled Matched subtotal; missing prices block confirmation. Choices and text
  follow-ups recalculate the estimate. Final stock/price checks and immutable
  issued invoices use the existing customer confirmation route.
- Matching uses exact names/aliases and established store defaults, extracted brands
  and explicit pack-size checks for counted SKUs. No fuzzy substitution or model-based
  inventory decisions. Normalize unit spellings and convert g/kg, ml/L and dozen/piece;
  flag unsupported/incompatible units, fractional counts and unknown products.
  Missing metric units require clarification; missing counted units may use the
  exact SKU's unit (the established store rule). No universal semantic validator.
- Confirmation rechecks live stock under storage.LOCK, preventing overselling.
  Customer chat uses revision checks and returns an existing issued invoice on
  repeat confirmation. Additional chat images append lines rather than deduplicating
  invoice content. The legacy owner confirmation API retains its image-hash
  deduplication behavior. Order provenance is preserved through draft follow-ups.
- Per-run metadata includes model, prompt version, image hash/MIME/size, elapsed
  milliseconds, provider-reported token usage/cost, output_language and explicit
  validation_status=ready/needs_review (legacy not_validated runs can be rechecked).
  Validation includes version, checked_at, per-line issues/corrections and result.
  Unknown metrics remain null, not guessed. Saved confirmed runs include order_id.
- Models must have published open weights and run through OpenRouter. One
  server-side `OPENROUTER_API_KEY` is used for text, replies, and transcription.
- Text model: `qwen/qwen3.5-35b-a3b`, with strict JSON Schema and local validation.
- Voice model: `openai/whisper-large-v3-turbo` through OpenRouter's dedicated
  `/api/v1/audio/transcriptions` endpoint. Despite its publisher prefix, this
  Whisper checkpoint has open weights (MIT). `openai/whisper-large-v3` is the
  allowed alternative. No local model runtime is part of the final design.
- Local `faster-whisper` was initially implemented, then replaced after the user
  clarified the preference for OpenRouter-hosted voice. Do not reintroduce it.
- Updated voice flow: record → explicit Send voice (or automatic stop at 90 seconds),
  or upload → hosted transcription → immediate draft extraction. No transcript is
  shown in the customer chat/composer. Voice bubbles offer session-only playback;
  raw audio remains in browser memory and is never persisted by the app.
- Customer replies are brief (model replies capped at 60 words / 420 characters,
  prompted for two short sentences). Missing products are stated upfront, followed
  by one short question; do not recap available items or explain draft/reservation
  internals. The customer preview no longer repeats the yellow warning box.
  Full structured warnings remain in saved data and the owner inbox.
- Extraction warnings describe current unresolved issues only, not removed products
  or variants the customer already accepted; resolved changes belong in history.
- Customer UI is now a conversation, without customer name/list form or samples.
  Clarifications happen in chat; the right pane previews items and prices.
  Explicit Confirm order creates the order, reserves stock and posts a text invoice.
- Sample SKU prices are demo values in INR per authoritative stock unit, editable
  in inventory. Missing prices block confirmation. No model-generated pricing.
  No additional tax/delivery charge is applied; this is a demo invoice, not a tax
  billing integration. Price edits do not modify already-issued invoices.
- Store defaults: generic milk/doodh → full cream milk; toned milk → toned milk;
  generic Maggi → basic Maggi Masala Noodles; Campa → Campa Cola.
- The sample catalogue's default milk brand is Amul, Maggi packet is 70 g, and
  Campa bottle is 500 ml. These are demo store choices, not universal defaults.
- Inventory groups products by category with search and category filtering. Manual
  entry accepts category (including a new free-text category), brand, variant/type/
  pack size, quantity, stock unit, and aliases. Each brand/type is a separate SKU.
  Category, brand, and type can be edited on existing items. New categories are
  created with items; empty standalone categories are not persisted.
- The demo-import catalogue includes 47 optional sample SKUs: milk/bread/butter,
  vegetables, fruit, paneer/curd/other dairy, chocolates/snacks, multiple cold-drink
  brands, whey/plant protein and protein foods, and three protein-bar flavours.
  All quantities/prices/pack sizes are synthetic demo choices, not verified current
  market prices or brand pack specifications. Only import on user request/button.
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
- `invoices.py`: standard-library Qwen3 VL image client, same extraction schema,
  JSON run persistence, validation/revalidation, confirmation, metrics and Python CLI.
- `invoice_validation.py`: deterministic matching, unit normalization/conversion,
  per-line alerts/corrections and authoritative stock reconciliation.
- `static/invoices.js`, `static/invoices.css`: customer image attachment/bubble,
  suggested-product selection/undo and shared customer order preview.
- `data/invoice_extractions/IX-<uuid>.json`: ignored extraction runs; raw images
  and provider payloads are not persisted. Every run has a unique ID; repeated
  uploads share an image SHA-256 for comparison without overwriting results.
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

`availability_status` is `ready` or `needs_clarification`. Customer chat drafts
also have `submitted: false`, `status: draft`, `quote` (or null), and no allocations,
even when ready. Drafts remain editable until confirmed. They are persisted under
the same JSON orders folder for conversation recovery and filtered out of the
owner inbox until confirmed. Customer confirmation rechecks revision, current stock
and price under the lock; successful confirmation sets submitted=true/status=received,
saves allocations and an immutable invoice snapshot. Retries return the existing
invoice without duplicate allocations. Changed prices produce an updated quote
requiring confirmation again; insufficient stock sends a chat clarification.

Legacy immediate-reservation `POST /api/orders` and its existing Python call contract
are retained for compatibility and tests; customer UI uses `POST /api/chats` instead.
Old orders, allocations and conversation history are preserved and not invoiced
retroactively. Confirmed/cancelled chats cannot be amended; start another chat.
Inventory price is numeric INR per stock unit with at most two decimals, nullable
for unknown items, with price_source=demo/owner. Quotes/invoices include INR currency,
lines with SKU/name/brand/type, converted stock quantity/unit, integer rate_paise and
amount_paise, total_paise and demo disclosure. Invoices add number and issued_at.
Decimal ROUND_HALF_UP rounds each line before summing; no LLM arithmetic.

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
`OPENROUTER_VOICE_MODEL`, and `PORT`. Invoice images use fixed
`qwen/qwen3-vl-30b-a3b-instruct`; legacy OPENROUTER_INVOICE_MODEL is ignored.
Models have explicit open-weight allowlists.
No model is downloaded locally. Customer audio/text is sent to OpenRouter and its
provider; raw audio is not persisted by the app. Browser recordings stop after 90
seconds. Uploads are capped at 12 MB; duration is not verified server-side.

## API

- `POST /api/chat-images?order_id=<optional-active-draft-id>`: raw image -> saved
  run and customer draft with validation, suggestions and priced estimate. Draft
  revision is checked after the vision call before appending lines.
- `POST /api/orders/<id>/invoice-selection`: one-based line, catalogue sku (or null
  to undo), revision. Edits only an active image draft under the storage lock.
- `/api/orders/<id>/confirm` revalidates image raw draft and approved selections
  before reserving stock. Changed prices require confirmation of an updated quote.
- `POST /api/invoice-extractions`: raw image body; HTTP 201 saved run with validation.
  Only 30B Instruct is accepted (legacy model query supported only for this slug). Signature and
  10 MB size checks precede the provider call. Signature checks do not fully decode
  or verify image integrity; malformed images can still be rejected upstream.
- `GET /api/invoice-extractions`, `GET /api/invoice-extractions/<id>`: saved runs.
  `/api/config` now exposes invoice model choices/default and upload size limit.
- `POST /api/invoice-extractions/<id>/validate`: `{}` revalidates raw extraction.
- `POST /api/invoice-extractions/<id>/confirm`: `{}` revalidates and adds one
  received order per image hash; `{run, order, created}`, HTTP 201/200 respectively.
- Invoice OpenRouter requests use `/api/v1/chat/completions` with base64 image_url,
  temperature 0, 8192 maximum output tokens, JSON-object mode and the shared schema
  in the prompt. Existing local schema checks reject malformed outputs. Deterministic
  catalogue/unit validation follows; no second LLM pass or fallback model is used. Server
  provider timeout is 180 seconds; browser abort is 210 seconds including upload.
- `GET /api/config`: configuration flags/model IDs, never API keys.
- `GET /api/orders`: newest-first list; `GET /api/orders/<id>`: one order.
- `POST /api/chats`: message and source; confirmation-required customer draft.
- `POST /api/orders/<id>/confirm`: reviewed revision; stock/price check and text invoice.
- `POST /api/orders` (legacy immediate reservation): message, optional customer_name and source (`text`/`voice`).
- `POST /api/orders/<id>/messages`: customer clarification message for a draft.
- `POST /api/orders/<id>/status`: received/confirmed/packed/completed/cancelled.
- `GET /api/inventory`: catalogue with available and committed quantities.
- `POST /api/inventory`: SKU and desired free `available` quantity.
- `POST /api/inventory/products`: name, category, optional brand/variant, price per stock unit, unit,
  available quantity, alias list. Legacy callers default to Uncategorized.
- `POST /api/inventory/metadata`: SKU plus category/brand/variant/price; omitted fields preserved.
- `POST /api/inventory/examples`: empty object; import only missing demo examples.
- Inventory also supports owner-provided category, brand and variant metadata,
  category/search filtering and explicit repeat-safe example import. Existing
  category/variant additions in the workspace were preserved during this work.
- `POST /api/inventory/metadata`: edit SKU category, brand and variant.
- `POST /api/inventory/examples`: import the additional example catalogue without
  replenishing existing SKUs. `data/catalog.examples.json` holds these examples.
- `POST /api/transcribe?language=auto|hi|en&format=...`: raw audio body with MIME
  type, returns internal transcript. No order is created by transcription alone;
  customer UI immediately sends the transcript to the draft flow without displaying it.

## Verification and remaining limits

- Customer chat image integration, suggestions and totals: no tests or provider
  checks run, per the user's hackathon preference. Ranking is lexical and does
  not establish product equivalence; confirm brand, pack size and stock unit.
- 45 automated tests passed after concise-chat changes on 2026-11-28. JavaScript
  syntax checking passed. These are the upstream author's recorded results, not a
  rerun after the local merge. Providers are mocked in the automated suite.
- Latest validation/confirmation and fixed-30B changes: no automated tests, live
  provider checks or browser confirmation actions run, per the user's hackathon
  instruction to skip tests. Existing invoice fixtures/assertions updated for the
  new 30B/validated result behavior but not executed. Historical results below
  predate these changes. Basic deterministic matching may require owner aliases
  for unfamiliar wording; it is not proof of handwriting/translation accuracy.
- New invoice feature: 46 automated tests passed (33 existing + 13 new) using
  temporary storage, synthetic image bytes and mocked providers. Both JavaScript
  files passed `node --check`; CLI help ran. These ran before the user requested
  no further tests for the hackathon. No live Qwen3 VL or browser extraction QA
  was run; Hindi/Hinglish handwriting accuracy and live provider JSON-mode
  support still need the user's local testing. Do not rank model accuracy based
  on mocked tests or latency. Existing historical checks below concern prior flows.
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
- Reply prose is model-generated and may vary within the enforced length limit;
  the customer preview shows authoritative item availability and order state. Full
  warnings are retained in owner details and persisted JSON.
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

### 2026-11-28 — chat-first ordering, voice bubbles, confirmation and text invoice

Replaced the customer form/name/samples with a WhatsApp-like chat and compact text/
voice composer. Recording has an active indicator, elapsed timer, animated bars,
Send voice and Cancel. Uploaded/sent audio transcribes directly into an editable
order preview; customer chat shows audio notes without transcripts. Audio playback
uses temporary browser blob URLs only; persisted source=voice hides transcript on
refresh, when playback is unavailable. Clarification and ready replies appear in
chat. The customer explicitly confirms before stock is reserved or the order
appears in the owner inbox. Confirmation returns a readable text invoice in chat.

Added stored, editable demo/store unit prices, quote snapshots and authoritative
Decimal/paise invoice arithmetic. Seed/example products gain demo prices without
resetting inventory or replacing existing prices. Unknown items need an owner price.
Confirmation checks revision, price and availability under the lock, is repeat-safe,
and requires re-review when prices change. Existing legacy API behavior/data remains
compatible. No environment variables or dependencies added.

Files: orders.py, inventory.py, storage.py, app.py, static/index.html, static/app.js,
static/style.css, data/catalog.seed.json, data/catalog.examples.json,
tests/test_chat.py, tests/test_orders.py, README.md and PROJECT_NOTES.md.
Validation: 42 unit/API tests passed with mocked providers and temporary data;
node --check static/app.js passed. Live OpenRouter browser checks ran with isolated
  temporary storage: a text milk/Maggi order previewed ₹98, confirmation created
  its text invoice; a synthetic generated M4A voice note automatically became a
  two-Maggi draft with an audio bubble and no transcript; an over-stock edit elicited
  an in-chat clarification; the same chat resolved to two packets, confirmed at ₹30,
  and recovered its receipt after refresh. These used real hosted Whisper and Qwen,
  separate from the mocked tests. Screenshot: ignored output/chat-invoice.jpg.
  No real customer data or microphone recording was used. Temporary QA storage and
  synthetic audio were removed. The main local server was restarted for the UI.
Limitations: recording animations indicate capture state rather than measuring
amplitude; microphone device capture needs manual testing. Browser audio is not
retained after refresh. No tax/payment integration, no actual customer messaging.


### 2026-11-28 — concise chat replies and cleaner preview

Removed the repeated yellow warning box from the customer order preview per the
user's screenshots. Kept structured warnings in JSON and the owner inbox. Updated
reply prompting to lead with unavailable items, ask one brief actionable question,
and omit greetings, catalogue jargon, available-item recaps and draft explanations.
Added a 60-word/420-character validation cap; oversized model replies fall back to
short Python-generated stock/quantity facts. Fallbacks and confirmation stock-change
messages now lead with shortages. Shortened the ready-to-confirm message.
Extraction now explicitly drops warnings for customer-removed products and accepted
variants so historical explanations do not keep an otherwise resolved draft blocked.

Affected parser.py, inventory.py, orders.py, static/app.js, tests/test_chat.py,
README.md and these notes. Validation: all 45 unit/API tests passed with mocked
providers/temporary files, plus node --check static/app.js. Added coverage for
missing-item-first replies, no available-item recap, zero stock, oversized generated
replies, and resolving removed items. Live Qwen checks used synthetic requests:
missing paneer/potatoes were stated upfront; removing them produced a ready Maggi
quote with zero warnings. Tightened the final prompt after an initial reply asked
for brands; a follow-up live reply check returned exactly "We don't have paneer or
potatoes. Remove them and continue?" No new voice or browser capture checks ran.
The local app was restarted to load the changes.
Existing chat history is preserved; new reply behavior applies to future messages.

### 2026-11-28 — broader demo inventory

Added 43 requested products to data/catalog.examples.json and imported them into
the running app through POST /api/inventory/examples. Inventory now has 57 products.
Categories cover vegetables (aloo/pyaz/tomato/cucumber), five fruits, paneer/curd/
cheese/chaas/lassi/ghee, four chocolates, seven snacks, seven drinks, seven protein
foods/powders and three protein bars. Products have sample stock, INR unit prices,
explicit variants/pack sizes and aliases; no nutritional claims or new automatic
substitutions. All existing SKU stock capacities were compared before/after import
and preserved. No order data was modified.

Updated the import success text in static/app.js and public catalogue description
in README.md. Runtime changes belong in data/inventory.json. Validation: live local
inventory API returned 43 added / 57 total; all pre-existing stock values preserved;
45 automated tests passed; node --check static/app.js passed. No live-model, market
price, pack-specification, or browser checks ran for this data expansion. New
installations can import the expanded examples with Add demo examples; repeated
imports retain existing stock. Existing conversations retain their history and
need a new message to re-evaluate newly available products.

### 2026-11-28 — owner handwritten invoice extraction

Implemented a Python direct-image extraction flow based on the TypeScript
Invoice_pipeline reference, adapted to the existing Kirana extraction schema.
Added selectable Qwen3 VL 8B/30B/235B Instruct models and same-image comparison
inside Owner inbox per user steering, with persisted runs, original source
phrases, English normalized output, timing/tokens/reported cost, and JSON export.
Added raw-image API routes/config, a Python CLI, ignored run storage and an optional
invoice default model variable. Images are not saved; extraction never writes
orders or stock. Validation beyond mechanical boundary checks remains deferred.
Updated AGENTS.md to reflect the user's newly authorized image-extraction scope.

Affected invoices.py, app.py, static/index.html, static/app.js, new static/invoices.js
and static/invoices.css, tests/test_invoices.py, .env.example, .gitignore and docs.
Validation: 46 mocked tests and JS syntax checks passed before the user asked to
skip further testing; no live-provider or browser-extraction checks performed.
At the user's request, reused the reference project's OpenRouter key in this
checkout's ignored .env without displaying it. Local launch requested; no push.

### 2026-11-28 — invoice validation, received orders and fixed 30B

Added deterministic catalogue/unit validation after extraction and a recheck action
for older runs. Normalizes compatible quantities into stock units, retains original
extraction, and alerts on unknown products, unclear/incompatible units or stock.
Added owner confirmation into received orders, current-stock recheck under lock,
same-image duplicate protection, draft/no-reservation handling for unresolved items,
and links back to received orders. Preserved invoice provenance across follow-ups.
Fixed new image extraction to Qwen3 VL 30B; removed selection/comparison UI and CLI
model option. Kept legacy saved extractions. No extra validation LLM calls.

Affected invoice_validation.py, invoices.py, inventory.py, orders.py, app.py,
static/invoices.js, static/invoices.css, static/index.html, static/app.js,
tests/test_invoices.py, .env.example, AGENTS.md and docs. Existing tests were
adapted but not executed; skipped tests and live/browser confirmation per user
instruction. Restart local server for these backend changes. Nothing pushed.

### 2026-11-28 — integrate latest upstream customer chat/voice work

Fast-forwarded main from 1686d52 to origin/main 702fdf3 (customer chat/voice,
explicit customer confirmation, inventory prices and demo text invoices), then
reapplied the uncommitted owner invoice work. Resolved content conflicts in app.py,
README.md and these notes by retaining both feature sets. Preserved customer chat
routes/confirm_order imports, owner extraction/validation/confirmation routes,
invoice provenance, the catalogue matcher hook and owner UI integration. Incoming
catalogue, inventory, order data and upstream tests were retained as fetched.

Local work remains uncommitted; recovery stash named
codex/pre-pull-invoice-work-2026-11-28 is retained. No push. Inspected the combined
routes, matching/reservation logic and frontend integration and checked for
conflict markers/unmerged entries. No automated or live-provider tests run, per
the user's hackathon preference. Restarted the existing local server to load the
merged backend; invoice and chat flows still require the user's manual testing.

### 2026-11-28 — prepare owner invoice changes for repository publication

At the user's request, prepared the owner invoice extraction, catalogue/unit
validation, received-order confirmation and fixed-30B UI changes for commit/push.
Integrated the additional upstream inventory commit f52d493 and preserved both
change histories when resolving the notes conflict. Existing expanded inventory
and customer chat/voice behavior remain intact. Credentials, logs and extraction
runtime files are excluded. No new tests run, following the user's preference.

### 2026-11-28 — customer chat image orders, suggestions and totals

Moved image upload from Owner inbox into the customer chat composer per user
steering, removing the owner panel and its explanatory text. Images appear as
chat bubbles and append extracted lines to the active draft. Added deterministic
top-three catalogue suggestions, explicit selection/undo, unit/stock revalidation
and catalogue-priced INR estimates with clearly labelled partial subtotals.
Image replies and confirmation share the existing customer preview, revision
checks, stock reservations, owner received inbox and issued text invoice. Persist
raw draft/selection/validation metadata for recovery and follow-up context; retain
earlier extraction run files and API compatibility. No raw images are persisted.

Affected invoice_validation.py, invoices.py, orders.py, app.py, static/app.js,
static/invoices.js, static/invoices.css, static/index.html, AGENTS.md and docs.
No tests or live model checks run, following the user's hackathon preference.
Restarted the local server and opened the updated customer chat. The user then
authorized committing and pushing these changes; local order data is excluded.
