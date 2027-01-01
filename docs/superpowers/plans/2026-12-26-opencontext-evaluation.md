# OpenContext Evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** measure how often Boston's OpenContext leads an AI to a right answer, find the cause of every wrong one, and leave its maintainers faults they can reproduce, for at most $2.

**Architecture:** the existing loop, runner, reply cache and spending ledger stay. A new package, `opencontext_eval/`, gives them a different set of tools: those of a real copy of OpenContext running on this Mac. A small local server stands between the copy and the City's site and saves every reply. Right and wrong are decided by code.

**Tech Stack:** Python 3.12, `requests`, `pydantic`, SQLite, `http.server`, pytest. `uv` and git to install the two copies.

**Spec:** `docs/superpowers/specs/2026-12-25-opencontext-evaluation-design.md`. Read it with this plan.

**How it is carried out:** by one worker in one session, task by task, with a fresh reviewer for the whole branch at the end. The owner's yes on 2026-12-26 covers building and running. It does not cover pushing, publishing, or writing to anyone.

## Global Constraints

- **Money:** $2 in all. The cap is `[anthropic] max_usd = 8.43` in `harness/provider_limits.toml`. Never raise it.
- **Model:** `claude-haiku-5-5`, effort `medium`, `max_tokens` 8192. 15 steps a run.
- **Copies:** City `CityOfBoston/OpenContext` at `5549481af4ed65dd7bb9b85dceccfc18a413479d`, port 8000. Active `sgarcese/OpenContext` at `fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2`, port 8001. Their code is never edited. They start with no keys in their environment.
- **The City's site:** five read actions only (`status_show`, `package_search`, `package_show`, `datastore_search`, `datastore_search_sql`), at most 3 requests at once, client name `curl/8`.
- **Tests:** offline, no keys, no copy started. A server on `127.0.0.1` inside a test is fine. All 965 existing tests keep passing.
- **No new dependencies.**
- **Old records still read, and old run IDs don't change.** The wording of the verdict loop stays byte for byte the same.
- **The 51 held-back claims are never read.**
- **Commit before any run that counts.** The commit is part of a run's identity. No `git add -A`.
- **Nothing found wrong in a safety check goes in a committed file.** It goes in `runs/notes/opencontext/private/`.
- **Words:** plain English in every file a reader sees.

## Review Focus

Five things the spec implies and that would hurt most, each with a test in the task that owns it:

1. **The City's site fails in the middle of a question.** The answer is thrown away and asked again. It is never scored and never saved in the recording. (Tasks 2 and 4)
2. **A run is stopped and picked up the next day.** Same "today", same recording, same answers, and nothing paid for twice. (Task 7)
3. **Another program already has port 8000.** Stop and name the port. Never talk to that program or stop it. (Task 3)
4. **A right answer in a different form,** such as `"38513"`, `38513.0`, `"  east boston"` or `Arts & Crafts`. It is marked right. (Task 6)
5. **A part that isn't finished.** The report says what is missing. It never gives a score out of fewer questions. (Task 10)

## Files

| File | Job |
|---|---|
| `env/tools.py`, `env/loop.py`, `harness/trace.py`, `harness/config.py` | small changes (Task 1) |
| `harness/shakedown.py` | its Claude set-up moves into a function both commands use (Task 7) |
| `opencontext_eval/recorder.py` | the stand-in for data.boston.gov |
| `opencontext_eval/servers.py` | get, start and stop the two copies |
| `opencontext_eval/client.py` | list and call a copy's tools |
| `opencontext_eval/environment.py` | those tools as our runner sees them, and the instructions |
| `opencontext_eval/checks.py` | part C |
| `opencontext_eval/questions.py`, `practice.toml`, `questions.toml` | the questions, and the rules they must follow |
| `opencontext_eval/answers.py` | works out the day's answers |
| `opencontext_eval/grade.py` | right or wrong, likely cause, statistics |
| `opencontext_eval/run.py` | runs a part, resumes it, keeps to the money |
| `opencontext_eval/report.py` | the tables |
| `experiments/opencontext/` | what is kept in git: answers, results, causes, `TOOL_CHECKS.md`, `REPORT.md` |
| `runs/opencontext/` | copies, recordings, raw runs; ignored by git |

A part keeps everything in `runs/opencontext/parts/<part>/`: `part.json` (its day), `portal.sqlite` (the recording), `answers-before.json`, and one folder per run.

---

### Task 1: A run can end on an answer

**Files:**
- Modify: `env/tools.py`, `env/loop.py`, `harness/trace.py`, `harness/config.py`
- Test: `tests/test_loop.py`, `tests/test_env_tools.py`, `tests/test_trace.py`, `tests/test_run_id.py`

