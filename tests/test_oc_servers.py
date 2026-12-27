"""Getting, starting and stopping the two copies. No copy is started here: a small
stand-in program plays one."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from opencontext_eval.client import CopyClient
from opencontext_eval.servers import COPIES, Server, StartFailed, clean_environment, command, install, serve, settings

STAND_IN = '''
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
print("starting up", flush=True)
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        ask = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if ask["method"] == "tools/list": out = {"tools": [{"name": "pid", "description": "", "inputSchema": {"type": "object"}}]}
        else: out = {"content": [{"type": "text", "text": str(os.getpid())}]}
        body = json.dumps({"jsonrpc": "2.0", "id": ask["id"], "result": out}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
HTTPServer.server_bind = lambda s: (__import__("socketserver").TCPServer.server_bind(s), setattr(s, "server_name", ""), setattr(s, "server_port", 0))
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def stand_in(tmp_path: Path, port: int, program: str = STAND_IN, **kwargs) -> Server:
    script = tmp_path / "stand_in.py"
    script.write_text(program)
    return Server([sys.executable, str(script), str(port)], cwd=tmp_path, env={"PATH": os.environ["PATH"]}, port=port,
                  log=tmp_path / "copy.log", patience_s=kwargs.pop("patience_s", 20.0), **kwargs)


def pid_of(server: Server) -> int:
    return int(CopyClient(server.url).call("pid", {}).text)


# -- how a copy is started ---------------------------------------------------------------


def test_the_copies_are_the_two_versions_in_the_design() -> None:
    assert {n: (c.repo, c.commit, c.port, c.source) for n, c in COPIES.items()} == {
        "city": ("https://github.com/CityOfBoston/OpenContext.git", "5549481af4ed65dd7bb9b85dceccfc18a413479d", 8000, "city@5549481"),
        "active": ("https://github.com/sgarcese/OpenContext.git", "fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2", 8001, "active@fa3d7ff"),
    }


@pytest.mark.parametrize("name", ["city", "active"])
def test_a_copy_starts_with_no_keys_in_its_environment(monkeypatch, name: str) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    env = clean_environment(COPIES[name], Path("/w/settings.yaml"), Path("/w/home"))
    assert set(env) - {"OPENCONTEXT_CONFIG"} == {"PATH", "HOME", "LANG", "PYTHONUNBUFFERED"}
    assert "secret" not in str(env)
    assert env.get("OPENCONTEXT_CONFIG") == ("/w/settings.yaml" if name == "city" else None)


def test_each_copy_starts_the_way_its_authors_say() -> None:
    assert command(COPIES["city"], Path("/c/city"), Path("/w/s.yaml")) == ["/c/city/.venv/bin/python", "scripts/local_server.py"]
    assert command(COPIES["active"], Path("/c/active"), Path("/w/s.yaml")) == [
        "/c/active/.venv/bin/opencontext", "serve", "--port", "8001", "--config", "/w/s.yaml"]


def test_the_settings_turn_login_off_and_point_at_the_recorder() -> None:
    read = json.loads(settings("http://127.0.0.1:8099"))  # JSON is YAML too, which is what the copies read
    assert read["auth"] == {"enabled": False}
    assert read["plugins"] == {"ckan": {"enabled": True, "base_url": "http://127.0.0.1:8099", "portal_url": "https://data.boston.gov",
                                        "city_name": "Boston", "timeout": 120}}


# -- getting a copy -------------------------------------------------------------------------


class Commands:
    """``subprocess.run`` that only writes down what it was asked to do."""

    def __init__(self, changed: str = "", at: str | None = None) -> None:
        self.ran: list[list[str]] = []
        self.changed, self.at = changed, at

    def __call__(self, argv, **kwargs):
        self.ran.append([str(a) for a in argv])
        out = self.changed if "status" in argv else self.at or COPIES[Path(argv[2]).name].commit if "rev-parse" in argv else ""
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")


@pytest.mark.parametrize("name, extra", [("city", []), ("active", ["--extra", "cli"])])
def test_install_takes_the_exact_commit_and_its_own_lock_file(tmp_path, name: str, extra: list[str]) -> None:
    run, copy = Commands(), COPIES[name]
    folder = install(copy, tmp_path, run=run)
    assert folder == tmp_path / name
    clone, checkout, status, sync = run.ran
    assert clone == ["git", "clone", "--quiet", copy.repo, str(folder)]
    assert checkout[-1] == copy.commit and "checkout" in checkout
    assert status[-2:] == ["status", "--porcelain"]
    assert sync == ["uv", "sync", "--frozen", "--no-dev", "--python", "3.12", *extra]


def test_a_copy_whose_code_was_changed_is_refused(tmp_path) -> None:
    with pytest.raises(StartFailed, match="changed.*plugin.py"):
        install(COPIES["city"], tmp_path, run=Commands(changed=" M plugins/ckan/plugin.py\n"))


def test_only_the_version_we_name_is_started(tmp_path) -> None:
    """Installed right, then changed: a run would be put down to code that isn't there."""
    (tmp_path / "city" / ".venv").mkdir(parents=True)

    def start(run: Commands) -> Server:
        return serve(COPIES["city"], "http://127.0.0.1:1", tmp_path / "work", tmp_path, run=run)

    assert isinstance(start(Commands()), Server)
    with pytest.raises(StartFailed, match="changed.*plugin.py"):
        start(Commands(changed=" M plugins/ckan/plugin.py\n"))
    with pytest.raises(StartFailed, match="at 0123456, not at 5549481"):
        start(Commands(at="0123456789"))


# -- running one ---------------------------------------------------------------------------------


def test_it_starts_answers_and_stops(tmp_path) -> None:
    with stand_in(tmp_path, free_port()) as server:
        pid = pid_of(server)
        assert server.alive
    assert not server.alive
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_a_crashed_server_comes_back_on_restart(tmp_path) -> None:
    with stand_in(tmp_path, free_port()) as server:
        first = pid_of(server)
        os.kill(first, signal.SIGKILL)
        for _ in range(100):
            if not server.alive:
                break
            time.sleep(0.02)
        assert not server.alive
        server.restart()
        assert pid_of(server) != first


def test_restarting_a_server_that_is_fine_leaves_it_alone(tmp_path) -> None:
    """Several questions run at once, so several may report the same crash."""
    with stand_in(tmp_path, free_port()) as server:
        first = pid_of(server)
        server.restart()
        assert pid_of(server) == first


def test_a_port_in_use_is_named_and_its_owner_left_alone(tmp_path) -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        with pytest.raises(StartFailed, match=f"port {port} is already in use"):
            stand_in(tmp_path, port).__enter__()
        socket.create_connection(("127.0.0.1", port), timeout=2).close()  # still there
    assert not (tmp_path / "copy.log").exists()  # and ours was never started


def test_a_program_that_dies_at_once_shows_its_last_words(tmp_path) -> None:
    broken = 'raise SystemExit("ConfigurationError: base_url is missing")'
    with pytest.raises(StartFailed, match="base_url is missing"):
        stand_in(tmp_path, free_port(), broken).__enter__()


def test_a_program_that_never_answers_is_stopped(tmp_path) -> None:
    silent = "import os, time; print(os.getpid(), flush=True); time.sleep(60)"
    with pytest.raises(StartFailed, match="did not answer"):
        stand_in(tmp_path, free_port(), silent, patience_s=1.0).__enter__()
    pid = int((tmp_path / "copy.log").read_text().split()[0])
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
