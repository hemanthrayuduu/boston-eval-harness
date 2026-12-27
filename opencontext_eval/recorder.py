"""A stand-in for data.boston.gov that keeps every reply.

A copy of OpenContext is told the City's site is here. The first time something is
asked, the City is asked; after that the saved reply is given back, byte for byte. So
both copies, and our own answer queries, see the same data for a whole part of the
evaluation, even one that runs past midnight, and anyone can check a result later.

Three modes:

* ``record``: ask the City when the reply isn't saved yet.
* ``replay``: never ask. A request that isn't saved is an error.
* ``block``: answer only the status check a copy makes when it starts, with a reply
  written here. Nothing at all reaches the City. For the safety checks.

Only the five read actions OpenContext uses are let through. The City's outages are
retried, counted and never saved: they say nothing about OpenContext, so whoever asked
throws that answer away and asks again (``outages``). An error the City gives one request
every time, while it answers others, is not an outage: it is passed on and saved.
"""

from __future__ import annotations

import hashlib
import json
import socketserver
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal, TypeGuard

import requests

__all__ = ["PORT", "PORTAL", "READ_ACTIONS", "PortalOutage", "PortalReply", "Recorder", "ask_city"]

PORTAL = "https://data.boston.gov"
PORT = 8099
_PATH = "/api/3/action/"

_LIBRARIES = "b48474af-b5b8-42d3-8205-a5f110a0ade8"
_SIMPLE: dict[str, dict[str, Any]] = {
    "status_show": {},
    "package_search": {"q": "libraries", "rows": 1},
    "package_show": {"id": "public-libraries"},
    "datastore_search": {"resource_id": _LIBRARIES, "limit": 1},
    "datastore_search_sql": {"sql": f'SELECT count(*) AS n FROM "{_LIBRARIES}"'},
}
"""Every action that is let through, with a question of that kind the City's site answers
at once when it is well: about its 26 libraries."""
READ_ACTIONS = frozenset(_SIMPLE)

_TRIES = 3
_ONE_TRY_S = 60.0
_ALL_TRIES_S = 100.0
"""A copy gives up after 120 seconds. Ours must end first, or the copy would ask again
while we are still trying."""


@dataclass(frozen=True)
class PortalReply:
    status: int
    content_type: str
    body: bytes


class PortalOutage(Exception):
    """The City's site did not answer, or answered that it could not."""