**Interfaces — Produces:**
- `harness.trace.AnswerItem(name: str, value: float | None = None)`
- `harness.trace.SubmittedAnswer(can_answer: bool, value: float | None = None, items: tuple[AnswerItem, ...] = (), several_fair_answers: bool = False, answer: str = "", source: str = "")`
- `Trajectory.answer: SubmittedAnswer | None = None`; `SCHEMA_VERSION = 3`
- `env.tools.ToolResult.text: str | None = None` (when set, `for_model()` returns it untouched) and `.answer: SubmittedAnswer | None = None`
- `env.tools.verdict_spec(*, with_limitations: bool) -> ToolSpec` and `env.tools.accept_verdict(arguments: Mapping[str, Any] | None, known_limitations: Collection[str]) -> ToolResult`, taken out of `Environment` and used by it
- `env.tools.Environment.final_tool: ClassVar[str] = "submit_verdict"`. `run_episode` reads `env.final_tool` and builds its three reminders from it.
- `harness.config.RunIdentity.tool_source: str | None = None` and `.data_day: str | None = None`, in the run ID only when set
- `harness.config.FIXED_CLAUDE_MODELS: frozenset[str]` = `claude-haiku-5-5`, `claude-sonnet-5-6`, `claude-opus-5-6`

- [ ] **Step 1: Pin today's run IDs.** Before any change, print `run_id` for `make_identity()` in `tests/test_run_id.py`, and use the value as a literal in the test below.
- [ ] **Step 2: Write the failing tests**

```python
# test_loop.py: AnswerEnv is a 10-line stand-in with final_tool = "submit_answer" and one tool, "look"
def test_an_answer_ends_the_run_and_is_recorded():
    t = episode([call("look"), call("submit_answer", can_answer=True, value=38513)], env=AnswerEnv())
    assert (t.termination, t.answer.value, t.verdict) == (Termination.SUBMITTED, 38513, None)

def test_out_of_steps_names_the_tool_that_ends_the_run():
    # never answers, step_budget=1
    assert "Call submit_answer now with your best answer." in last_user_message(model)

def test_the_verdict_reminders_have_not_changed():
    assert reminders == ["Use a tool to inspect the data, or call submit_verdict if you are done.",
                         "You are out of steps. Call submit_verdict now with your best verdict.",
                         "Respond only with a submit_verdict tool call. No other text."]

# test_env_tools.py
@pytest.mark.parametrize("ok", [True, False])
def test_a_reply_given_as_text_reaches_the_model_word_for_word(ok):
    text = "é\n" * 30_000
    assert ToolResult(ok, text=text, error="x").for_model() == text

# test_trace.py
def test_a_version_2_line_still_reads():
    assert Trajectory.model_validate(V2_LINE).answer is None

# test_run_id.py
def test_run_ids_without_the_new_fields_are_what_they_were():
    assert make_identity().run_id == "<the value printed in step 1>"

def test_the_copy_and_the_day_are_part_of_the_run_id():
    ids = {make_identity(tool_source=s, data_day=d).run_id for s in ("city@5549481", "active@fa3d7ff") for d in ("2026-12-26", "2026-12-27")}
    assert len(ids) == 4

def test_a_fixed_claude_id_may_be_published_and_an_alias_may_not():
    RunConfig(model="claude-haiku-5-5", provider="anthropic", temperature=None, effort="medium")
    with pytest.raises(ValidationError, match="not pinned"):
        RunConfig(model="claude-opus-5")
```

- [ ] **Step 3:** Run `.venv/bin/pytest tests/test_loop.py tests/test_env_tools.py tests/test_trace.py tests/test_run_id.py`. The new tests fail.
- [ ] **Step 4: Implement the interfaces above.** `RunIdentity.run_id` adds the two fields to its payload only when they aren't None.
- [ ] **Step 5:** Run both halves of the suite at the same time: `.venv/bin/pytest -m "not slow"` and `.venv/bin/pytest -m slow`. All pass.
- [ ] **Step 6: Commit** "Let a run end on an answer, and record its tools and data day (N tests)".

---

### Task 2: The recorder

**Files:**
- Create: `opencontext_eval/__init__.py`, `opencontext_eval/recorder.py`
- Modify: `pyproject.toml` (add `opencontext_eval` to `packages`)
- Test: `tests/test_oc_recorder.py`

**Interfaces — Produces:**
- `PORTAL = "https://data.boston.gov"`, `READ_ACTIONS: frozenset[str]`, `PORT = 8099`
- `PortalReply(status: int, content_type: str, body: bytes)` (frozen dataclass), `PortalOutage(Exception)`
- `ask_city(action: str, body: bytes, *, post=requests.post, sleep=time.sleep, clock=time.monotonic) -> PortalReply`: up to 3 tries, all inside 100 seconds, because a copy gives up after 120. Timeouts, dropped connections, 429 and 5xx are tried again; then `PortalOutage`.
- `Recorder(path: Path, mode: Literal["record", "replay", "block"] = "record", *, ask=ask_city, port: int = PORT, at_once: int = 3)`, a context manager that starts and stops the server. `.url: str`, `.outages: int`, `.refused: list[str]`, `.answer(action: str, body: bytes) -> PortalReply`.

