# Kirana Order Desk

A local Python demo for typed or spoken grocery orders, inventory matching,
customer clarification conversations, and a store-owner inbox. All durable state
is JSON. Includes owner invoice-image extraction. No authentication, database,
or actual WhatsApp sending. Customer text invoices use stored demo/store prices.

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

1. Chat directly with the store: type a message or tap **Voice** to record.
2. While recording, a red indicator, animated bars and timer show capture is active.
   Tap **Send voice** to send, or **Cancel** to discard. Uploading a voice note also
   sends it directly. Voice notes appear as audio bubbles; transcripts stay hidden.
3. Voice is transcribed through OpenRouter and immediately structures a draft on
   the right. Clarification questions and customer answers stay in the chat.
4. Review the items and stored prices in **Order preview**. Send more messages to
   change the list, then press **Confirm order**. Drafts reserve no stock.
5. Confirmation checks stock and prices again, reserves stock, creates the order
   in the owner inbox, and posts a formatted text invoice in chat. If prices change,
   review the updated total and confirm again. No invoice image is generated.
6. **New chat** begins a separate order. The current chat/receipt survives refresh
   in the same browser tab. Voice playback lasts only for the current page session;
   audio is never saved to disk by the application. Internal transcripts are saved
   as conversation context but never displayed in customer voice bubbles.

Clarification replies stay short: unavailable products are mentioned first, followed
by a brief question such as “Remove them and continue?” The customer preview shows
items and prices without a duplicate warning box; detailed warnings remain available
in the owner inbox. Previously saved chat messages are preserved.

Generic **milk → full cream milk**, **toned milk → toned milk**, **Maggi → basic
Maggi**, **Campa → Campa Cola**. The seed catalogue uses Amul milk, 70g Maggi
packets, and 500ml Campa bottles as store defaults. Explicitly requested brands,
variants and pack sizes must be respected. Unknown products require clarification
rather than silent fuzzy substitutions. Prices and totals come from Python and stored inventory prices, never the model.

Voice supports WAV, MP3, FLAC, M4A, OGG, WebM and AAC where supported by the
upstream provider. Recordings stop after 90 seconds; uploads are limited to 12 MB.
Upload duration is not measured server-side. Microphone recording requires a
supported browser and microphone permission; audio upload is the fallback.
Hindi/English transcription and Hinglish code-switching need real shopper tests.
No speech model guarantees perfect product-name or quantity recognition.

## Invoice images in customer chat

