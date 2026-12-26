#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""External deterministic worker. No acceptance suite, OS dependencies or model calls."""

import json
from pathlib import Path
import sys

MONEY = '''
def validate(invoice):
    if not isinstance(invoice, dict) or set(invoice) != {"id", "customer", "items"}:
        raise ValueError
    if not isinstance(invoice["id"], str) or not re.fullmatch("[a-z0-9-]{1,48}", invoice["id"]):
        raise ValueError
    if not isinstance(invoice["customer"], str) or not 1 <= len(invoice["customer"]) <= 120:
        raise ValueError
    if not isinstance(invoice["items"], list) or not 1 <= len(invoice["items"]) <= 256:
        raise ValueError
    total = 0
    for item in invoice["items"]:
        if not isinstance(item, dict) or set(item) != {"quantity", "cents"}:
            raise ValueError
        if any(type(value) is not int or not 1 <= value <= 10000000 for value in item.values()):
            raise ValueError
        total += item["quantity"] * item["cents"]
    return dict(invoice, total_cents=total)
'''

STORAGE = '''
db = sqlite3.connect("invoices.db")
db.execute("CREATE TABLE IF NOT EXISTS invoices(id TEXT PRIMARY KEY, data TEXT)")

def create(invoice):
    value = validate(invoice)
    with db:
        db.execute("INSERT INTO invoices VALUES (?,?)", (value["id"], json.dumps(value)))
    return value

def get(identifier):
    row = db.execute("SELECT data FROM invoices WHERE id=?", (identifier,)).fetchone()
    return json.loads(row[0]) if row else None
'''

VIEW = '''
def render(value):
    dollars, cents = divmod(value["total_cents"], 100)
    customer = html.escape(value["customer"])
    return f'<main><h1>{customer}</h1><p>Total USD {dollars}.{cents:02d}</p></main>'
'''

HTTP = '''
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, data, page=False):
        body = (data if page else json.dumps(data)).encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8" if page else "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/invoices":
            return self.send(404, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError
            value = create(json.loads(self.rfile.read(size)))
        except (ValueError, RecursionError):
            return self.send(400, {})
        except sqlite3.IntegrityError:
            return self.send(409, {})
        self.send(201, value)

    def do_GET(self):
        prefix, _, identifier = self.path.rpartition("/")
        invoice = get(identifier)
        if invoice and prefix == "/invoices":
            return self.send(200, invoice)
        if invoice and prefix == "/view":
            return self.send(200, render(invoice), True)
        self.send(404, {})

HTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
'''

HEADER = """#!/usr/bin/python3
# SPDX-License-Identifier: Apache-2.0
from http.server import BaseHTTPRequestHandler, HTTPServer
import html, json, re, sqlite3
"""


def work(request):
    role = request["role"]
    if request["phase"] == "join":
        parts = []
        for child in request["children"]:
            parts.append(Path(child["artifacts"][0]["path"]).read_text())
        text = "".join(parts)
        if role == "default":
            text = HEADER + text
            compile(text, "candidate", "exec")
    elif role == "default":
        return {"children": [{"goal": goal, "role": role} for goal, role in (
            ("Prepare the billing ledger", "ledger"), ("Render invoice totals", "view"),
            ("Implement the service endpoints", "api"))]}
    elif role == "ledger":
        return {"children": [{"goal": "Validate and sum integer cents", "role": "money"},
                             {"goal": "Store invoices durably", "role": "storage"}]}
    else:
        text = {"money": MONEY, "storage": STORAGE, "view": VIEW, "api": HTTP}[role]
    output = Path("candidate" if role == "default" else "component.py")
    output.write_text(text)
    if role == "default":
        output.chmod(0o755)
    return {"result": role + " ready", "artifacts": [output.name]}


if __name__ == "__main__":
    print(json.dumps(work(json.load(sys.stdin))))