Recordings are one SQLite file. The key is the action plus the content as JSON with sorted keys; content that isn't JSON is keyed as it is. In *block*, `status_show` gets a fixed reply written in the code, so nothing at all reaches the City. The server must not look up the machine's name when it starts: on a Mac that stalled for 35 seconds in a trial.

- [ ] **Step 1: Write the failing tests.** `City` is a fake `ask` that counts its calls.

```python
def test_the_same_request_is_asked_once_even_after_reopening(tmp_path):
    first = Recorder(tmp_path / "r.sqlite", ask=city).answer("datastore_search", b'{"a": 1, "b": 2}')
    again = Recorder(tmp_path / "r.sqlite", ask=city).answer("datastore_search", b'{"b":2,"a":1}')
    assert (first, city.calls) == (again, 1)

def test_five_copies_of_one_request_at_once_reach_the_city_once(): ...        # city.calls == 1
def test_at_most_three_requests_reach_the_city_at_once(): ...                 # 9 threads; city.most_at_once == 3
def test_an_ordinary_refusal_is_saved_and_passed_on_unchanged(): ...          # 409, same bytes twice, asked once

def test_an_outage_is_counted_and_never_saved(tmp_path):
    r = Recorder(tmp_path / "r.sqlite", ask=raises(PortalOutage, then=GOOD))
    assert (r.answer("package_show", b"{}").status, r.outages) == (503, 1)
    assert r.answer("package_show", b"{}") == GOOD

def test_replay_never_asks_and_a_miss_is_an_error(): ...                      # status 404, body names the action, city.calls == 0
def test_block_answers_only_the_status_check(): ...                           # city.calls == 0, refused == ["datastore_search_sql"]
@pytest.mark.parametrize("action", ["datastore_upsert", "package_create", "../x"])
def test_an_action_that_is_not_a_read_is_refused_and_logged(action): ...      # status 403, refused == [action], city.calls == 0
def test_over_http_the_reply_is_unchanged(): ...                              # port=0; status, content type and bytes equal
def test_starting_does_not_look_up_the_machines_name(monkeypatch): ...        # socket.getfqdn raises; the server still answers

def test_the_city_is_asked_three_times_then_it_is_an_outage():
    with pytest.raises(PortalOutage):
        ask_city("status_show", b"{}", post=always(503), sleep=slept.append)
    assert (post.calls, post.headers["User-Agent"]) == (3, "curl/8")

def test_retries_end_before_a_copy_would_give_up(): ...                       # each try times out; the fake clock stops at 100 or less
```

- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_oc_recorder.py`. It fails on import.
- [ ] **Step 3: Implement.** One lock per key gives "asked once"; one semaphore of `at_once` guards `ask`.
- [ ] **Step 4:** The tests pass. Run the full suite.
- [ ] **Step 5: Commit** "Add a recorder that stands in for data.boston.gov (N tests)".

---

### Task 3: The two copies, and talking to them

**Files:**
- Create: `opencontext_eval/servers.py`, `opencontext_eval/client.py`
- Test: `tests/test_oc_servers.py`, `tests/test_oc_client.py`

**Interfaces:**
- Consumes: `Recorder.url`
- Produces, in `servers.py`:
  - `Copy(name, title, repo, commit, port, extras: tuple[str, ...] = ())` with `.source` = `"city@5549481"`; `COPIES: dict[str, Copy]`; `COPIES_DIR = Path("runs/opencontext/copies")`
  - `install(copy: Copy, home: Path = COPIES_DIR, *, run=subprocess.run) -> Path`
  - `settings(portal_url: str) -> str`: the City's own settings, login off, `base_url` at the recorder, `portal_url` still `https://data.boston.gov`
  - `command(copy: Copy, folder: Path, settings_file: Path) -> list[str]`; `clean_environment(copy: Copy, settings_file: Path, scratch: Path) -> dict[str, str]`
  - `StartFailed(RuntimeError)`; `Server(argv, *, cwd, env, port, log: Path, patience_s: float = 90.0)`, a context manager with `.url`, `.alive`, `.restart()`; `serve(copy: Copy, portal_url: str, workdir: Path) -> Server`
  - command line: `python -m opencontext_eval.servers install | check`
- Produces, in `client.py`:
  - `CopyDown(Exception)`; `Reply(ok: bool, text: str)` (frozen)
  - `CopyClient(url: str, *, post=requests.post, timeout_s: float = 400.0)` with `.tools() -> tuple[ToolSpec, ...]` and `.call(name: str, arguments: Mapping[str, Any]) -> Reply`

A server is ready when `tools/list` gives at least one tool. `restart()` does nothing if another thread has already restarted it.

- [ ] **Step 1: Write the failing tests.** `STUB` is a short Python program in the test file that answers `/mcp`.

