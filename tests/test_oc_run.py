"""Running a part: it picks up where it stopped, keeps its day, and keeps to the money.
A stub copy, a scripted model and a fake City; nothing here uses the network."""

from __future__ import annotations

import json
from collections import Counter
from contextlib import nullcontext
from datetime import date
from json import dumps
from types import SimpleNamespace

import pytest
from shakedown_helpers import TurnScript

from claims.split import claims_in, load_split
from env.loop import Message
from env.tools import ToolSpec
from harness import shakedown
from harness.cache import CachedModel, ResponseCache, cache_key
from harness.config import RunConfig, RunIdentity
from harness.errors import ProviderError
from harness.quota import load_limits
from harness.runlog import JsonlLog
from harness.trace import LLMCall, SubmittedAnswer, Termination, Trajectory, read_trajectories
from opencontext_eval import run as oc
from opencontext_eval.answers import AnswerSheet
from opencontext_eval.client import CopyDown, Reply
from opencontext_eval.environment import QuestionTask
from opencontext_eval.portal import Portal
from opencontext_eval.questions import PRACTICE, Question, Reading, set_id
from opencontext_eval.recorder import PortalReply
from opencontext_eval.run import Job, NotReady, Settled, answers_for, carry_out, claims_for, money_for, open_part, plan_money, used_all_steps

DAY = date(2026, 12, 26)
CLEAN = ("abc1234", False)
SEARCH = ToolSpec("ckan__search_datasets", "Search for datasets.", {"type": "object", "properties": {"query": {"type": "string"}}})
ASKS = [("ckan__search_datasets", {"query": "permits"}), ("submit_answer", {"can_answer": True, "value": 5})]


class StubCopy:
    def __init__(self, reply: Reply | Exception = Reply(True, "Found 1 dataset(s)")) -> None:
        self.reply = reply

    def tools(self):
        return (SEARCH,)

    def call(self, name, arguments):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class Meter(TurnScript):
    """A scripted model that runs out of money after so many calls."""

    def __init__(self, script=ASKS, until: int = 10**6) -> None:
        super().__init__(script)
        self.until = until

    def respond(self, messages, tools, tool_choice=None):
        if self.calls >= self.until:
            raise ProviderError("dollar cap: nothing was sent", kind="quota_exhausted")
        return super().respond(messages, tools, tool_choice)


def cached(tmp_path, inner):
    cache = ResponseCache(tmp_path / "cache.sqlite")
    return lambda job, identity, toolset, folder: CachedModel(inner, cache, {"model": "scripted"}, replicate_index=job.replicate or None)


def job(tmp_path, n: int = 4, **more) -> Job:
    tasks = tuple(QuestionTask(f"q{i}", f"Question number {i}?") for i in range(n))
    return Job(**{"part": open_part("questions", tmp_path, DAY), "setup": "city", "kind": "questions", "tasks": tasks, "steps": 15,
                  "purpose": "shakedown", "key_sha256": "k" * 64, "corpus": "questions-1", **more})


# -- a part, and picking it up again ---------------------------------------------------------


def test_a_part_picked_up_after_midnight_keeps_its_day(tmp_path) -> None:
    first = open_part("claims", tmp_path, today=date(2026, 12, 26))
    assert open_part("claims", tmp_path, today=date(2026, 12, 27)) == first
    assert first.day == date(2026, 12, 26) and first.folder == tmp_path / "claims"


def test_a_stopped_part_resumes_without_paying_twice(tmp_path) -> None:
    out_of_money = Meter(until=5)
    outcome, folder = carry_out(job(tmp_path), client=StubCopy(), model_for=cached(tmp_path, out_of_money), git=CLEAN, at_once=1)
    assert outcome.stopped and outcome.scorable == 2
    topped_up = Meter()
    outcome, again = carry_out(job(tmp_path), client=StubCopy(), model_for=cached(tmp_path, topped_up), git=CLEAN, at_once=1)
    assert outcome.complete and again == folder
    assert Counter(t.claim_id for t in read_trajectories(folder / "trajectories.jsonl")) == {"q0": 1, "q1": 1, "q2": 1, "q3": 1}
    assert topped_up.calls == 3  # the third question's first turn was already paid for


