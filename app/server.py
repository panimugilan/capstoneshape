"""HTTP server and request router for the ops-notes-api service."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import signal
import time
from typing import Any
from urllib.parse import urlparse

from app.config import Config
from app.db import BaseRepository, create_repository
from app.logging_utils import configure_logging
from app.metrics import MetricsRegistry

ALLOWED_STATUSES = {"open", "in_progress", "resolved"}


class ApplicationContext:
    """Shared dependencies passed into HTTP request handlers."""

    def __init__(self, config: Config, repo: BaseRepository, logger: logging.Logger) -> None:
        self.config = config
        self.repo = repo
        self.logger = logger
        self.metrics = MetricsRegistry()


def create_handler_class(ctx: ApplicationContext) -> type[BaseHTTPRequestHandler]:
    """Build a request handler bound to the application context."""

    class OpsNotesHandler(BaseHTTPRequestHandler):
        server_version = f"{ctx.config.service_name}/{ctx.config.version}"

        def log_message(self, format: str, *args: Any) -> None:
            # Suppress default stderr logging; we emit structured JSON logs instead.
            return

        def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status.value)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_text(self, status: HTTPStatus, body_text: str, content_type: str) -> None:
            body = body_text.encode("utf-8")
            self.send_response(status.value)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any] | None:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length <= 0 or content_length > 65536:
                return None
            raw = self.rfile.read(content_length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return data if isinstance(data, dict) else None

        def _dispatch(self, method: str) -> None:
            start = time.perf_counter()
            parsed = urlparse(self.path)
            path = parsed.path
            status_code = HTTPStatus.INTERNAL_SERVER_ERROR.value

            try:
                status_code = self._route(method, path)
            except Exception as exc:  # pragma: no cover - defensive fallback
                ctx.logger.exception(
                    "Unhandled exception during request",
                    extra={"extra_fields": {"method": method, "path": path, "error": str(exc)}},
                )
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal_server_error"})
                status_code = HTTPStatus.INTERNAL_SERVER_ERROR.value
            finally:
                duration_ms = (time.perf_counter() - start) * 1000.0
                ctx.metrics.record_request(method, path, status_code, duration_ms)
                ctx.logger.info(
                    "http_request",
                    extra={
                        "extra_fields": {
                            "method": method,
                            "path": path,
                            "status": status_code,
                            "duration_ms": round(duration_ms, 2),
                        }
                    },
                )

        def _route(self, method: str, path: str) -> int:
            if method == "GET" and path == "/healthz":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "service": ctx.config.service_name,
                        "version": ctx.config.version,
                    },
                )
                return HTTPStatus.OK.value

            if method == "GET" and path == "/readyz":
                db_ok = ctx.repo.ping()
                status = HTTPStatus.OK if db_ok else HTTPStatus.SERVICE_UNAVAILABLE
                self._send_json(status, {"ready": db_ok, "database": "up" if db_ok else "down"})
                return status.value

            if method == "GET" and path == "/metrics":
                db_ok = ctx.repo.ping()
                self._send_text(
                    HTTPStatus.OK,
                    ctx.metrics.render_prometheus(db_ready=db_ok),
                    "text/plain; version=0.0.4; charset=utf-8",
                )
                return HTTPStatus.OK.value

            if method == "GET" and path == "/api/v1/notes":
                notes = ctx.repo.list_notes()
                self._send_json(HTTPStatus.OK, {"notes": notes, "count": len(notes)})
                return HTTPStatus.OK.value

            if method == "POST" and path == "/api/v1/notes":
                payload = self._read_json_body()
                if payload is None or not isinstance(payload.get("title"), str) or not payload["title"].strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "title is required"})
                    return HTTPStatus.BAD_REQUEST.value

                status_value = payload.get("status", "open")
                if status_value not in ALLOWED_STATUSES:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": f"status must be one of {sorted(ALLOWED_STATUSES)}"},
                    )
                    return HTTPStatus.BAD_REQUEST.value

                note = ctx.repo.create_note(title=payload["title"].strip(), status=status_value)
                self._send_json(HTTPStatus.CREATED, note)
                return HTTPStatus.CREATED.value

            if method == "GET" and path.startswith("/api/v1/notes/"):
                raw_id = path.removeprefix("/api/v1/notes/")
                if not raw_id.isdigit():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid note id"})
                    return HTTPStatus.BAD_REQUEST.value
                note = ctx.repo.get_note(int(raw_id))
                if note is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "note not found"})
                    return HTTPStatus.NOT_FOUND.value
                self._send_json(HTTPStatus.OK, note)
                return HTTPStatus.OK.value

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return HTTPStatus.NOT_FOUND.value

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

    return OpsNotesHandler


def create_server(config: Config | None = None, repo: BaseRepository | None = None) -> tuple[ThreadingHTTPServer, ApplicationContext]:
    """Create and initialize the HTTP server and repository."""
    cfg = config or Config.from_env()
    logger = configure_logging(cfg.service_name, cfg.environment, cfg.log_level)
    repository = repo or create_repository(cfg.database_url)
    repository.initialize()
    ctx = ApplicationContext(config=cfg, repo=repository, logger=logger)
    server = ThreadingHTTPServer((cfg.host, cfg.port), create_handler_class(ctx))
    return server, ctx


def main() -> None:
    """Entrypoint for running the service."""
    server, ctx = create_server()

    def _shutdown_handler(signum: int, _frame: Any) -> None:
        ctx.logger.info("shutdown_signal_received", extra={"extra_fields": {"signal": signum}})
        server.shutdown()

    signal.signal(signal.SIGTERM, _shutdown_handler)
    signal.signal(signal.SIGINT, _shutdown_handler)

    ctx.logger.info(
        "server_starting",
        extra={"extra_fields": {"host": ctx.config.host, "port": ctx.config.port}},
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()
        ctx.repo.close()


if __name__ == "__main__":
    main()