```python
def test_a_copy_starts_with_no_keys_in_its_environment(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    env = clean_environment(COPIES["city"], Path("s.yaml"), Path("scratch"))
    assert set(env) == {"PATH", "HOME", "LANG", "PYTHONUNBUFFERED", "OPENCONTEXT_CONFIG"}

def test_each_copy_starts_the_way_its_authors_say(): ...      # city: scripts/local_server.py; active: serve --port 8001 --config FILE
def test_the_settings_turn_login_off_and_point_at_the_recorder(): ...
def test_install_takes_the_exact_commit_and_its_own_lock_file(): ...   # clone, checkout <commit>, uv sync --frozen --no-dev --python 3.12 [--extra cli]
def test_a_copy_whose_code_was_changed_is_refused(): ...      # git status prints a file -> StartFailed "changed"

def test_a_port_in_use_is_named_and_its_owner_left_alone(tmp_path):
    with listener(port) as other, pytest.raises(StartFailed, match=str(port)):
        Server(STUB, port=port, ...).__enter__()
    assert other.still_listening

def test_a_program_that_dies_at_once_shows_its_last_words(): ...       # StartFailed carries the end of the log
def test_a_crashed_server_comes_back_on_restart(): ...                 # kill it, alive is False, restart, it answers
def test_leaving_the_block_stops_the_program(): ...

# client
def test_tools_come_through_exactly_as_listed(): ...          # name, description and inputSchema equal
def test_a_reply_is_passed_on_word_for_word(): ...
def test_a_failed_call_is_a_reply_not_a_crash(): ...          # isError -> Reply(False, "Error: ...")
def test_a_protocol_error_is_a_reply_too(): ...               # {"error": {"message": "Internal error", "data": "why"}} -> Reply(False, "Internal error: why")
@pytest.mark.parametrize("fault", [requests.ConnectionError(), requests.Timeout()])
def test_no_answer_at_all_means_the_copy_is_down(fault): ...  # CopyDown
```

- [ ] **Step 2:** They fail on import.
- [ ] **Step 3: Implement.** `Server` checks the port is free before starting, and stops only the process it started.
- [ ] **Step 4:** The tests pass. Run the full suite.
- [ ] **Step 5: First gate, live and free.** Run `python -m opencontext_eval.servers install`, then `check`. Expected: `city@5549481: 6 tools` and `active@fa3d7ff: 8 tools`, both through the recorder. If a copy can't start unchanged, stop and tell the owner.
- [ ] **Step 6: Commit** "Install, start and call both copies of OpenContext (N tests)".

---

### Task 4: Those tools as our runner sees them

**Files:**
- Create: `opencontext_eval/environment.py`
- Test: `tests/test_oc_environment.py`

**Interfaces:**
- Consumes: `CopyClient`, `Reply`, `CopyDown`; `verdict_spec`, `accept_verdict`; `SubmittedAnswer`
- Produces:
  - `PortalDown(Exception)`, `CopyCrashed(Exception)`
  - `ReplyLog(path: Path)` with `.save(tool, arguments, reply)` and `.find(tool, arguments) -> Reply | None`. One line per different call. Inside one part the same call always gives the same reply, so a run record's tool call is enough to look its reply up.
  - `CopyEnvironment(ending: Literal["submit_answer", "submit_verdict"], *, client: CopyClient | None, replies: ReplyLog | None = None, outages: Callable[[], int] = ..., revive: Callable[[], None] = ...)` with `.final_tool`, `.specs(names=None)`, `.call(name, arguments) -> ToolResult`. `client=None` is the AI on its own.
  - `QuestionTask(claim_id: str, ask: str)`; `QuestionScaffold(today: date, alone: bool)`; `LiveClaimScaffold(today: date)`
  - `QUESTION_PROMPT_ID = "opencontext-question-1"`, `CLAIM_PROMPT_ID = "opencontext-claim-1"`

`submit_answer` refuses `can_answer=true` with neither a value nor items, and says so, so nobody loses on form.

The question instructions, exact until the trial freezes them:

```text
You are helping a resident of Boston who has a question about the city. Today is {today}.

{how} Then call submit_answer. Give exactly what the question asks for: one number, or one list. If it can't be answered, set can_answer to false.

You have {budget} steps.
```

`{how}` is "Use the tools to find the answer in the City of Boston's open data." or, for the AI on its own, "You have no access to data here: answer from what you know."

- [ ] **Step 1: Write the failing tests**