def test_a_run_says_what_was_run(tmp_path) -> None:
    _, folder = carry_out(job(tmp_path, 1), client=StubCopy(), model_for=cached(tmp_path, Meter()), git=("abc1234", True))
    identity = json.loads((folder / "run.json").read_text())["identity"]
    assert identity["tool_source"] == "city@5549481" and identity["data_day"] == "2026-12-26"
    assert identity["snapshot_sha256"] == "k" * 64 and identity["corpus_version"] == "questions-1"
    assert identity["git_sha"] == "abc1234" and identity["git_dirty"] is True
    config = identity["config"]
    assert (config["model"], config["effort"], config["max_tokens"], config["step_budget"]) == ("claude-haiku-5-5", "medium", 8192, 15)
    assert config["tools_enabled"] == ["ckan__search_datasets", "submit_answer"] and config["prompt_template_id"] == "opencontext-question-1"
    assert (folder / "replies.jsonl").exists()


def test_the_ai_on_its_own_and_with_a_copy_are_different_runs(tmp_path) -> None:
    alone = job(tmp_path, 1, setup="alone")
    outcome, folder = carry_out(alone, client=None, model_for=cached(tmp_path, Meter([ASKS[1]])), git=CLEAN)
    assert outcome.complete and folder.parent.name == "alone-questions"
    assert json.loads((folder / "run.json").read_text())["identity"]["tool_source"] == "alone"


def test_an_outage_never_uses_up_a_questions_attempts(tmp_path) -> None:
    looks = iter(range(1, 10**6))
    down = dict(client=StubCopy(), git=CLEAN, outages=lambda: next(looks))  # one more outage every time anyone looks
    for _ in range(2):
        outcome, folder = carry_out(job(tmp_path, 1), model_for=cached(tmp_path, Meter()), **down)
        assert outcome.incomplete == ("q0",) and not outcome.gave_up
    assert len((folder / "attempts.jsonl").read_text().splitlines()) > 3
    outcome, _ = carry_out(job(tmp_path, 1), client=StubCopy(), model_for=cached(tmp_path, Meter()), git=CLEAN)
    assert outcome.complete


def test_a_busy_provider_never_uses_up_a_questions_attempts(tmp_path) -> None:
    class Busy(TurnScript):
        def respond(self, messages, tools, tool_choice=None):
            raise ProviderError("temporarily rate-limited upstream", status=429)

    outcome, folder = carry_out(job(tmp_path, 1), client=StubCopy(), model_for=cached(tmp_path, Busy(ASKS)), git=CLEAN)
    assert outcome.incomplete == ("q0",) and not outcome.gave_up
    assert len((folder / "attempts.jsonl").read_text().splitlines()) > 3


def test_a_question_that_keeps_crashing_the_copy_is_given_up_after_three_tries(tmp_path) -> None:
    revived = []
    outcome, folder = carry_out(job(tmp_path, 1), client=StubCopy(CopyDown("gone")), model_for=cached(tmp_path, Meter()), git=CLEAN,
                                revive=lambda: revived.append(1))
    assert outcome.gave_up == ("q0",) and len(revived) == 3
    assert {json.loads(line)["error_class"] for line in (folder / "attempts.jsonl").read_text().splitlines()} == {"harness:CopyCrashed"}


def test_a_second_pass_asks_again_instead_of_replaying(tmp_path) -> None:
    first, second, second_again = Meter(), Meter(), Meter()
    _, one = carry_out(job(tmp_path), client=StubCopy(), model_for=cached(tmp_path, first), git=CLEAN)
    _, two = carry_out(job(tmp_path, replicate=1), client=StubCopy(), model_for=cached(tmp_path, second), git=CLEAN)
    assert first.calls == second.calls == 8 and one != two
    carry_out(job(tmp_path, replicate=1), client=StubCopy(), model_for=cached(tmp_path, second_again), git=("def5678", False))
    assert second_again.calls == 0  # picked up after a commit, it finds its own replies


