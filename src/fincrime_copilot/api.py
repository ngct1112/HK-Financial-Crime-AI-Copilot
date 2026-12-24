"""Free local flagging API (standard library only).

    PYTHONPATH=src python3 -m fincrime_copilot.cli build-db
    PYTHONPATH=src python3 -m fincrime_copilot.cli serve --port 8000

    GET /health
    GET /stats
    GET /screen?name=Chan%20Tai%20Man&threshold=0.78
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .adverse_media import research
from .database import database_stats, screen_database

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "watchlist.db"


def make_handler(db_path: Path):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, payload: dict, status: int = 200) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 - http.server API
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            try:
                if parsed.path == "/health":
                    self._send({"status": "ok", "database": str(db_path), "exists": db_path.exists()})
                elif parsed.path == "/stats":
                    self._send(database_stats(db_path))
                elif parsed.path == "/screen":
                    name = (params.get("name") or [""])[0].strip()
                    if not name:
                        self._send({"error": "query parameter 'name' is required"}, 400)
                        return
                    threshold = float((params.get("threshold") or ["0.78"])[0])
                    matches = screen_database(db_path, name, threshold=threshold)
                    self._send({"screened_name": name, "match_count": len(matches), "matches": matches,
                                "note": "Decision support only — verify identity before acting."})
                elif parsed.path == "/research":
                    entity = (params.get("entity") or [""])[0].strip()
                    if not entity:
                        self._send({"error": "query parameter 'entity' is required"}, 400)
                        return
                    self._send(research(entity, context=(params.get("context") or [""])[0]))
                else:
                    self._send({"error": "not found",
                                "routes": ["/health", "/stats", "/screen?name=...", "/research?entity=..."]}, 404)
            except FileNotFoundError:
                self._send({"error": "database not built yet — run: cli build-db"}, 503)
            except Exception as exc:  # keep the demo API honest about failures
                self._send({"error": str(exc)}, 500)

        def log_message(self, *args) -> None:
            pass

    return Handler


def serve(db_path: str | Path = DEFAULT_DB, port: int = 8000) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(Path(db_path)))
    print(f"Flagging API on http://127.0.0.1:{port}  (try /screen?name=Kim%20Jong%20Un)")
    server.serve_forever()