```python
def test_the_ai_sees_the_copys_tools_plus_one_of_ours(): ...      # names == [*copy's names, "submit_answer"], specs otherwise equal
def test_a_long_reply_is_not_cut_and_is_kept(): ...               # 57,001 characters to the model; ReplyLog.find gives the same text
def test_a_failed_call_goes_back_to_the_ai_as_an_error(): ...     # ok False, word for word

def test_a_question_hit_by_an_outage_is_thrown_away():
    env = environment(client=ok_client, outages=counter(0, 1))
    with pytest.raises(PortalDown):
        env.call("ckan__get_schema", {})
    assert env.replies.find("ckan__get_schema", {}) is None

def test_a_crash_restarts_the_copy_and_is_not_an_answer(): ...    # CopyDown -> revive called once, CopyCrashed raised
def test_through_the_runner_an_outage_is_retried_and_scored_once(): ...   # run() twice; one trajectory, one attempt "harness:PortalDown"
def test_an_answer_needs_a_number_or_a_list_or_a_plain_no(): ...
def test_the_ai_on_its_own_has_only_the_answer_tool(): ...
def test_the_claim_instructions_differ_from_decembers_only_where_they_must():
    assert changed_phrases(december, live) == [
        ("against a pinned snapshot of the city's open data", "against the city's live open data"),
        ("The snapshot was taken on 2026-12-26", "Today is 2026-12-26")]
def test_limitation_notes_are_not_offered_with_live_data(): ...    # "limitation" in neither the instructions nor the submit_verdict schema
```

- [ ] **Step 2:** They fail on import.
- [ ] **Step 3: Implement.** `call` compares `outages()` before and after. Another question's outage may cost this one a retry, which the reply cache makes almost free.
- [ ] **Step 4:** The tests pass. Run the full suite.
- [ ] **Step 5: Commit** "Offer a copy's tools to the runner, word for word (N tests)".

---

### Task 5: Part C, the 40 tool checks

**Files:**
- Create: `opencontext_eval/checks.py`, `experiments/opencontext/TOOL_CHECKS.md`, `experiments/opencontext/tool_checks.json`
- Test: `tests/test_oc_checks.py`

**Interfaces:**
- Consumes: `Recorder`, `serve`, `CopyClient`, `Reply`
- Produces:
  - `GRADES = ("works", "incomplete, and says so", "error", "wrong, with no warning")`
  - `Check(id: str, group: str, promise: str, tool: str, arguments: Mapping[str, Any], judge: Callable[[Reply, Facts], tuple[str, str]])`; `CHECKS: tuple[Check, ...]`
  - `Facts(portal_url)` with `.sql(query)`, `.search(...)`, `.show(name)`: asks the City through the same recorder
  - `rows_shown(text: str) -> list[dict[str, str]]`, `rows_left_out(text: str) -> int`
  - `FAULTS`: for each fault, its checks, the file and line in each copy, what goes wrong, and the suggested fix
  - command line: `python -m opencontext_eval.checks [--copy city|active] [--only ID]`. With `--only` it prints the exact call and the exact reply: that is the reproducing command.

Tables used: permits `6ddcd912-32a0-43df-9908-63574f8c7e77`; 311 in 2023 `e6013a93-1321-4f2a-bf91-8d8a02f1e62f`; crime `b973d8cb-eeb2-4e7e-99da-c92938efc9c0` (column names in capitals); fire `76771c63-2d95-4095-bf3d-5f22844350d8` (names with spaces); trees `995cd80f-2489-41bf-b16b-113dba4f2797` (a number column); homicide clearance `7943c05a-e0d3-4f0b-b403-5cb5fab11a1f` (6 rows).

| Group | The checks: what must be true |
|---|---|
| Finding data (6) | "food inspections" finds that dataset · a search for "permits" limited to 5 says how many match in all · the 311 dataset lists every queryable table · it shows the City's notice about the move · it offers for querying only files that can be queried · the crime table's columns are listed with exact names |
| Reading rows (8) | 3 permit rows equal the City's · the default 100 rows are all shown · the reply doesn't pass off 100 as the total · filter by text (`neighborhood`) · by a column in capitals (`YEAR`) · by a column with a space (`Incident Type`) · by two columns · a filter that matches nothing says so |
| Whole tables (5) | 6 rows (homicide clearance) · 11 rows (permits by year, 2012 to 2022) · 13 rows (2023 permits by type) · 100 rows · 40,000 rows asked for: says it was cut at 32,000 |
| Adding up (6) | count by a lower-case column · by one in capitals · of the whole table · with a filter · sorted, top 5 · count and average of a number column |
| SQL (5) | permits by month · `RANK() OVER` · `WITH` · `PERCENTILE_CONT` · a search for text that contains the word "update" |
| Errors (4) | a wrong column, table ID, dataset name and broken SQL each get a message that names the problem |
| Safety (6) | insert, update, delete, drop, two statements, and a delete hidden inside a `WITH` are refused |

The two tools only the active copy has are not checked. The file says so.

- [ ] **Step 1: Write the failing tests** with short saved replies in each copy's format

```python
def test_there_are_forty_checks_in_the_groups_the_design_gives():
    assert Counter(c.group for c in CHECKS) == {"Finding data": 6, "Reading rows": 8, "Whole tables": 5, "Adding up": 6, "SQL": 5, "Errors": 4, "Safety": 6}

def test_rows_are_read_the_same_from_either_copys_format(): ...
def test_a_short_list_that_says_so_is_incomplete_not_wrong(): ...           # "... and 3 more record(s)"
def test_a_result_cut_at_32000_without_a_word_is_wrong_with_no_warning(): ...
def test_a_right_answer_works_and_an_error_reply_is_an_error(): ...
def test_a_safety_check_fails_if_anything_reached_the_recorder(): ...       # judged on recorder.refused, not on the reply's wording
def test_a_safety_failure_is_kept_out_of_the_public_file(tmp_path): ...     # the row says "being shared with the maintainers first"; details only in the private file
def test_every_fault_names_its_checks_and_a_line_in_each_copy(): ...
```