def ask_city(
    action: str,
    body: bytes,
    *,
    post: Callable[..., Any] = requests.post,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> PortalReply:
    """Ask data.boston.gov. A refusal (409 for bad SQL, say) is a reply like any other;
    a timeout, a dropped connection, 429 or 5xx is tried again, then an outage.

    Unless the City's site is well and just can't handle this one request. Then it answers
    a simple question, and still gives this one an error of its own. That error is the
    reply, as it would be for anyone who asked."""
    started, why = clock(), "no time left"

    def one_try(content: bytes) -> PortalReply | None:
        nonlocal why
        left = _ALL_TRIES_S - (clock() - started)
        if left <= 1.0:
            return None
        try:
            response = post(f"{PORTAL}{_PATH}{action}", data=content, timeout=min(_ONE_TRY_S, left),
                            headers={"Content-Type": "application/json", "User-Agent": "curl/8"})
        except requests.RequestException as err:
            why = type(err).__name__
            return None
        why = f"HTTP {response.status_code}"
        return PortalReply(response.status_code, response.headers.get("Content-Type", "application/json"), response.content)

    reply = None
    for attempt in range(_TRIES):
        reply = one_try(body)
        if _answered(reply):
            return reply
        if attempt < _TRIES - 1:
            sleep(min(2.0 * 2**attempt, max(0.0, _ALL_TRIES_S - (clock() - started))))
    failed = why
    if _broke(reply) and _answered(one_try(json.dumps(_SIMPLE[action]).encode())):
        reply = one_try(body)
        if _answered(reply) or _broke(reply):
            return reply
    raise PortalOutage(f"data.boston.gov did not answer {action}: {failed}")


def _answered(reply: PortalReply | None) -> TypeGuard[PortalReply]:
    return reply is not None and reply.status != 429 and reply.status < 500


def _broke(reply: PortalReply | None) -> TypeGuard[PortalReply]:
    """An error of the City's own making, not of the way there."""
    return reply is not None and reply.status >= 500


def _error(status: int, message: str) -> PortalReply:
    """In the shape the City's site gives its own errors."""
    return PortalReply(status, "application/json", json.dumps({"success": False, "error": {"message": message}}).encode())


_STARTED = PortalReply(200, "application/json", b'{"success": true, "result": {"site_title": "Analyze Boston"}}')


def _key(action: str, body: bytes) -> str:
    """The same action with the same content, however the JSON was laid out."""
    try:
        content = json.dumps(json.loads(body), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    except ValueError:
        content = body
    return hashlib.sha256(action.encode() + b"\n" + content).hexdigest()


class Recorder:
    def __init__(
        self,
        path: str | Path,
        mode: Literal["record", "replay", "block"] = "record",
        *,
        ask: Callable[[str, bytes], PortalReply] = ask_city,
        port: int = PORT,
        at_once: int = 3,
    ) -> None:
        self.path, self.mode = Path(path), mode
        self.outages = 0
        """How many requests the City's site failed to answer, after every retry."""
        self.refused: list[str] = []
        """What was asked for and not let through."""
        self._ask, self._port = ask, port
        self._gate = threading.Semaphore(at_once)
        self._guard = threading.Lock()  # for the counters, the locks below and the file
        self._locks: dict[str, threading.Lock] = {}
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=30.0)
        self._db.execute("CREATE TABLE IF NOT EXISTS replies (key TEXT PRIMARY KEY, action TEXT NOT NULL, request BLOB NOT NULL, "
                         "status INTEGER NOT NULL, content_type TEXT NOT NULL, body BLOB NOT NULL, "
                         "at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        self._db.execute("CREATE TABLE IF NOT EXISTS asked (id INTEGER PRIMARY KEY, action TEXT NOT NULL, key TEXT, "
                         "outcome TEXT NOT NULL, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")

    # -- one request ---------------------------------------------------------------

    def answer(self, action: str, body: bytes) -> PortalReply:
        if action not in READ_ACTIONS:
            return self.refuse(action)
        if self.mode == "block":
            if action != "status_show":
                return self.refuse(action)
            self._note(action, None, "answered here")
            return _STARTED
        key = _key(action, body)
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:  # so the same request made twice at once is asked once
            saved = self._find(key)
            if saved is not None:
                self._note(action, key, "from the recording")
                return saved
            if self.mode == "replay":
                self._note(action, key, "not in the recording")
                return _error(404, f"{action}: this request is not in the recording, and replay never asks the City")
            try:
                with self._gate:
                    reply = self._ask(action, body)
            except PortalOutage as err:
                with self._guard:
                    self.outages += 1
                self._note(action, key, "outage")
                return _error(503, str(err))
            with self._guard:
                self._db.execute("INSERT OR IGNORE INTO replies (key, action, request, status, content_type, body) VALUES (?, ?, ?, ?, ?, ?)",
                                 (key, action, body, reply.status, reply.content_type, zlib.compress(reply.body)))
            self._note(action, key, "asked the City")
            return reply

    def refuse(self, what: str) -> PortalReply:
        with self._guard:
            self.refused.append(what)
        self._note(what, None, "refused")
        return _error(403, f"{what} is not allowed here: this recorder only passes on reads")

    def log(self) -> list[tuple[str, str]]:
        """Everything asked, in order, with what became of it."""
        with self._guard:
            return self._db.execute("SELECT action, outcome FROM asked ORDER BY id").fetchall()

    def _find(self, key: str) -> PortalReply | None:
        with self._guard:
            row = self._db.execute("SELECT status, content_type, body FROM replies WHERE key = ?", (key,)).fetchone()
        return PortalReply(row[0], row[1], zlib.decompress(row[2])) if row else None

    def _note(self, action: str, key: str | None, outcome: str) -> None:
        with self._guard:
            self._db.execute("INSERT INTO asked (action, key, outcome) VALUES (?, ?, ?)", (action, key, outcome))

    # -- the server ------------------------------------------------------------------

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    def __enter__(self) -> Recorder:
        self._server = _Server(("127.0.0.1", self._port), _handler(self))
        self._port = self._server.server_address[1]  # what port 0 turned into
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        assert self._server is not None and self._thread is not None
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class _Server(ThreadingHTTPServer):
    request_queue_size = 64

    def server_bind(self) -> None:
        # HTTPServer's own version also looks up the machine's name, which nothing here
        # needs and which can take half a minute on a Mac.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[0], self.server_address[1]


def _handler(recorder: Recorder) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path.startswith(_PATH):
                self._send(recorder.answer(self.path[len(_PATH):], body))
            else:
                self._send(recorder.refuse(f"POST {self.path}"))

        def do_GET(self) -> None:
            self._send(recorder.refuse(f"GET {self.path}"))

        def _send(self, reply: PortalReply) -> None:
            self.send_response(reply.status)
            self.send_header("Content-Type", reply.content_type)
            self.send_header("Content-Length", str(len(reply.body)))
            self.end_headers()
            self.wfile.write(reply.body)

        def log_message(self, *args: object) -> None:
            """The recording has its own log."""

    return Handler