# -- the day's answers ---------------------------------------------------------------------------


def test_the_answers_are_worked_out_once_and_kept(tmp_path) -> None:
    asked = []

    def city(action, body):
        asked.append(action)
        return PortalReply(200, "application/json", b'{"success": true, "result": {"records": [{"n": "7"}]}}')

    question = Question(id="q", kind="count", form="number", topic="t", ask="How many?", accept=(Reading(reading="all", sql="SELECT 7"),))
    part = open_part("questions", tmp_path, DAY)
    first = answers_for(part, [question], Portal(city), "set-1")
    assert first.accept["q"][0].value == 7 and first.day == DAY
    assert answers_for(part, [question], Portal(city), "set-1") == first and len(asked) == 1
    assert answers_for(part, [question], Portal(city), "set-2").set_id == "set-2" and len(asked) == 2  # the questions changed


# -- which claims ------------------------------------------------------------------------------------


def test_only_practice_claims_can_be_chosen() -> None:
    held_back = set(claims_in("test", load_split()))
    assert len(claims_for(81)) == len(set(claims_for(81))) == 81
    assert not held_back & set(claims_for(81))
    with pytest.raises(ValueError, match="81"):
        claims_for(82)


def test_the_forty_claims_are_always_the_same_forty() -> None:
    forty = claims_for(40)
    assert len(set(forty)) == 40 and set(forty) < set(claims_for(81))
    assert shakedown.sha256_of("\n".join(forty))[:16] == "aa758b2f24ef2d63"


def test_the_trial_is_five_kinds_of_question_and_three_claims_that_do_not_count() -> None:
    questions, claims = oc.trial_items()
    assert [q.kind for q in questions] == ["count", "list", "change", "care", "cannot"]
    assert len(claims) == 3 and not set(claims) & set(claims_for(81))
    assert set(claims) <= set(claims_in("dev", load_split()))


def test_the_trial_tries_every_setup(tmp_path) -> None:
    """The AI on its own has its own instructions, and they are frozen with the rest."""
    questions, claims = oc.trial_items()
    part = open_part("trial", tmp_path, DAY)
    AnswerSheet(day=DAY, set_id=set_id(PRACTICE), accept={}, trap={}).save(part.folder / "answers-before.json")
    jobs = oc._jobs("trial", SimpleNamespace(answer=None), part, None, questions, claims, None)
    assert [j.name for j in jobs] == ["alone-questions", "city-questions", "active-questions", "city-claims", "active-claims"]
    assert {len(j.tasks) for j in jobs if j.kind == "questions"} == {5} and {j.purpose for j in jobs} == {"shakedown"}


def test_claims_whose_answer_moved_are_left_out(tmp_path) -> None:
    lines = [json.loads(line) for line in (shakedown.Path("specs/curves.jsonl")).read_text().splitlines()]
    clear = claims_for(81)
    for record in lines:
        if record["claim_id"] == clear[0]:
            record["label"] = "contradicted" if record["label"] == "supported" else "supported"
        if record["claim_id"] == clear[1]:
            record["label"] = "underdetermined"
    (tmp_path / "curves.jsonl").write_text("\n".join(json.dumps(r) for r in lines) + "\n")
    key = oc.claims_key(tmp_path / "curves.jsonl", DAY)
    assert {clear[0], clear[1]} <= set(key["left_out"]) and set(key["labels"]) == set(clear[2:]) - set(key["left_out"])
    assert key["day"] == "2026-12-26" and set(key["labels"].values()) == {"supported", "contradicted"}


def test_a_claim_two_city_tables_answer_differently_is_left_out() -> None:
    """Even on a day when its answer hasn't moved. Its reason goes in the key with it."""
    gunfire = "hand-bostoncom-20241229-gunfire-down-14"
    key = oc.claims_key(shakedown.Path("specs/curves.jsonl"), DAY)
    assert set(key["left_out"]) == {gunfire} and "Shots Fired" in key["left_out"][gunfire]
    assert set(key["labels"]) == set(claims_for(81)) - {gunfire}


