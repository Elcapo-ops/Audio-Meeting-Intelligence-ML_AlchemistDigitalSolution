"""Local protocol-compatible Supabase server for integration tests.

Implements the two HTTP surfaces this project uses:

* ``POST/DELETE /storage/v1/object/<bucket>/<key>`` - Supabase Storage.
* ``POST/GET/DELETE /rest/v1/meeting_minutes`` - PostgREST-style minutes table.

It is a test double, not Supabase: data lives in memory and disappears when the
process stops. Run it on loopback only:

    python scripts/fake_supabase.py --port 54321

``GET /__debug/state`` returns the stored object keys and minute rows so an
end-to-end test can assert what the application wrote.
"""

from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

_OBJECT_RE = re.compile(r"^/storage/v1/object/(?P<bucket>[^/]+)/(?P<key>.+)$")

STATE: dict[str, object] = {"objects": {}, "minutes": {}, "buckets": set()}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # Keep the test output readable; failures are visible through status codes.
        return

    # -- helpers -----------------------------------------------------------

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _send(self, status: int, payload: object | None = None) -> None:
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    # -- routing -----------------------------------------------------------

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        body = self._body()

        match = _OBJECT_RE.match(parsed.path)
        if match:
            bucket = match.group("bucket")
            key = match.group("key")
            objects = STATE["objects"]
            assert isinstance(objects, dict)
            objects[f"{bucket}/{key}"] = len(body)
            self._send(200, {"Key": f"{bucket}/{key}"})
            return

        if parsed.path == "/storage/v1/bucket":
            bucket = json.loads(body or b"{}").get("id")
            buckets = STATE["buckets"]
            assert isinstance(buckets, set)
            if not bucket:
                self._send(400, {"message": "id is required"})
                return
            if bucket in buckets:
                self._send(400, {"message": "The resource already exists"})
                return
            buckets.add(bucket)
            self._send(200, {"name": bucket})
            return

        if parsed.path == "/rest/v1/meeting_minutes":
            minutes = STATE["minutes"]
            assert isinstance(minutes, dict)
            row = json.loads(body or b"{}")
            meeting_id = row.get("meeting_id")
            if not meeting_id:
                self._send(400, {"message": "meeting_id is required"})
                return
            minutes[meeting_id] = row
            self._send(201, None)
            return

        self._send(404, {"message": "not found"})

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/rest/v1/meeting_minutes":
            minutes = STATE["minutes"]
            assert isinstance(minutes, dict)
            meeting_filter = (query.get("meeting_id") or [""])[0]
            if meeting_filter.startswith("eq."):
                meeting_id = meeting_filter[3:]
                row = minutes.get(meeting_id)
                self._send(200, [{"payload": row.get("payload")}] if row else [])
                return
            self._send(200, list(minutes.values()))
            return

        if parsed.path == "/__debug/state":
            objects = STATE["objects"]
            minutes = STATE["minutes"]
            assert isinstance(objects, dict) and isinstance(minutes, dict)
            self._send(
                200,
                {
                    "objects": sorted(objects),
                    "minutes": sorted(minutes),
                    "buckets": sorted(STATE["buckets"]),  # type: ignore[arg-type]
                },
            )
            return

        self._send(404, {"message": "not found"})

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        match = _OBJECT_RE.match(parsed.path)
        if match:
            bucket = match.group("bucket")
            key = match.group("key")
            objects = STATE["objects"]
            assert isinstance(objects, dict)
            if objects.pop(f"{bucket}/{key}", None) is None:
                self._send(404, {"message": "not found"})
                return
            self._send(200, None)
            return

        if parsed.path == "/rest/v1/meeting_minutes":
            meeting_filter = (query.get("meeting_id") or [""])[0]
            minutes = STATE["minutes"]
            assert isinstance(minutes, dict)
            if meeting_filter.startswith("eq."):
                minutes.pop(meeting_filter[3:], None)
            self._send(204, None)
            return

        self._send(404, {"message": "not found"})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=54321)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"fake supabase listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