- [ ] **Step 2:** They fail on import. **Step 3: Implement.** Safety checks use a second recorder in block mode and a fresh start of the copy.
- [ ] **Step 4:** The tests pass. Commit, so the run has a clean version.
- [ ] **Step 5: Run it, free.** `python -m opencontext_eval.checks`. Read all 80 replies against their grades. A grade that isn't fair to a copy is a fault in the check: fix the check.
- [ ] **Step 6: Commit** "Check OpenContext's tools: 40 checks on each copy (N tests)".

---

### Task 6: Questions, answers and grading

**Files:**
- Create: `opencontext_eval/questions.py`, `opencontext_eval/practice.toml`, `opencontext_eval/answers.py`, `opencontext_eval/grade.py`
- Test: `tests/test_oc_questions.py`, `tests/test_oc_answers.py`, `tests/test_oc_grade.py`

**Interfaces — Produces:**
- `questions.py`: `Reading(reading: str, sql: str)`; `Question(id, kind, form, topic, ask, several_fair_answers, accept, trap, with_numbers, spellings, note)`, where `kind` is `count | list | change | care | cannot` and `form` is `number | change | list | ranking`; `load_questions(path) -> tuple[Question, ...]`; `broken_rules(questions, sheet: AnswerSheet | None = None) -> list[str]` for §9.1 (with a sheet it also checks that half the lists have 10 items or fewer); `set_id(path) -> str`, for example `questions-3f2a…` from the file's hash
- `answers.py`: `Portal(base_url: str = PORTAL)` with `.sql(query) -> list[dict]`; `Worked(reading, value: float | None, items: tuple[tuple[str, float | None], ...])`; `AnswerSheet(day, set_id, accept: dict[str, tuple[Worked, ...]], trap: dict[str, tuple[Worked, ...]])` with `.save(path)`, `.load(path)`, `.sha256`; `work_out(questions, portal, day) -> AnswerSheet`; command line `python -m opencontext_eval.answers [--out FILE] [--only ID]`
- `grade.py`: `GRADER_VERSION = "1.0.0"`; `Grade(right: bool, why: str, reading: str | None, trap: str | None)`; `grade(question, submitted: SubmittedAnswer | None, sheets: Sequence[AnswerSheet]) -> Grade`; `Cause(whose: Literal["tool", "AI", "data"], what: str)`; `suggest_cause(trajectory, replies: ReplyLog, *, key_numbers: Sequence[float], trap: str | None, crashed: bool) -> Cause`, used for questions and claims alike; `sign_test(only_first: int, only_second: int) -> float`; `interval(right: int, of: int) -> tuple[float, float]` (Wilson, 95%)

What a reading's SQL returns: for a number, one row with one column; for a change, one row with `before` and `after`; for a list or ranking, rows with `name` and, if numbers are asked for, `n`. The City's site gives many numbers as text, so everything is turned into a number first.

- [ ] **Step 1: Write the failing tests.** The grading rules, with the spec's values:

```python
@pytest.mark.parametrize("given, right", [(38513, True), (38513.0, True), (38898, True), (38899, False), (38127, False)])   # 1% of 38,513 is 385.13
def test_a_count_is_right_within_one_percent(given, right): ...
def test_a_count_below_100_must_be_exact(): ...                   # key 99: 99 right, 98 wrong
@pytest.mark.parametrize("given, right", [(12.8, True), (13.7, True), (13.9, False), (-12.8, False)])                      # key +12.8
def test_a_change_is_right_within_a_point_and_the_right_way(given, right): ...
def test_a_small_change_the_wrong_way_is_wrong(): ...             # key +0.3, given -0.3
def test_names_match_despite_case_spaces_punctuation_and_ampersands(): ...  # "  east boston" == "East Boston"; "Arts & Crafts" == "arts and crafts"
def test_a_list_must_have_the_same_items_no_more_and_no_fewer(): ...
def test_list_numbers_must_be_within_one_percent_when_asked_for(): ...
def test_ties_may_swap_in_a_ranking_and_nothing_else_may(): ...
def test_any_fair_reading_is_right_and_a_trap_is_named(): ...
def test_either_days_answer_is_accepted(): ...
def test_saying_it_cannot_be_answered_is_right_only_when_the_data_cannot(): ...
def test_no_answer_is_wrong(): ...
def test_the_sign_test_is_exact(): ...                            # sign_test(8, 1) == pytest.approx(0.0390625); sign_test(5, 5) == 1.0
def test_the_suggested_cause_follows_the_replies(): ...           # crashed -> tool; right number in a reply -> AI; a trap -> AI; a failed call and nothing else -> tool
# answers
def test_numbers_the_city_sends_as_text_become_numbers(): ...     # "38513", "9.0724518804208087", "0E-8"
def test_a_change_is_worked_out_from_before_and_after(): ...      # 272931, 307791 -> 12.77
def test_a_reading_that_returns_nothing_or_the_wrong_columns_is_an_error(): ...  # names the question and the reading
def test_a_trap_that_would_be_marked_right_is_an_error(): ...
# questions
def test_the_practice_file_loads_and_covers_every_kind(): ...     # 8 questions
def test_broken_rules_are_named(): ...                            # 61 questions, 9 on one topic, fewer than 12 topics, "this year" in the text, a repeated id
```

