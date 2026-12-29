#!/usr/bin/env python3
"""Vercel mirror entrypoint for Garapan Scout.

The original agent lives on a Fly.io Sprite, where the Sprites connector
(Tavily MCP) is available. This serverless mirror keeps the public demo
alive after the Fly trial credit ran out: it serves the same page and the
same transparent scoring over the seed data. The Scout button honestly
reports that the connector is only available inside the Sprite.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import scout as S
from server import PAGE


class handler(BaseHTTPRequestHandler):
    def _send(self, body: bytes, content_type: str, code: int = 200):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(json.dumps(obj, ensure_ascii=False).encode(),
                   "application/json; charset=utf-8", code)

    def _route(self) -> str:
        parsed = urlparse(self.path)
        route = parse_qs(parsed.query).get("route", [""])[0]
        if route:
            return route
        return {"/": "root", "/api/today": "today",
                "/api/scout": "scout", "/health": "health"}.get(parsed.path, "")

    def do_GET(self):
        route = self._route()
        if route == "root":
            self._send(PAGE.encode(), "text/html; charset=utf-8")
        elif route == "today":
            self._json(S.today_answer(S.load()))
        elif route == "health":
            self._json({"ok": True, "agent": "garapan-scout", "host": "vercel-mirror"})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if self._route() == "scout":
            result = S.scout()
            self._json({"provider": result["provider"], "added": 0,
                        "found": len(result["candidates"]),
                        "errors": result["errors"] or
                        ["Connector hanya tersedia di dalam Fly Sprite."]})
        else:
            self._json({"error": "not found"}, 404)

    def log_message(self, *args):
        pass