# -- the money ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("cost, claims, fits", [(0.002, 81, True), (0.006, 40, True), (0.02, 40, False)])
def test_claims_shrink_before_questions_do(cost, claims, fits) -> None:
    per_run = {(setup, kind): cost for setup in ("city", "active") for kind in ("questions", "claims")} | {("alone", "questions"): 0.001}
    plan = plan_money(per_run, 1.95)
    assert (plan.claims, plan.fits) == (claims, fits)
    assert plan.left_usd == 1.95 and plan.questions_usd == pytest.approx(1.25 * 60 * (2 * cost + 0.001))


@pytest.mark.parametrize("missing", [("active", "claims"), ("alone", "questions")])
def test_no_plan_is_made_from_a_trial_that_is_not_finished(missing) -> None:
    every = [("alone", "questions"), ("city", "questions"), ("active", "questions"), ("city", "claims"), ("active", "claims")]
    with pytest.raises(NotReady, match=", ".join(missing)):
        plan_money({each: 0.001 for each in every if each != missing}, 1.95)


def test_the_questions_money_is_out_of_reach_while_claims_run(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(shakedown, "ROOT", tmp_path)
    hard = load_limits("anthropic", "claude-haiku-5-5").max_usd
    settled = Settled(steps=15, claims=81, questions_usd=0.80)
    assert money_for("claims", settled).cap_usd == pytest.approx(hard - 0.80 - 0.25)
    assert money_for("questions", settled).cap_usd == hard
    assert money_for("second", settled).cap_usd == pytest.approx(hard - 0.25)
    assert money_for("trial", None).cap_usd == pytest.approx(0.40)  # nothing spent yet, so at most this much more


def ended(*steps: int, tokens: int = 1000, cost: float = 0.001, claim: str = "q") -> Trajectory:
    calls = tuple(LLMCall(step=s, model="m", prompt_hash="h", tokens_in=tokens, tokens_out=10, cost_usd=cost, cached=s % 2 == 0) for s in steps)
    return Trajectory(claim_id=claim, run_id="r", config_hash="c", llm_calls=calls, answer=SubmittedAnswer(can_answer=False), termination=Termination.SUBMITTED)


def test_using_all_steps_means_having_to_be_told_to_finish() -> None:
    assert used_all_steps([ended(0, 1, 2), ended(*range(15)), ended(*range(16)), ended(*range(17))], 15) == 0.5
    assert used_all_steps([], 15) == 0.0


def test_the_trials_cost_counts_replayed_turns_at_what_they_cost(tmp_path) -> None:
    folder = tmp_path / "trial" / "city-questions" / "abc"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps({"run_id": "abc", "identity": {"replicate_index": 0}}))
    (folder / "trajectories.jsonl").write_text(ended(0, 1, claim="a").model_dump_json() + "\n" + ended(0, 1, 2, 3, tokens=120_000, claim="b").model_dump_json() + "\n")
    trial = oc.trial_costs(tmp_path / "trial")
    assert trial.per_run == {("city", "questions"): pytest.approx(0.003)}
    assert (trial.runs, trial.requests, trial.long_requests) == (2, 6, 4)


# -- what a run that counts asks for first ----------------------------------------------------------------