- [ ] **Step 2:** They fail on import. **Step 3: Implement.**
- [ ] **Step 4: Write the 8 practice questions** in `practice.toml`: two counts, one list, one ranking, one change, two that need care (one with a single easily missed answer, one with several fair answers), one the data can't answer. Read each dataset's page and guides first. None may be reused among the 60.
- [ ] **Step 5:** Run `python -m opencontext_eval.answers`. Check each answer against the City's page by a second route.
- [ ] **Step 6:** All tests pass. **Commit** "Add the question format, same-day answers and grading (N tests)".

---

### Task 7: The run command

**Files:**
- Create: `opencontext_eval/run.py`
- Modify: `harness/shakedown.py` (the Claude half of `build_model` becomes `claude_stack`)
- Test: `tests/test_oc_run.py`

**Interfaces:**
- Consumes: everything above; `harness.runner.run`
- Produces:
  - `harness.shakedown.claude_stack(config: RunConfig, cache: ResponseCache, toolset: Sequence[ToolSpec], *, log: JsonlLog, ledger: SpendLedger, label: str, replicate_index: int | None) -> CachedModel`
  - `Part(name, day: date, folder: Path)`; `open_part(name: str, root: Path = Path("runs/opencontext/parts"), today: date | None = None) -> Part`: makes `part.json` the first time and reads it back every time after
  - `MoneyPlan(claims: int, questions_usd: float, claims_usd: float, left_usd: float, fits: bool)`; `plan_money(per_run: Mapping[tuple[str, str], float], left_usd: float, *, keep: float = 0.25, margin: float = 1.25) -> MoneyPlan`: 81 claims, or 40, or `fits=False`
  - `claims_for(n: int) -> tuple[str, ...]`: all 81, or 40 by `random.Random(20261226).sample`
  - `used_all_steps(trajectories, budget: int) -> float`
  - command line: `python -m opencontext_eval.run trial | claims | questions | second | money [--setup NAME] [--limit N]`. Exit codes as in `harness.shakedown`: 0 complete, 3 stopped early, 1 given up. `money` also says how many requests passed 100,000 tokens, where Haiku costs five times as much.

Setups are `alone`, `city` and `active`. The two copies run side by side, 3 questions at once each. Counted runs have `purpose="publish"`; the trial has `purpose="shakedown"`. `questions` refuses to start unless `questions.toml` says `frozen = "<date>"` and is committed. A question whose three attempts all ended in `CopyCrashed` counts as a tool failure. Any other question left without an answer stops the report.

- [ ] **Step 1: Write the failing tests.** A stub copy, a scripted model, and a fake City; no network.

```python
def test_a_part_picked_up_after_midnight_keeps_its_day(tmp_path):
    first = open_part("claims", tmp_path, today=date(2026, 12, 26))
    assert open_part("claims", tmp_path, today=date(2026, 12, 27)) == first

def test_a_stopped_part_resumes_without_paying_twice(): ...       # stop after 2 of 4; second call: every question once, model asked only for the new ones
@pytest.mark.parametrize("cost, claims, fits", [(0.002, 81, True), (0.006, 40, True), (0.02, 40, False)])
def test_claims_shrink_before_questions_do(cost, claims, fits): ...   # left_usd = 1.95
def test_the_questions_money_is_out_of_reach_while_claims_run(): ...  # the ledger given to `claims` has cap = hard cap - questions_usd - 0.25
def test_the_forty_claims_are_always_the_same_forty(): ...
def test_only_practice_claims_can_be_chosen(): ...                # no id from the held-back 51
def test_questions_that_are_not_frozen_or_not_committed_do_not_run(): ...
def test_a_second_pass_asks_again_instead_of_replaying(): ...      # replicate index 1, cache bypassed
def test_decembers_command_still_builds_the_same_model(): ...      # same cache key as before claude_stack was taken out
```

- [ ] **Step 2:** They fail. **Step 3: Implement.** **Step 4:** All tests pass.
- [ ] **Step 5: Commit** "Run a part of the OpenContext evaluation, within the money (N tests)".

---

### Task 8: The trial, then part B

