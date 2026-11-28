"""Run with python3 app.py. Python 3.11+, standard library only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from parser import DEFAULT_MODEL, ExtractionError
import inventory
import invoices
from orders import process_message, confirm_order, ConflictError, NoOrderError
import storage
import voice

ROOT = Path(__file__).resolve().parent


def load_env():
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data, content_type="application/json; charset=utf-8"):
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode() if not isinstance(data, bytes) else data
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/config":
                return self.respond(200, {"configured": bool(os.environ.get("OPENROUTER_API_KEY", "").strip()),
                                          "model": os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL,
                                          "voice_configured": voice.configured(), "voice_model": voice.model_name(),
                                          "invoice_models": [{"id": key, "label": label} for key, label in invoices.MODELS.items()],
                                          "invoice_model": invoices.model_name(), "invoice_max_bytes": invoices.MAX_IMAGE_BYTES})
            if path == "/api/invoice-extractions":
                return self.respond(200, invoices.list_runs())
            if path.startswith("/api/invoice-extractions/"):
                return self.respond(200, invoices.read_run(path.removeprefix("/api/invoice-extractions/")))
            if path == "/api/orders":
                return self.respond(200, storage.list_orders())
            if path == "/api/inventory":
                return self.respond(200, inventory.stock_view())
            if path.startswith("/api/orders/"):
                return self.respond(200, storage.read_order(path.removeprefix("/api/orders/")))
            files = {"/": ("index.html", "text/html; charset=utf-8"),
                     "/style.css": ("style.css", "text/css; charset=utf-8"),
                     "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                     "/invoices.js": ("invoices.js", "text/javascript; charset=utf-8"),
                     "/invoices.css": ("invoices.css", "text/css; charset=utf-8")}
            if path in files:
                name, content_type = files[path]
                return self.respond(200, (ROOT / "static" / name).read_bytes(), content_type)
            self.respond(404, {"error": "Not found."})
        except FileNotFoundError:
            self.respond(404, {"error": "Record not found."})
        except ValueError as exc:
            self.respond(400, {"error": str(exc)})
        except (OSError, KeyError):
            self.respond(500, {"error": "Could not read local data. Check the server and data/orders files."})

    def do_POST(self):
        try:
            parsed_url = urlparse(self.path)
            path = parsed_url.path
            length = int(self.headers.get("Content-Length", "0"))
            if path in ("/api/invoice-extractions", "/api/chat-images"):
                if not 0 < length <= invoices.MAX_IMAGE_BYTES:
                    raise ValueError("Choose a JPEG, PNG or WebP image up to 10 MB.")
                query = parse_qs(parsed_url.query, keep_blank_values=True)
                model = query.get("model", [None])[0]
                # Validate the actual bytes in invoices.py, regardless of MIME header.
                image = self.rfile.read(length)
                if len(image) != length:
                    raise ValueError("The image upload was incomplete. Please upload again.")
                if path == "/api/chat-images":
                    return self.respond(201, invoices.start_chat_image(image, query.get("order_id", [None])[0]))
                return self.respond(201, invoices.extract_image(image, model))
            if path == "/api/transcribe":
                if not 0 < length <= voice.MAX_AUDIO_BYTES:
                    raise ValueError("Upload an audio clip under 12 MB and 90 seconds.")
                mime = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if not mime.startswith(("audio/", "video/webm", "application/octet-stream")):
                    raise ValueError("Provide an audio recording.")
                query = parse_qs(parsed_url.query)
                language = query.get("language", ["auto"])[0]
                audio_format = voice.MIME_FORMATS.get(mime) or query.get("format", [""])[0]
                return self.respond(200, voice.transcribe(self.rfile.read(length), language, audio_format))
            if length <= 0 or length > 32000:
                return self.respond(400, {"error": "Provide a JSON request under 32 KB."})
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Provide a JSON object.")
            if path.startswith("/api/invoice-extractions/"):
                parts = path.removeprefix("/api/invoice-extractions/").split("/")
                if len(parts) == 2 and parts[1] == "validate":
                    return self.respond(200, invoices.validate_run(parts[0]))
                if len(parts) == 2 and parts[1] == "confirm":
                    result = invoices.confirm_run(parts[0])
                    return self.respond(201 if result["created"] else 200, result)
            is_followup = path.startswith("/api/orders/") and path.endswith("/messages")
            if path.startswith("/api/orders/") and path.endswith("/invoice-selection"):
                order_id = path.removeprefix("/api/orders/").removesuffix("/invoice-selection")
                return self.respond(200, invoices.select_chat_product(order_id, data.get("line"), data.get("sku"), data.get("revision")))
            if path in ("/api/orders", "/api/chats") or is_followup:
                message = data.get("message", "")
                name = data.get("customer_name", "")
                if not isinstance(message, str) or not 1 <= len(message.strip()) <= 5000:
                    raise ValueError("Enter a customer message between 1 and 5,000 characters.")
                if not isinstance(name, str) or len(name) > 100:
                    raise ValueError("Customer name must be under 100 characters.")
                source = data.get("source", "text")
                if source not in ("text", "voice"):
                    raise ValueError("Invalid message source.")
                order_id = path.removeprefix("/api/orders/").removesuffix("/messages") if is_followup else None
                order = process_message(message.strip(), name, order_id, source, preview_only=path == "/api/chats")
                return self.respond(200 if is_followup else 201, order)
            if path.startswith("/api/orders/") and path.endswith("/confirm"):
                order_id = path.removeprefix("/api/orders/").removesuffix("/confirm")
                return self.respond(200, confirm_order(order_id, data.get("revision")))
            if path == "/api/inventory":
                return self.respond(200, inventory.set_available(data.get("sku"), data.get("available")))
            if path == "/api/inventory/metadata":
                return self.respond(200, inventory.update_product(data))
            if path == "/api/inventory/examples":
                return self.respond(200, inventory.add_examples())
            if path == "/api/inventory/products":
                return self.respond(201, inventory.add_product(data))
            if path.startswith("/api/orders/") and path.endswith("/status"):
                order_id = path.removeprefix("/api/orders/").removesuffix("/status")
                return self.respond(200, storage.update_status(order_id, data.get("status")))
            self.respond(404, {"error": "Not found."})
        except ExtractionError as exc:
            self.respond(502, {"error": str(exc)})
        except voice.VoiceError as exc:
            self.respond(503, {"error": str(exc)})
        except ConflictError as exc:
            self.respond(409, {"error": str(exc)})
        except NoOrderError as exc:
            self.respond(422, {"error": str(exc)})
        except FileNotFoundError:
            self.respond(404, {"error": "Order not found."})
        except (ValueError, UnicodeError) as exc:
            self.respond(400, {"error": str(exc)})
        except OSError:
            self.respond(500, {"error": "Could not save the order. Check data folder permissions."})


if __name__ == "__main__":
    load_env()
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Kirana Order Desk: http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
