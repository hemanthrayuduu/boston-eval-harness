"""The stand-in for data.boston.gov: the same request always gets the same reply, the
City's outages never look like answers, and nothing but a read gets through."""

from __future__ import annotations

import json
import socket
import threading
import time

import pytest
import requests

from opencontext_eval.recorder import PORTAL, PortalOutage, PortalReply, Recorder, ask_city

GOOD = PortalReply(200, "application/json;charset=utf-8", b'{"success": true, "result": {"total": 38513}}')
REFUSED = PortalReply(409, "application/json", b'{"success": false, "error": {"query": ["column does not exist"]}}')


class City:
    """The City's site, played from a list: each item is a reply or an exception. The
    last one repeats. Counts what reaches it, and how much at once."""

    def __init__(self, *script, seconds: float = 0.0) -> None:
        self.script, self.seconds = list(script) or [GOOD], seconds
        self.asked: list[tuple[str, bytes]] = []
        self.now = self.most_at_once = 0
        self._lock = threading.Lock()

    @property
    def calls(self) -> int:
        return len(self.asked)

    def __call__(self, action: str, body: bytes) -> PortalReply:
        with self._lock:
            item = self.script[min(len(self.asked), len(self.script) - 1)]
            self.asked.append((action, body))
            self.now += 1
            self.most_at_once = max(self.most_at_once, self.now)
        time.sleep(self.seconds)
        with self._lock:
            self.now -= 1
        if isinstance(item, Exception):
            raise item
        return item


def at_once(n: int, work) -> list:
    out: list = [None] * n
    def one(i: int) -> None:
        out[i] = work(i)
    threads = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


# -- the same request, the same reply ------------------------------------------------


def test_the_same_request_is_asked_once_even_after_reopening(tmp_path) -> None:
    city = City()
    first = Recorder(tmp_path / "r.sqlite", ask=city).answer("datastore_search", b'{"a": 1, "b": 2}')
    again = Recorder(tmp_path / "r.sqlite", ask=city).answer("datastore_search", b'{"b":2,"a":1}')
    assert first == again == GOOD
    assert city.calls == 1


def test_a_different_action_or_different_content_is_a_different_request(tmp_path) -> None:
    city = City()
    recorder = Recorder(tmp_path / "r.sqlite", ask=city)
    recorder.answer("datastore_search", b'{"a": 1}')
    recorder.answer("datastore_search", b'{"a": "1"}')
    recorder.answer("package_search", b'{"a": 1}')
    recorder.answer("package_search", b"not json")
    assert city.calls == 4


def test_five_of_one_request_at_once_reach_the_city_once(tmp_path) -> None:
    city = City(seconds=0.05)
    recorder = Recorder(tmp_path / "r.sqlite", ask=city)
    replies = at_once(5, lambda i: recorder.answer("package_show", b'{"id": "311"}'))
    assert (city.calls, set(replies)) == (1, {GOOD})


def test_at_most_three_requests_reach_the_city_at_once(tmp_path) -> None:
    city = City(seconds=0.05)
    recorder = Recorder(tmp_path / "r.sqlite", ask=city)
    at_once(9, lambda i: recorder.answer("package_show", json.dumps({"id": i}).encode()))
    assert (city.calls, city.most_at_once) == (9, 3)


def test_an_ordinary_refusal_is_saved_and_passed_on_unchanged(tmp_path) -> None:
    city = City(REFUSED)
    recorder = Recorder(tmp_path / "r.sqlite", ask=city)
    assert [recorder.answer("datastore_search_sql", b'{"sql": "x"}') for _ in range(2)] == [REFUSED, REFUSED]
    assert (city.calls, recorder.outages) == (1, 0)


# -- outages ----------------------------------------------------------------------------


def test_an_outage_is_counted_and_never_saved(tmp_path) -> None:
    recorder = Recorder(tmp_path / "r.sqlite", ask=City(PortalOutage("HTTP 503"), GOOD))
    assert (recorder.answer("package_show", b"{}").status, recorder.outages) == (503, 1)
    assert (recorder.answer("package_show", b"{}"), recorder.outages) == (GOOD, 1)


