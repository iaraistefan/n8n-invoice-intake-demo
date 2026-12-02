"""A tiny stand-in for an OpenAI-compatible chat endpoint, used only by the tests.

It lets the tests exercise the LLM branch of the workflow (request shape, answer
parsing, fallback on failure) without an API key and without network access.

Markers inside the invoice text choose the behaviour:
  MOCK_FAIL     -> HTTP 500
  MOCK_GARBAGE  -> an answer that is not JSON
  otherwise     -> a JSON object with the invoice fields
"""

import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

HOST, PORT = "127.0.0.1", 8089


def pick(pattern, text):
    match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else None


def number(value):
    return float(value) if value is not None else None


def extract(text):
    return {
        "supplier_name": pick(r"^Furnizor:\s*(.+)$", text),
        "supplier_cui": pick(r"^CUI:\s*((?:RO)?\s?\d{2,10})\s*$", text),
        "invoice_number": pick(r"^FACTURA\s+(.+)$", text),
        "issue_date": pick(r"^Data:\s*(\d{4}-\d{2}-\d{2})\s*$", text),
        "currency": pick(r"^Total de plata:\s*[\d.]+\s*([A-Z]{3})\s*$", text),
        "net": number(pick(r"^Total fara TVA:\s*([\d.]+)", text)),
        "vat_rate": number(pick(r"^TVA\s+([\d.]+)\s*%", text)),
        "vat": number(pick(r"^TVA\s+[\d.]+\s*%:\s*([\d.]+)", text)),
        "total": number(pick(r"^Total de plata:\s*([\d.]+)", text)),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output quiet
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        messages = payload.get("messages") or []
        text = messages[-1].get("content", "") if messages else ""

        if not self.path.endswith("/chat/completions") or "MOCK_FAIL" in text:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b'{"error": {"message": "mock failure"}}')
            return

        content = "this is not json" if "MOCK_GARBAGE" in text else json.dumps(extract(text))
        body = json.dumps(
            {"choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    HTTPServer((HOST, PORT), Handler).serve_forever()
