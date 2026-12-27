"""Gets, starts and stops the two copies of OpenContext.

    python -m opencontext_eval.servers install    # download both at their exact versions
    python -m opencontext_eval.servers check      # start both through the recorder and list their tools

They are other people's code. It is never edited here (a changed copy is refused), it
lives outside git in its own environment, and it is started with no keys in sight. Only
programs started here are ever stopped here.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opencontext_eval.client import CopyClient, CopyDown
from opencontext_eval.recorder import PORTAL, Recorder

__all__ = ["COPIES", "COPIES_DIR", "Copy", "Server", "StartFailed", "clean_environment", "command", "install", "serve", "settings"]

COPIES_DIR = Path("runs/opencontext/copies")


@dataclass(frozen=True)
class Copy:
    name: str
    title: str
    repo: str
    commit: str
    port: int
    extras: tuple[str, ...] = ()

    @property
    def source(self) -> str:
        """How a run's identity names this copy."""
        return f"{self.name}@{self.commit[:7]}"


COPIES: dict[str, Copy] = {c.name: c for c in (
    Copy("city", "City's copy", "https://github.com/CityOfBoston/OpenContext.git",
         "5549481af4ed65dd7bb9b85dceccfc18a413479d", 8000),
    Copy("active", "active copy", "https://github.com/sgarcese/OpenContext.git",
         "fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2", 8001, extras=("cli",)),
)}


class StartFailed(RuntimeError):
    """A copy can't be used as it is. It is never patched to make it work."""


# -- getting one -------------------------------------------------------------------


def _runner(copy: Copy, run: Callable[..., Any]) -> Callable[..., str]:
    """Runs a command for this copy, with no key of ours in sight. A failure stops the work."""
    env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ} | {"LANG": "en_US.UTF-8"}

    def do(argv: Sequence[object], **kwargs: Any) -> str:
        done = run([str(a) for a in argv], capture_output=True, text=True, env=env, **kwargs)
        if done.returncode != 0:
            raise StartFailed(f"{copy.title}: {' '.join(map(str, argv))} failed:\n{done.stderr[-1500:]}")
        return done.stdout

    return do


def _must_be_unchanged(copy: Copy, folder: Path, do: Callable[..., str]) -> None:
    if changed := do(["git", "-C", folder, "status", "--porcelain"]).strip():
        raise StartFailed(f"{copy.title}: its code was changed, so it is not the version we say we test: {changed}")


def install(copy: Copy, home: Path = COPIES_DIR, *, run: Callable[..., Any] = subprocess.run) -> Path:
    """Download the copy at its version and install it from its own lock file."""
    folder, do = home / copy.name, _runner(copy, run)
    if not folder.exists():
        home.mkdir(parents=True, exist_ok=True)
        do(["git", "clone", "--quiet", copy.repo, folder])
    do(["git", "-C", folder, "-c", "advice.detachedHead=false", "checkout", "--quiet", copy.commit])
    _must_be_unchanged(copy, folder, do)
    extras = [arg for extra in copy.extras for arg in ("--extra", extra)]
    do(["uv", "sync", "--frozen", "--no-dev", "--python", "3.12", *extras], cwd=folder)
    return folder


# -- how one is started ----------------------------------------------------------------


def settings(portal_url: str) -> str:
    """The City's own settings, with two differences: login is off, and its site is at
    ``portal_url``. JSON, which every YAML reader also reads."""
    return json.dumps({
        "server_name": "Boston OpenData MCP Server",
        "description": "MCP server for Boston's CKAN open data portal",
        "organization": "City of Boston",
        "plugins": {"ckan": {"enabled": True, "base_url": portal_url, "portal_url": PORTAL, "city_name": "Boston", "timeout": 120}},
        "auth": {"enabled": False},
        "logging": {"level": "INFO", "format": "json"},
    }, indent=2)


def command(copy: Copy, folder: Path, settings_file: Path) -> list[str]:
    programs = folder / ".venv" / "bin"
    if copy.name == "city":
        return [str(programs / "python"), "scripts/local_server.py"]
    return [str(programs / "opencontext"), "serve", "--port", str(copy.port), "--config", str(settings_file)]