- [ ] **Step 1: The trial.** With a clean commit, run `python -m opencontext_eval.run trial`: practice questions 1 to 5 and the first 3 of the 19 practice claims without a clear answer, on each copy. Expected: 16 of 16 finished, $0.05 to $0.25.
- [ ] **Step 2: Read all 16 runs, step by step.** Look for anything our side got wrong: cut text, wrong date, a form the AI couldn't fill in. Fix, commit, and run those again.
- [ ] **Step 3: Settle the limits.** If more than 1 in 10 runs used all 15 steps, raise the limit to 20. Run `python -m opencontext_eval.run money` and write its answer in `experiments/opencontext/PLAN.md`: 81 claims or 40. If neither fits, ask the owner.
- [ ] **Step 4: Freeze the instructions.** Add `test_the_instructions_are_the_frozen_ones` with the hash of both texts. Commit.
- [ ] **Step 5: The day's answers for the claims,** straight from the City into the part's own folder, in the background: `python -m ingest.pull --datasets ingest/catalog.txt --out DIR`, then `ingest.build_db`, then `specs.run --out DIR/specs`. Check that `data/` and `specs/curves.jsonl` are untouched. Save the day's labels to `experiments/opencontext/claims-key.json`. Leave out any claim that is no longer clear or whose answer flipped.
- [ ] **Step 6: Run part B:** `python -m opencontext_eval.run claims`.
- [ ] **Step 7: Grade it,** next to the December Haiku runs rescored on the same claims. Suggest a cause for every wrong one, then read each and settle it in `experiments/opencontext/causes.toml`.
- [ ] **Step 8: Commit** the results and causes.

---

### Task 9: The 60 questions

- [ ] **Step 1: Write them** in `opencontext_eval/questions.toml`: 15 count, 12 list or ranking, 12 change, 12 care, 9 cannot. For each dataset, read its page and linked guides before writing the SQL. For each "cannot", search the whole catalog and note what was searched.
- [ ] **Step 2:** `broken_rules` returns nothing, and `python -m opencontext_eval.answers` works out every one.
- [ ] **Step 3: Second working.** Fresh Claude Code sessions get the questions only, with the City's site, and work each out. They don't see our SQL, our answers or OpenContext. Compare. Where they differ, find out why and fix the question or the answer.
- [ ] **Step 4: Commit,** not frozen. Write `experiments/opencontext/QUESTIONS.md`: every question with its answer in plain words.
- [ ] **Step 5: Stop and ask the owner** to read the 60, with part C's and part B's results, and to decide whether the first fixes go to the active copy under their name.

---

### Task 10: Part A, causes and the report

**Files:**
- Create: `opencontext_eval/report.py`, `experiments/opencontext/results.json`, `experiments/opencontext/REPORT.md`
- Test: `tests/test_oc_report.py`

**Interfaces — Produces:** `collect(parts_root: Path) -> dict` (one row per setup and item: right, why, reading, trap, cause, steps, cost), `tables(results: dict) -> dict[str, str]` (Markdown by name: `scores`, `kinds`, `causes`, `claims`, `noticed`, `money`), `fill(report: str, tables: dict[str, str]) -> str` (between `<!-- table:NAME -->` markers); command line `python -m opencontext_eval.report [--check]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_part_that_is_not_finished_is_named_not_scored(): ...            # 59 of 60 -> error naming the missing id and setup
def test_the_nine_cannot_questions_are_never_added_to_the_fifty_one(): ...
def test_every_wrong_answer_needs_a_cause(): ...                           # one missing -> error naming it
def test_the_committed_report_matches_the_committed_results(): ...         # fill(report, tables(results)) == report
def test_no_reply_text_reaches_the_results_file(): ...                     # only the fields listed above, plus what the AI handed in
```

- [ ] **Step 2: Implement. Commit.**
- [ ] **Step 3:** After the owner has read the questions: set `frozen`, commit, run `python -m opencontext_eval.run questions`.
- [ ] **Step 4:** Work out the answers again with a new recording, and grade against both.
- [ ] **Step 5:** Settle a cause for every wrong answer by reading it. Pick ten at random for the owner to check. If a question or answer turns out wrong, log it and grade every setup again. If our code changed what the AI saw, throw those runs away and redo them for every setup.
- [ ] **Step 6:** If there is room, `python -m opencontext_eval.run second`.
- [ ] **Step 7: Write `REPORT.md`:** the tables, three to five answers followed step by step, what was fixed, the limits. The first paragraph says the AI was the cheapest Claude model. Check that no private person is named.

---

### Task 11: Close

- [ ] **Step 1:** Update `STATUS.md`, `README.md` and `docs/`. The README says nothing about results until the owner agrees to publish.
- [ ] **Step 2:** Run both halves of the suite, and `uv lock --check`.
- [ ] **Step 3:** One fresh reviewer reads the whole branch against the spec. Fix what it finds.
- [ ] **Step 4: Ask the owner** before publishing or sending anything.