Use **Upload invoice image** below the customer chat composer to send a
JPEG, PNG or WebP (up to 10 MB). The image appears as a chat message and its items
are extracted into the same order preview. Additional images append lines to the
active draft; images sent after a confirmed order start a new chat. Images use
[Qwen3 VL 30B A3B Instruct](https://openrouter.ai/qwen/qwen3-vl-30b-a3b-instruct)
through the existing server-side `OPENROUTER_API_KEY`. Model selection and comparison
have been removed. Each request can take up to three minutes. The legacy
`OPENROUTER_INVOICE_MODEL` variable is ignored; this flow always defaults to 30B.
No Gemini dependency. The Python CLI is also available:
`python invoices.py path/to/invoice.jpg`. It prints/saves an extraction run without
creating a customer chat.

Hindi, English and Hinglish invoice lines map into the existing extraction schema:
`language`, `items` (`name`, `original_text`, `quantity`, `unit`, `brand`, `notes`,
`sku`), `delivery_notes`, and `warnings`. Normalized fields are requested in English;
`language` identifies the source language and `original_text` preserves the written
phrase. Raw extracted `sku` stays null; validation assigns only catalogue SKUs.
Bill numbers, GST, buyer/seller fields and image-written prices/totals are outside
the extraction schema. Order prices and totals come from the inventory catalogue.

Results include model, prompt version, image SHA-256, timing and provider-reported
tokens/cost (unknown metrics remain null). These remain in saved extraction JSON.
Active image chats survive refresh in the same tab, like text chats; image previews
are available only in the original browser session. Raw images remain in memory during processing
and are not saved by the app; the image is sent to OpenRouter and its provider.

Runs are saved separately under ignored `data/invoice_extractions/IX-<uuid>.json`.
Extraction automatically checks exact catalogue names/aliases and existing store
defaults, respecting extracted brands. It normalizes unit spelling and compatible
quantities to catalogue stock units (e.g. 500 grams → 0.5 kg; 1 dozen eggs → 12 pieces).
Missing weight/volume units, incompatible units, fractional counted products,
unknown/ambiguous products and conflicting explicit pack sizes are flagged.
Original image extraction stays unchanged in its run record. Unmatched lines offer
the three closest inventory products ranked by name/alias similarity, showing
brand, pack size, unit, stock and price. Select a product to accept it; **Undo choice**
restores the original line. Nothing is substituted automatically. Selections keep
the written quantity/unit, so incompatible units still require clarification.

The itemized INR estimate uses the same Python price calculation as customer text
orders. Unpriced/unresolved lines are excluded from a clearly labelled **Matched
subtotal**, with their line numbers shown. The full order total appears once every
line can be priced. Missing catalogue prices are never guessed.

Chat replies can change or remove items. **Confirm order** is available only when
all items, quantities, units, stock and prices are resolved. Confirmation rechecks
revision, stock and prices, reserves inventory and saves a received order with a
fixed text invoice. Changed prices require review and confirmation again. Drafts
stay out of Owner inbox and reserve nothing. The owner upload panel and saved-run
picker have been removed; earlier extraction files remain available through the
compatibility APIs below. Handwriting accuracy and product equivalence still need
human review.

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

**Add demo examples** imports a broad demo catalogue: Mother Dairy milk, bread,
butter, paneer, curd and other dairy; potatoes/aloo, onions/pyaz, tomatoes; fruit;
chocolates, biscuits and snacks; multiple cold-drink brands; whey/plant protein,
soy chunks, roasted chana, peanut butter and protein bars. Products include sample
quantities, demo prices and English/Hindi/Hinglish aliases. Packet/bottle/bar stock
counts refer to the exact displayed pack size. Generic protein requests need a type
or flavour choice; no automatic substitution is configured. This is opt-in sample stock; adjust quantities
to your shelves. Repeating the import never replenishes or replaces existing items.
Existing starter items are categorized automatically without changing their stock;
other legacy items appear under Uncategorized until edited.
Coriander starts out of stock to demonstrate unavailable replies.
Products also support category, brand and variant fields, searchable category
groups, and an explicit example-catalogue import that does not replenish stock.
`data/catalog.seed.json` seeds `data/inventory.json` on first use only. Later seed
changes do not overwrite your runtime inventory.

An order with any unresolved line reserves **nothing**. A customer-confirmed order reserves
all its quantities atomically. Duplicate SKU lines are summed before stock checks.
Cancelling an active order releases its allocation. Completed allocations stay
consumed. Inventory's **Set available** updates free stock relative to existing
commitments, preserving order allocations. Refresh the inbox/inventory for other
edits; there is no background polling/push. Legacy orders without allocations do
not retroactively affect inventory.

Sample catalogue products have clearly marked **demo prices** in rupees per stock
unit (e.g. ₹68/L full cream milk, ₹15/packet Maggi). Set real prices under Inventory
→ **Edit category, brand & type** → **Price**, or set a price when adding an item.
Unknown legacy products have no assumed price and cannot be confirmed until priced.
Invoices snapshot quantities, unit rates and rounded line amounts in integer paise.
This demo applies no additional tax or delivery charge and does not take payments.

## Persistence and API

- `data/inventory.json`: runtime catalogue/stock capacity (Git-ignored).
- `data/orders/KR-<uuid>.json`: order + conversation + allocations (Git-ignored).
- One server process only. Atomic JSON replacement and a thread lock protect
  writes; final reconciliation checks stock and draft revision after model calls.
- Model-generated replies fall back to explicit server templates if generation
  fails or stock changes while a response is being written. No proprietary fallback.

API:

- `POST /api/chat-images?order_id=<optional-active-draft-id>`: raw image body;
  returns HTTP 201 with the customer draft, validation, suggestions and quote.
- `POST /api/orders/<id>/invoice-selection`: `{ "line": 1, "sku": "campa-cola", "revision": 2 }`;
  explicitly selects a catalogue SKU for a one-based line. Use `sku: null` to undo.
  Only active image drafts can be edited; stale revisions are rejected.
- `POST /api/orders/<id>/confirm`: customer confirmation also revalidates image
  drafts and preserves selected products and the priced invoice.
- `GET /api/invoice-extractions`, `GET /api/invoice-extractions/<id>`: saved runs.
- `POST /api/invoice-extractions`: raw JPEG/PNG/WebP bytes; HTTP 201 with raw
  extraction and catalogue/unit validation. Only the 30B Instruct model is accepted.
  `/api/config` includes `invoice_model` and `invoice_max_bytes` (legacy model-list
  field now contains 30B only).
- `POST /api/invoice-extractions/<id>/validate`: `{}`; revalidate against live stock.
- `POST /api/invoice-extractions/<id>/confirm`: `{}`; returns `{run, order, created}`,
  HTTP 201 for a new received order, HTTP 200 for the already-added image.
- `GET /api/config`, `GET /api/orders`, `GET /api/orders/<id>`
- `POST /api/chats`: `{ "message": "1 Campa", "source": "text" }` starts a confirmation-required draft.
- `POST /api/orders/<id>/confirm`: `{ "revision": 1 }` confirms the current preview; safe to retry.
- `POST /api/orders` (legacy immediate-reservation API, retained for compatibility): `{ "message": "1 Campa", "customer_name": "Aditi", "source": "text" }`
- `POST /api/orders/<id>/messages`: `{ "message": "Remove the coriander" }`
- `POST /api/orders/<id>/status`: `{ "status": "packed" }`
- `GET /api/inventory`
- `POST /api/inventory`: `{ "sku": "campa-cola", "available": 10 }`
- `POST /api/inventory/products`: name, category, brand, variant, price (INR per stock unit), unit, available, aliases
- `POST /api/inventory/metadata`: sku plus category, brand, variant and/or price; omitted fields are preserved
- `POST /api/inventory/examples`: `{}` imports missing demo examples without resetting stock
- `POST /api/inventory/metadata`: SKU, category, brand, variant
- `POST /api/inventory/examples`: repeat-safe import of additional demo products
- `POST /api/transcribe?language=auto|hi|en&format=wav`: raw audio body with its
  Content-Type. Returns text, language, model and needs_confirmation.

## Verification

```bash
python3 -m unittest discover -s tests -v
node --check static/app.js
node --check static/invoices.js
```

Tests use mocked providers and temporary files. Live-provider and browser results
are recorded separately in `PROJECT_NOTES.md`. Keep this unauthenticated local
demo bound to loopback. There is no external message delivery, payment collection or tax billing integration.