def clean_environment(copy: Copy, settings_file: Path, scratch: Path) -> dict[str, str]:
    """Everything the program can see in its environment. Written out, not inherited, so
    no key of ours can reach it."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(scratch), "LANG": "en_US.UTF-8", "PYTHONUNBUFFERED": "1"}
    if copy.name == "city":
        env["OPENCONTEXT_CONFIG"] = str(settings_file)
    return env


# -- running one ---------------------------------------------------------------------------


class Server:
    """One program that answers at ``/mcp``. Started on entry, stopped on exit."""

    def __init__(self, argv: Sequence[str], *, cwd: Path, env: dict[str, str], port: int, log: Path, patience_s: float = 90.0) -> None:
        self._argv, self._cwd, self._env, self._port = list(argv), cwd, env, port
        self._log, self._patience_s = log, patience_s
        self._process: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._port}/mcp"

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def __enter__(self) -> Server:
        with self._lock:
            self._start()
        return self

    def __exit__(self, *exc: object) -> None:
        with self._lock:
            self._stop()

    def restart(self) -> None:
        """Bring back a program that crashed or hangs. Several questions run at once and
        may all report the same crash, so one that answers is left alone."""
        with self._lock:
            if self.alive and self._answers():
                return
            self._stop()
            self._start()

    def _start(self) -> None:
        if self._taken():
            raise StartFailed(f"port {self._port} is already in use by another program. Nothing was started, and that program was left alone.")
        self._log.parent.mkdir(parents=True, exist_ok=True)
        with self._log.open("ab") as log:
            self._process = subprocess.Popen(self._argv, cwd=self._cwd, env=self._env, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        deadline = time.monotonic() + self._patience_s
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise StartFailed(f"it stopped as soon as it started. Its last words:\n{self._last_words()}")
            if self._answers():
                return
            time.sleep(0.1)
        self._stop()
        raise StartFailed(f"it did not answer within {self._patience_s:.0f} seconds. Its last words:\n{self._last_words()}")

    def _stop(self) -> None:
        if self._process is None:
            return
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
        self._process.wait()

    def _taken(self) -> bool:
        for host in ("127.0.0.1", "::1"):
            try:
                socket.create_connection((host, self._port), timeout=1).close()
                return True
            except OSError:
                continue
        return False

    def _answers(self) -> bool:
        try:
            return bool(CopyClient(self.url, timeout_s=5.0).tools())
        except (CopyDown, KeyError, TypeError):
            return False

    def _last_words(self) -> str:
        return "\n".join(self._log.read_text(encoding="utf-8", errors="replace").splitlines()[-15:])


def serve(copy: Copy, portal_url: str, workdir: Path, home: Path = COPIES_DIR, *, run: Callable[..., Any] = subprocess.run) -> Server:
    """A copy, ready to start, that takes ``portal_url`` for the City's site. Its code must be
    the version named in ``COPIES``: every result is put down to that version."""
    folder, workdir = (home / copy.name).resolve(), workdir.resolve()
    scratch, settings_file = workdir / f"{copy.name}-home", workdir / f"{copy.name}-settings.yaml"
    if not (folder / ".venv").exists():
        raise StartFailed(f"{copy.title} is not installed; run: python -m opencontext_eval.servers install")
    do = _runner(copy, run)
    if (at := do(["git", "-C", folder, "rev-parse", "HEAD"]).strip()) != copy.commit:
        raise StartFailed(f"{copy.title}: it is at {at[:7]}, not at {copy.commit[:7]}, the version we say we test; run: python -m opencontext_eval.servers install")
    _must_be_unchanged(copy, folder, do)
    scratch.mkdir(parents=True, exist_ok=True)
    settings_file.write_text(settings(portal_url), encoding="utf-8")
    return Server(command(copy, folder, settings_file), cwd=folder, env=clean_environment(copy, settings_file, scratch),
                  port=copy.port, log=workdir / f"{copy.name}.log")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m opencontext_eval.servers", description="Get and try both copies of OpenContext.")
    parser.add_argument("what", choices=["install", "check"])
    what = parser.parse_args(argv).what
    try:
        if what == "install":
            for copy in COPIES.values():
                print(f"{copy.source}: installed in {install(copy)}", flush=True)
            return 0
        workdir = Path("runs/opencontext/check")
        with Recorder(workdir / "portal.sqlite") as recorder:
            for copy in COPIES.values():
                with serve(copy, recorder.url, workdir) as server:
                    tools = CopyClient(server.url).tools()
                    print(f"{copy.source}: {len(tools)} tools: {', '.join(t.name for t in tools)}", flush=True)
            print("asked of the City's site:", ", ".join(f"{action} ({outcome})" for action, outcome in recorder.log()))
        return 0
    except StartFailed as err:
        print(f"stopped: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
