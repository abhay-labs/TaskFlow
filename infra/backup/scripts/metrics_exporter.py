#!/usr/bin/env python3
"""Minimal non-privileged Prometheus exporter aggregating TaskFlow backup textfile metrics."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path


METRICS_DIRS = [
    Path(os.environ.get("BACKUP_METRICS_DIR", "/var/lib/taskflow-backup/metrics")),
    Path(os.environ.get("PG_WAL_METRICS_DIR", "/var/lib/postgresql/wal-status")),
]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in ("/metrics", "/health"):
            self.send_response(404)
            self.end_headers()
            return
        if self.path == "/health":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok\n")
            return

        chunks: list[str] = []
        for directory in METRICS_DIRS:
            if not directory.exists():
                continue
            for prom_file in sorted(directory.glob("*.prom")):
                try:
                    content = prom_file.read_text(encoding="utf-8").strip()
                    if content:
                        chunks.append(content)
                except OSError:
                    continue

        payload = ("\n".join(chunks) + "\n").encode("utf-8") if chunks else b""
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args) -> None:
        return


def main() -> None:
    port = int(os.environ.get("BACKUP_EXPORTER_PORT", "9189"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