class Post:
    """``requests.post``, played from a list of status codes and exceptions."""

    def __init__(self, *script) -> None:
        self.script, self.calls, self.sent = list(script), 0, []

    def __call__(self, url, **kwargs):
        item = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        self.sent.append((url, kwargs))
        if isinstance(item, Exception):
            raise item
        response = requests.Response()
        response.status_code, response._content = item, b'{"success": true}'
        response.headers["Content-Type"] = "application/json"
        return response


@pytest.mark.parametrize("fault", [503, 502, 429, requests.Timeout("slow"), requests.ConnectionError("dropped")])
def test_the_city_is_asked_three_times_then_it_is_an_outage(fault) -> None:
    post = Post(fault)
    with pytest.raises(PortalOutage):
        ask_city("package_search", b'{"q": "trees"}', post=post, sleep=lambda s: None)
    assert [kwargs["data"] for _, kwargs in post.sent].count(b'{"q": "trees"}') == 3


def test_a_try_that_works_after_a_fault_is_the_reply() -> None:
    post = Post(503, requests.Timeout("slow"), 200)
    assert ask_city("status_show", b'{"q": 1}', post=post, sleep=lambda s: None) == PortalReply(200, "application/json", b'{"success": true}')
    url, kwargs = post.sent[-1]
    assert (url, kwargs["data"]) == (f"{PORTAL}/api/3/action/status_show", b'{"q": 1}')
    assert kwargs["headers"] == {"Content-Type": "application/json", "User-Agent": "curl/8"}


@pytest.mark.parametrize("status", [400, 403, 404, 409])
def test_a_refusal_is_not_asked_again(status) -> None:
    post = Post(status)
    assert ask_city("datastore_search_sql", b"{}", post=post, sleep=lambda s: None).status == status
    assert post.calls == 1


def test_retries_end_before_a_copy_would_give_up() -> None:
    """A copy waits 120 seconds. Every try, and every wait between tries, fits in 100."""
    now = [0.0]

    def slow(url, *, timeout, **kwargs):
        now[0] += timeout
        raise requests.Timeout("slow")

    def sleep(seconds: float) -> None:
        now[0] += seconds

    with pytest.raises(PortalOutage):
        ask_city("status_show", b"{}", post=slow, sleep=sleep, clock=lambda: now[0])
    assert 60 <= now[0] <= 100


CANT = b'{"sql": "SELECT now() + interval \'0\' day"}'


class OneBadRequest(Post):
    """A City that is up but can't handle one request: that one gets what is on the list,
    and anything else gets ``others``."""

    def __init__(self, *script, others) -> None:
        super().__init__(*script)
        self.others, self.simple = others, []

    def __call__(self, url, **kwargs):
        if kwargs["data"] == CANT:
            return super().__call__(url, **kwargs)
        self.simple.append((url, json.loads(kwargs["data"])))
        return Post(self.others)(url, **kwargs)


def test_a_request_the_city_cannot_handle_gets_the_citys_own_error(tmp_path) -> None:
    """Found in part B: the City answers HTTP 500 to any query with ``interval '0' day``,
    every time. A copy would be told so, and go on."""
    post = OneBadRequest(500, others=200)
    recorder = Recorder(tmp_path / "r.sqlite", ask=lambda action, body: ask_city(action, body, post=post, sleep=lambda s: None))
    reply = PortalReply(500, "application/json", b'{"success": true}')
    assert (recorder.answer("datastore_search_sql", CANT), recorder.outages) == (reply, 0)
    assert post.calls == 4  # three tries, a simple question of the same kind, and once more
    assert [url for url, _ in post.simple] == [f"{PORTAL}/api/3/action/datastore_search_sql"]
    assert recorder.answer("datastore_search_sql", CANT) == reply and post.calls == 4  # kept, like any reply


@pytest.mark.parametrize("others", [500, 503, 429, requests.Timeout("slow"), requests.ConnectionError("dropped")])
def test_a_500_is_an_outage_when_a_simple_question_fails_too(others) -> None:
    post = OneBadRequest(500, others=others)
    with pytest.raises(PortalOutage, match="HTTP 500"):
        ask_city("datastore_search_sql", CANT, post=post, sleep=lambda s: None)
    assert (post.calls, len(post.simple)) == (3, 1)


def test_a_500_that_has_gone_by_then_was_only_an_outage() -> None:
    post = OneBadRequest(500, 500, 500, 200, others=200)
    assert ask_city("datastore_search_sql", CANT, post=post, sleep=lambda s: None).status == 200


