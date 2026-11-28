# Kirana Order Desk

A local Python demo for typed or spoken grocery orders, inventory matching,
customer clarification conversations, and a store-owner inbox. All durable state
is JSON. No authentication, database, OCR, or actual WhatsApp sending.

Read [PROJECT_NOTES.md](PROJECT_NOTES.md) for current decisions and limitations.
**Every coding agent must read and update that file when making changes**;
[AGENTS.md](AGENTS.md) makes this an explicit project instruction.

## Run

Python 3.11+; no packages or local model installation required.

```bash
# First-time setup only, if .env does not exist:
cp .env.example .env
# Edit .env and set OPENROUTER_API_KEY.
python3 app.py
```

Open http://127.0.0.1:8000. Restart after configuration changes. Environment
variables take precedence over `.env`. Set `PORT` to use another port.

## Models — all hosted through OpenRouter

- **Orders and replies:** `qwen/qwen3.5-35b-a3b` (open-weight Apache-2.0).
- **Voice transcription:** `openai/whisper-large-v3-turbo` (open-weight MIT).
  The publisher name does not mean it is a proprietary model.
- Both use the same server-side `OPENROUTER_API_KEY`. Optional variables:
  `OPENROUTER_MODEL`, `OPENROUTER_VOICE_MODEL`, `PORT`.
- Text alternatives: `qwen/qwen3-32b`, `qwen/qwen3-30b-a3b-instruct-2507`.
  Voice alternative: `openai/whisper-large-v3`. Unknown model IDs are rejected.
- No local Whisper runtime or browser speech-recognition API is used. Audio and
  text are sent to OpenRouter and its selected inference provider. Raw audio is
  not saved by this application.

Model references: [Qwen](https://huggingface.co/Qwen/Qwen3.5-35B-A3B),
[Whisper](https://huggingface.co/openai/whisper-large-v3-turbo),
[OpenRouter transcription API](https://openrouter.ai/blog/tutorials/transcription-on-openrouter/).

## Customer flow

1. Type a message, choose a sample, record a voice note, or upload audio.
2. For voice, check/edit the transcript before sending. No order is created until
   you press **Enter** or **Create order**. **Shift + Enter** adds a line.
3. The assistant matches catalogue products and checks current stock.
4. Clear, in-stock orders reserve inventory and appear in the owner inbox.
5. Unavailable items, unknown products, or unclear quantities produce a draft and
   a reply asking a specific question. Reply in the same input to update that
   draft. **Start a new order** begins a separate conversation.
6. Drafts can be resumed from the owner inbox with **Reply as customer**; the
   active draft also survives a browser refresh within the same tab.

Generic **milk → full cream milk**, **toned milk → toned milk**, **Maggi → basic
Maggi**, **Campa → Campa Cola**. The seed catalogue uses Amul milk, 70g Maggi
packets, and 500ml Campa bottles as store defaults. Explicitly requested brands,
variants and pack sizes must be respected. Unknown products require clarification
rather than silent fuzzy substitutions. Prices/totals/taxes are not invented.

Voice supports WAV, MP3, FLAC, M4A, OGG, WebM and AAC where supported by the
upstream provider. Recordings stop after 90 seconds; uploads are limited to 12 MB.
Upload duration is not measured server-side. Microphone recording requires a
supported browser and microphone permission; audio upload is the fallback.
Hindi/English transcription and Hinglish code-switching need real shopper tests.
No speech model guarantees perfect product-name or quantity recognition.

## Owner flow and inventory

Use **Owner inbox** to inspect original messages, structured items, review
questions, assistant replies, JSON and fulfilment status. Statuses are received,
confirmed, packed, completed and cancelled. Drafts cannot move to fulfilment
until the customer resolves all outstanding issues. Completed orders cannot be
cancelled/reopened; cancelled orders cannot be reopened.

Use **Inventory** to browse all items grouped by category, search by name/brand/type,
and filter by category. **Add an item manually** accepts a name, category, optional
brand and type/variant/pack size, stock unit, quantity and aliases. Type a new
category directly in the category field to create it with the item. Save each
brand/type combination as a separate item. Existing items have **Edit category,
brand & type** and **Set available** controls.

**Add demo examples** imports Mother Dairy low-fat/high-fat milk, whole wheat bread
and Amul butter into Dairy & bread. This is opt-in sample stock; adjust quantities
to your shelves. Repeating the import never replenishes or replaces existing items.
Existing starter items are categorized automatically without changing their stock;
other legacy items appear under Uncategorized until edited.
Coriander starts out of stock to demonstrate unavailable replies.
Products also support category, brand and variant fields, searchable category
groups, and an explicit example-catalogue import that does not replenish stock.
`data/catalog.seed.json` seeds `data/inventory.json` on first use only. Later seed
changes do not overwrite your runtime inventory.

An order with any unresolved line reserves **nothing**. A ready order reserves
all its quantities atomically. Duplicate SKU lines are summed before stock checks.
Cancelling an active order releases its allocation. Completed allocations stay
consumed. Inventory's **Set available** updates free stock relative to existing
commitments, preserving order allocations. Refresh the inbox/inventory for other
edits; there is no background polling/push. Legacy orders without allocations do
not retroactively affect inventory.

## Persistence and API

- `data/inventory.json`: runtime catalogue/stock capacity (Git-ignored).
- `data/orders/KR-<uuid>.json`: order + conversation + allocations (Git-ignored).
- One server process only. Atomic JSON replacement and a thread lock protect
  writes; final reconciliation checks stock and draft revision after model calls.
- Model-generated replies fall back to explicit server templates if generation
  fails or stock changes while a response is being written. No proprietary fallback.

API:

- `GET /api/config`, `GET /api/orders`, `GET /api/orders/<id>`
- `POST /api/orders`: `{ "message": "1 Campa", "customer_name": "Aditi", "source": "text" }`
- `POST /api/orders/<id>/messages`: `{ "message": "Remove the coriander" }`
- `POST /api/orders/<id>/status`: `{ "status": "packed" }`
- `GET /api/inventory`
- `POST /api/inventory`: `{ "sku": "campa-cola", "available": 10 }`
- `POST /api/inventory/products`: name, category, brand, variant, unit, available, aliases
- `POST /api/inventory/metadata`: sku, category, brand, variant (save all three metadata fields)
- `POST /api/inventory/examples`: `{}` imports missing demo examples without resetting stock
- `POST /api/inventory/metadata`: SKU, category, brand, variant
- `POST /api/inventory/examples`: repeat-safe import of additional demo products
- `POST /api/transcribe?language=auto|hi|en&format=wav`: raw audio body with its
  Content-Type. Returns text, language, model and needs_confirmation.

## Verification

```bash
python3 -m unittest discover -s tests -v
node --check static/app.js
```

Tests use mocked providers and temporary files. Live-provider and browser results
are recorded separately in `PROJECT_NOTES.md`. Keep this unauthenticated local
demo bound to loopback. There is no external message delivery or priced billing.