def test_questions_that_are_not_frozen_or_not_committed_do_not_run(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(oc, "PARTS", tmp_path / "parts")
    monkeypatch.setattr(oc, "load_settled", lambda: Settled(15, 81, 0.8))
    questions = tmp_path / "questions.toml"
    monkeypatch.setattr(oc, "QUESTIONS", questions)
    monkeypatch.setattr(oc, "git_state", lambda: ("abc1234", False))
    assert oc.main(["questions"]) == 1 and "no questions yet" in capsys.readouterr().err
    questions.write_text('[[question]]\nid = "q"\nkind = "cannot"\nform = "number"\ntopic = "t"\nask = "?"\n')
    assert oc.main(["questions"]) == 1 and "frozen" in capsys.readouterr().err
    questions.write_text('frozen = "2026-12-26"\n' + questions.read_text())
    monkeypatch.setattr(oc, "git_state", lambda: ("abc1234", True))
    assert oc.main(["questions"]) == 1 and "commit" in capsys.readouterr().err
    assert not (tmp_path / "parts").exists()


def test_claims_do_not_run_before_the_limits_are_settled_and_the_answers_known(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(oc, "PARTS", tmp_path / "parts")
    monkeypatch.setattr(oc, "git_state", lambda: ("abc1234", False))
    monkeypatch.setattr(oc, "LIMITS", tmp_path / "limits.toml")
    monkeypatch.setattr(oc, "CLAIMS_KEY", tmp_path / "claims-key.json")
    assert oc.main(["claims"]) == 1 and "limits.toml" in capsys.readouterr().err
    (tmp_path / "limits.toml").write_text("steps = 15\nclaims = 81\nquestions_usd = 0.8\n")
    assert oc.main(["claims"]) == 1 and "claims-key.json" in capsys.readouterr().err


# -- December's command, unchanged ------------------------------------------------------------------------------


def test_decembers_command_still_builds_the_same_model(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(shakedown, "ROOT", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    config = RunConfig(model="claude-haiku-5-5", provider="anthropic", temperature=None, effort="medium", max_tokens=8192, purpose="shakedown")
    identity = RunIdentity(config=config, snapshot_sha256="a" * 64, git_sha="abc1234", scorer_version="1.2.0", corpus_version="0.2.0")
    planned = shakedown.PlannedRun("haiku", identity, ("c0",), "use", 1, 900.0, 3)
    tools = [ToolSpec("look", "Look something up.", {"type": "object", "properties": {"q": {"type": "string"}}})]
    model = shakedown.build_model(planned, ResponseCache(tmp_path / "c.sqlite"), tools)
    key = cache_key(model.identity, [Message("system", "s"), Message("user", "u")], tools, None, model.replicate_index)
    assert key == "9aa2419bc2ba148d3e7e7ff27b79220f2dae1fdc9a4097acbcd42d4467d15ab6"  # before claude_stack was taken out


def test_a_paid_request_is_charged_and_logged_and_asking_again_is_free(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(shakedown, "ROOT", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    sent = []
    monkeypatch.setattr("env.claude.ClaudeModel._send", lambda self, url, payload, timeout: sent.append(payload) or {
        "id": "msg_1", "model": "claude-haiku-5-5", "stop_reason": "end_turn", "content": [{"type": "text", "text": "hello"}],
        "usage": {"input_tokens": 1000, "output_tokens": 100}})
    config = RunConfig(model="claude-haiku-5-5", provider="anthropic", temperature=None, effort="medium", max_tokens=8192, purpose="shakedown")
    identity = RunIdentity(config=config, snapshot_sha256="a" * 64, git_sha="abc1234", scorer_version="1", corpus_version="1")
    ledger = money_for("questions", Settled(15, 81, 0.8))
    model = oc.paid_model(ResponseCache(tmp_path / "c.sqlite"), ledger)(job(tmp_path), identity, [SEARCH], tmp_path / "out")
    for _ in range(2):
        assert model.respond([Message("user", "hi")], [SEARCH]).content == "hello"
    assert len(sent) == 1 and [t["name"] for t in sent[0]["tools"]] == ["ckan__search_datasets"]
    assert ledger.spent() == pytest.approx((1000 * 0.10 + 100 * 0.50) / 1e6)
    [logged] = [json.loads(line) for line in (tmp_path / "out" / "requests.jsonl").read_text().splitlines()]
    assert logged["cost_usd"] == pytest.approx(ledger.spent())


# -- the whole command: what it hands to each of its parts ------------------------------------

LONG_AGO = date(2026, 1, 2)
VERDICT = ("submit_verdict", {"verdict": "supported", "computed_value": -3.2, "reasoning": "Counted both years."})


@pytest.fixture
def whole(tmp_path, monkeypatch) -> SimpleNamespace:
    """`_run_part` itself. Stand-ins for the City, the copies and the model write down what they get."""
    seen = SimpleNamespace(prompts=[], calls=0, down=0, parts=tmp_path / "parts")
    city = SimpleNamespace(url="http://127.0.0.1:1", outages=0, answer=None)

    class Copy(StubCopy):
        def call(self, name, arguments):
            if seen.down:  # the City fails, and the copy passes that on as an error of its own
                seen.down -= 1
                city.outages += 1
                return Reply(False, "HTTP 503")
            return super().call(name, arguments)

    class Model(TurnScript):
        def respond(self, messages, tools, tool_choice=None):
            seen.calls += 1
            seen.prompts.append(messages[0].content)
            return super().respond(messages, tools, tool_choice)

    def stack(config, cache, toolset, *, log, ledger, label, replicate_index):
        names = [t.name for t in toolset]
        script = ([ASKS[0]] if SEARCH.name in names else []) + [ASKS[1] if "submit_answer" in names else VERDICT]
        return CachedModel(Model(script), cache, {"model": "scripted", "tools": names, "setup": label.split("/")[2]}, replicate_index=replicate_index)

    (tmp_path / "limits.toml").write_text("steps = 6\nclaims = 81\nquestions_usd = 0.6\n")
    for name, stand_in in {
        "PARTS": seen.parts, "LIMITS": tmp_path / "limits.toml", "git_state": lambda: CLEAN, "Recorder": lambda path: nullcontext(city), "claude_stack": stack,
        "serve": lambda copy, url, folder: nullcontext(SimpleNamespace(url=url, restart=lambda: None)), "CopyClient": lambda url: Copy(),
        "answers_for": lambda *of: SimpleNamespace(sha256="k" * 64),
    }.items():
        monkeypatch.setattr(oc, name, stand_in)
    monkeypatch.setattr(shakedown, "ROOT", tmp_path)
    for part in ("questions", "claims"):
        open_part(part, today=LONG_AGO)
    return seen


def identities(folder) -> list[dict]:
    return [json.loads(f.read_text())["identity"] for f in sorted(folder.rglob("run.json"))]


@pytest.mark.parametrize("part, setups", [("questions", 3), ("claims", 2)])
def test_every_setup_is_told_the_parts_day_and_keeps_to_the_settled_steps(whole, part: str, setups: int) -> None:
    assert oc._run_part(part, None, 1) == 0
    runs = identities(whole.parts / part)
    assert len(runs) == setups and {r["config"]["step_budget"] for r in runs} == {6}
    assert whole.prompts and all(LONG_AGO.isoformat() in p and date.today().isoformat() not in p for p in whole.prompts)


def test_the_second_pass_asks_the_same_questions_anew(whole) -> None:
    assert oc._run_part("questions", None, 1) == 0
    first = whole.calls
    assert oc._run_part("second", None, 1) == 0
    assert whole.calls == 2 * first  # nothing came from the first pass's saved replies
    assert Counter(r["replicate_index"] for r in identities(whole.parts / "questions")) == {0: 3, 1: 3}
    assert not (whole.parts / "second").exists() and {r["data_day"] for r in identities(whole.parts / "questions")} == {LONG_AGO.isoformat()}


def test_the_run_hears_of_an_outage_and_asks_that_question_again(whole) -> None:
    whole.down = 1
    assert oc._run_part("questions", ["city"], 1) == 0
    folder = next((whole.parts / "questions" / "city-questions").iterdir())
    assert "harness:PortalDown" in [a["error_class"] for a in JsonlLog(folder / "attempts.jsonl").read()]
    (ended,) = read_trajectories(folder / "trajectories.jsonl")
    assert all(c.ok for c in ended.tool_calls)


# -- a free model from another company, instead of Claude ---------------------------------------

FREE = "maker/thinker-9:free"
LISTED = {"id": FREE, "canonical_slug": "maker/thinker-9-20261015", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools", "tool_choice"]}


@pytest.fixture
def free(whole, tmp_path, monkeypatch) -> SimpleNamespace:
    """`_run_part` with a free model. OpenRouter is a stand-in that writes down what it is sent, and answers like a model."""
    whole.sent, whole.runs = [], tmp_path / "models" / "maker_thinker-9"

    def post(url, json, headers, timeout):
        whole.sent.append(json)
        looks = SEARCH.name in [t["function"]["name"] for t in json["tools"]] and not any(m["role"] == "tool" for m in json["messages"])
        name, arguments = ASKS[0] if looks else ASKS[1]
        call = {"id": f"c{len(whole.sent)}", "type": "function", "function": {"name": name, "arguments": dumps(arguments)}}
        body = {"id": "gen-1", "model": FREE, "choices": [{"message": {"content": "", "tool_calls": [call]}, "finish_reason": "tool_calls"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 10, "cost": 0}}
        return SimpleNamespace(status_code=200, headers={}, text="", json=lambda: body)

    monkeypatch.setattr("requests.post", post)
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(oc, "listed_models", lambda: [LISTED])
    monkeypatch.setattr(oc, "MODELS", tmp_path / "models")
    monkeypatch.setattr(oc, "money_for", lambda *of: pytest.fail("the money has no part in this"))
    return whole


def test_a_free_model_gets_a_folder_of_its_own_and_is_known_by_its_fixed_version(free) -> None:
    assert oc._run_part("questions", None, 1, FREE) == 0
    configs = [r["config"] for r in identities(free.runs / "questions")]
    assert len(configs) == 3 and {c["purpose"] for c in configs} == {"publish"} and {c["step_budget"] for c in configs} == {6}
    assert {(c["model"], c["model_digest"], c["provider"], c["temperature"], c["effort"]) for c in configs} == {(FREE, "maker/thinker-9-20261015", "openrouter", None, None)}
    assert not identities(free.parts)  # what the report is made from is not touched


def test_every_setup_draws_on_one_daily_allowance(free, tmp_path) -> None:
    assert oc._run_part("questions", None, 2, FREE) == 0
    assert json.loads((tmp_path / "quota" / "openrouter.json").read_text())["requests"] == len(free.sent) == 2 * (1 + 2 + 2)


def test_a_free_models_trial_is_the_practice_questions_and_no_claims(free) -> None:
    assert oc._run_part("trial", ["city"], None, FREE) == 0
    [run] = identities(free.runs / "trial")
    assert run["config"]["purpose"] == "shakedown" and run["corpus_version"] == set_id(PRACTICE)
    [ended] = [list(read_trajectories(f)) for f in free.runs.rglob("trajectories.jsonl")]
    assert len(ended) == 5


def test_only_a_model_that_costs_nothing_and_has_a_fixed_version_is_asked(monkeypatch, free, capsys) -> None:
    for model, changed, why in [("maker/thinker-9", {}, ":free"), ("maker/other:free", {}, "today"), (FREE, {"pricing": {"prompt": "0", "completion": "0.0000004"}}, "price"),
                                (FREE, {"supported_parameters": ["temperature"]}, "tools"), (FREE, {"canonical_slug": "maker/thinker-9"}, "version")]:
        monkeypatch.setattr(oc, "listed_models", lambda changed=changed: [{**LISTED, **changed}])
        assert oc.main(["questions", "--model", model]) == 1 and why in capsys.readouterr().err
    assert not free.sent and not free.runs.exists()


def test_the_list_of_models_is_asked_for_without_the_key(monkeypatch) -> None:
    asked = []
    monkeypatch.setattr("requests.get", lambda url, **more: asked.append((url, more)) or SimpleNamespace(json=lambda: {"data": [LISTED]}, raise_for_status=lambda: None))
    assert oc.listed_models() == [LISTED] and asked[0][0] == "https://openrouter.ai/api/v1/models" and "headers" not in asked[0][1]