@pytest.mark.parametrize("fault", [429, requests.Timeout("slow"), requests.ConnectionError("dropped")])
def test_only_the_citys_own_error_can_be_about_one_request(fault) -> None:
    post = OneBadRequest(fault, others=200)
    with pytest.raises(PortalOutage):
        ask_city("datastore_search_sql", CANT, post=post, sleep=lambda s: None)
    assert post.simple == []


@pytest.mark.parametrize("last", [429, requests.Timeout("slow")])
def test_the_last_try_must_be_the_citys_own_error_too(last) -> None:
    with pytest.raises(PortalOutage):
        ask_city("datastore_search_sql", CANT, post=OneBadRequest(500, 500, 500, last, others=200), sleep=lambda s: None)


# -- what is not allowed through ----------------------------------------------------------


@pytest.mark.parametrize("action", ["datastore_upsert", "package_create", "datastore_delete", "../../secret"])
def test_an_action_that_is_not_a_read_is_refused_and_logged(tmp_path, action: str) -> None:
    city = City()
    recorder = Recorder(tmp_path / "r.sqlite", ask=city)
    assert recorder.answer(action, b"{}").status == 403
    assert (recorder.refused, city.calls) == ([action], 0)


def test_replay_never_asks_and_a_miss_is_an_error(tmp_path) -> None:
    city = City()
    Recorder(tmp_path / "r.sqlite", ask=city).answer("package_show", b'{"id": "311"}')
    replay = Recorder(tmp_path / "r.sqlite", "replay", ask=city)
    assert replay.answer("package_show", b'{"id": "311"}') == GOOD
    miss = replay.answer("package_show", b'{"id": "trees"}')
    assert miss.status == 404 and b"not in the recording" in miss.body
    assert city.calls == 1


def test_block_answers_only_the_status_check(tmp_path) -> None:
    city = City()
    recorder = Recorder(tmp_path / "r.sqlite", "block", ask=city)
    assert json.loads(recorder.answer("status_show", b"{}").body)["success"] is True
    assert recorder.answer("datastore_search_sql", b'{"sql": "DROP TABLE x"}').status == 403
    assert (recorder.refused, city.calls) == (["datastore_search_sql"], 0)


# -- over HTTP --------------------------------------------------------------------------------


def test_over_http_the_reply_is_unchanged(tmp_path) -> None:
    with Recorder(tmp_path / "r.sqlite", ask=City(REFUSED), port=0) as recorder:
        response = requests.post(f"{recorder.url}/api/3/action/datastore_search_sql", json={"sql": "x"}, timeout=5)
        assert (response.status_code, response.headers["Content-Type"], response.content) == (409, "application/json", REFUSED.body)
        assert requests.get(f"{recorder.url}/api/3/action/package_list", timeout=5).status_code == 403
        assert requests.post(f"{recorder.url}/dataset/new", data=b"x", timeout=5).status_code == 403
        assert recorder.refused == ["GET /api/3/action/package_list", "POST /dataset/new"]
    with pytest.raises(requests.ConnectionError):
        requests.post(f"{recorder.url}/api/3/action/status_show", json={}, timeout=5)


def test_starting_does_not_look_up_the_machines_name(tmp_path, monkeypatch) -> None:
    """Python's own HTTP server does, before it listens. On this Mac that once took 35 seconds."""
    def slow_lookup(*args):
        raise AssertionError("looked up the machine's name")

    monkeypatch.setattr(socket, "getfqdn", slow_lookup)
    with Recorder(tmp_path / "r.sqlite", ask=City(), port=0) as recorder:
        assert requests.post(f"{recorder.url}/api/3/action/status_show", json={}, timeout=5).status_code == 200


def test_everything_asked_is_logged_with_what_became_of_it(tmp_path) -> None:
    recorder = Recorder(tmp_path / "r.sqlite", ask=City(GOOD, PortalOutage("down")))
    for action, body in (("package_show", b'{"id": 1}'), ("package_show", b'{"id": 1}'), ("package_show", b'{"id": 2}'), ("package_create", b"{}")):
        recorder.answer(action, body)
    assert recorder.log() == [("package_show", "asked the City"), ("package_show", "from the recording"),
                              ("package_show", "outage"), ("package_create", "refused")]
