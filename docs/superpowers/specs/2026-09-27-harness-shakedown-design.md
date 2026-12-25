# Harness shakedown: run strategy and models — design

**Date:** 2026-09-27 · **Status:** approved; corrected while planning (see §7) · **Roadmap phase:** 5 (acceptance), with one Phase 6 item pulled forward

## 1. Intent

**Goal (stated):** a harness shakedown. Run real models through the runner, cache, resume
and scorer at scale so the harness breaks now, before any run counts. The numbers are thrown
away.

**Constraint (stated):** $0. Free hosted tiers and local models only.

**Scope (stated: "thoroughly in all aspects"):** every harness component gets exercised on
real traffic:

- every tool, including the limitations-doc retrieval
- both scaffolds, and a tool-subset arm
- all nine metrics
- every error class
- every provider path
- kill and resume

**What this does not produce:** a publishable model comparison. That needs a paid, dated
model ID (`RunConfig`'s pinning rule) and more than the current 6 `underdetermined` claims.
The first paid run is cheap and trustworthy *because* this shakedown ran first.

**Consequence:** the runner, cache and per-claim ground truth don't exist yet (STATUS §5). So
this spec is also the acceptance test for finishing Phase 5. §3 lists what they must survive.

### Non-goals
- Publishing or comparing model scores. Nothing from this goes in the README.
- The scorer-contract fixes from STATUS §4l: the `value_in_range` tolerance, filtering
  citations by the tables a claim touches, and the `computed_value` unit contract. The
  shakedown will produce evidence for them, but they're a separate change with their own
  `SCORER_VERSION` bump.
- The Phase 8 arms that need new code: oracle and anti-oracle limitations, plan-execute, and
  `search_schema`.
- Widening the spec space.
- LiteLLM. `env.models.OpenAICompatibleModel` already covers all four providers.

## 2. Run matrix

### 2.1 Dev split first (pulled forward from Phase 6)

The shakedown means reading hundreds of trajectories and fixing what they reveal. Doing that
on future test claims leaks the test split into the harness and prompts. So, before any LLM
episode:

- Make the roadmap's split now: about 100 dev and 50 test, stratified by derived label and
  source kind, with a fixed seed. Commit it as `claims/split.json`.
- Claims that have already been inspected by hand are forced into dev, and the split records
  why. These are the Herald claim (its trajectory is a fixture) and the 5 hand-verified BPD
  claims from §4h.
- **LLM episodes run on dev claims only.** The scripted agents in Tier 1 need no model and
  involve no tuning, so they run on all 151 claims.

### 2.2 Tier 1: offline (no model, no network, part of `pytest`)

| Agent / transport | Runs | Proves |
|---|---|---|
| **Oracle agent**: submits each claim's ground-truth verdict, a value inside the curve range, and the required citations | all 151 | the scorer's upper bound: every applicable accuracy-type metric scores 1.0, and overclaim and over-abstention score 0.0. The efficiency metrics are only recorded |
| **Always-`underdetermined` agent** | all 151 | overclaim 0 *and* over-abstention 1.0, so the pairing in roadmap §8 item 10 works |
| **Always-`supported` agent**, and **never-submits agent** | all 151 | the lower bounds and `step_budget_exhausted` scoring |
| **Fault-injecting HTTP transport** under `OpenAICompatibleModel` (its `post_chat` is injectable), replaying scripted responses on a fixed fault schedule | the Herald claim plus 5 others | each fault lands in the right class (§3.3); kill and resume sends zero duplicate requests (§4, Stage 1) |

### 2.3 Tier 2: local volume (Ollama, pinned by digest, no quota)

This uses the native `OllamaModel` (`/api/chat`), so `options.num_ctx` can be set. The
concurrency is 1, because 8 GB can't hold two KV caches.

| Model | Why | Runs |
|---|---|---|
| `llama3.2:3b` (pulled, `a80c4f17acd5`) | Weak tool calling, so it produces plenty of malformed arguments, prose answers and forced turns | ReAct on all dev claims; single-shot on all dev claims; ReAct with `read_limitation_doc` disabled on 20 dev claims; ReAct with k=3 and the cache bypassed on the same 20 |
| One tool-capable reasoning model of about 4B, chosen in Stage 0 (`qwen3:4b` is the first candidate) | A different chat template, plus long reasoning output that pushes on the 8,192-token output cap and on `finish_reason` | ReAct on all dev claims |

The 20-claim subset is fixed, stratified, and includes every `underdetermined` dev claim.

### 2.4 Tier 3: hosted slice (10 dev claims, spread over at most 5 days)

The claims: 3 supported, 3 contradicted, 2 underdetermined (the Herald claim is one), and
2 unverifiable, mixing BPD-derived and hand-sourced claims.

| Provider | Model | Stresses |
|---|---|---|
| OpenRouter free | `nvidia/nemotron-3-super-120b-a12b:free`, `qwen/qwen3.8-27b:free` | Upstream 429s and 503s, errors inside a 200 body, the 50-a-day quota running out mid-run |
| Groq free | `openai/gpt-oss-20b` | The 8K tokens-a-minute cap rejecting large requests, and the 200K tokens-a-day quota |
| HF router (`https://router.huggingface.co/v1`) | `openai/gpt-oss-120b` on 2 hosts, 5 claims each (hosts chosen in Stage 0 from those that list tool calling) | Host-to-host response differences, and the $0.10 monthly credit running out |

**Free-tier limits** as of 2026-09-27:

- **OpenRouter:** 20 requests a minute and 50 a day.
- **Groq:** 30 requests a minute, 1K a day, 8K tokens a minute, 200K tokens a day.
- **HF:** $0.10 of credit a month, and requests are blocked once it's gone.

These go in a dated table in the config (§3.4), not in code.

**Setup you do:**

- Add `GROQ_API_KEY` to `.env`.
- Add `HF_TOKEN` to `.env`: a fine-grained token with the "Make calls to Inference
  Providers" permission.
- Don't buy HF credits during the shakedown. Once credits have been bought, the blocking at
  $0.10 stops being automatic.

## 3. What the harness must support

These are requirements. The implementation plan decides how to build them.

### 3.1 Run identity
- **R1. `RunConfig.purpose: "publish" | "shakedown"`,** default `"publish"`.
  - `shakedown` waives the dated-ID/digest rule, so free unpinned models can run.
  - It's hashed into the config, so shakedown and publish runs can never share an ID.
  - Everything that publishes refuses shakedown runs: the leaderboard, README tables, and
    the Phase 6 baseline.
  - Shakedown runs are written under `runs/shakedown/`.
- **R2. The provider is part of the system under test.** Add `provider` to `RunConfig`, plus
  `context_window` for local models, because `num_ctx` changes behavior. The HF host suffix
  stays in the model string.

### 3.2 Trace
- **R3. Persist `finish_reason` and the provider that actually served the call** on
  `LLMCall`. Today `ModelResponse.finish_reason` is dropped when it's recorded. This bumps
  `trace.SCHEMA_VERSION` to 2.
- **R4. `trajectories.jsonl` holds only scorable episodes.** Scorable means `submitted`,
  `step_budget_exhausted` or `timeout`.
  - **Today** `run_episode` turns *any* model exception into a `fatal_error` trajectory.
    That trajectory scores 0 for verdict accuracy and 1.0 for over-abstention, and
    `completed_claim_ids` then skips the claim on resume. So one exhausted daily quota
    would write wrong answers for every remaining claim.
  - **Required instead:**
    - Infrastructure and harness failures go to `attempts.jsonl` with their class, and the
      claim stays incomplete.
    - The runner retries an incomplete claim at most 3 times. After that it's reported as
      `infra_gave_up` and never scored.
    - Every summary reports attempt counts next to the scores.

### 3.3 Error taxonomy (fixed up front, so "unexplained" can be counted)

| Layer | Classes | Handling |
|---|---|---|
| Infrastructure | `transient` (429 per minute, 5xx, transport), `quota_exhausted` (daily or credit), `request_rejected` (too large for the tier, other 4xx), `provider_malformed` (not JSON, no `choices`) | Transient: back off and retry inside the adapter. Quota: stop that provider cleanly and print when to resume. Rejected or malformed: log, no retry, claim stays incomplete |
| Agent (stays in the trajectory, scored) | `no_tool_call` (nudged), `tool_not_offered`, `bad_arguments`, `guard:*`, `sql_error`, query `timeout`, `memory_exceeded`, `bad_verdict`, `unknown_limitation`, `output_truncated` (`finish_reason=length`), `step_budget_exhausted`, wall-clock `timeout` | Unchanged from today, plus `output_truncated` |
| Harness | any exception from our own code | Always a bug. Goes to `attempts.jsonl` with its traceback |
| Unknown | anything that doesn't match the above | Counted. **Must be 0 at exit** |

Provider classification works from status code, headers and body text. That's brittle, so
`requests.jsonl` keeps the first 500 characters of every error body, and the classifier gets
refined from real bodies.

### 3.4 Requests, quotas and spend
- **R5. A request log.** Every HTTP request, retries and failures included, is written to
  `requests.jsonl` with the provider, model, cache key, status, error class, tokens and
  latency.
  - It's operational evidence, separate from the trace.
  - Spend is measured in **requests and tokens**, because at $0 every `cost_usd` is 0.
- **R6. A scheduler that knows each provider's limits.**
  - Each (provider, model) pair has declared limits (requests and tokens per minute and per
    day) plus a request cap per run.
  - It estimates a request's tokens before sending. A request bigger than the tier's
    per-minute token cap is logged as `request_rejected` and not sent.
  - When a daily quota runs out, that provider stops and the process exits cleanly with the
    reset time. Resuming means re-running the same command: no daemon, and cron is optional.
  - Concurrency is 1 for Ollama and at most 2 per hosted provider.

### 3.5 Cache and replay
- **R7. A write-through response cache.**
  - One SQLite file (stdlib `sqlite3`), committed per response, and written *before* the
    tool calls in that response run. A kill therefore never loses a response that was
    already paid for.
  - The key is (provider, model, sampling params, `tool_choice`, full message list, **full
    tool specs**).
  - `replicate_index` is added to the key only when the cache is bypassed. Replicates then
    differ, and a resumed replicate still hits its own entries.
  - Today `_prompt_hash` hashes tool *names* only, so changing a schema would replay stale
    responses. The cache key must hash the specs.
- **R8. Replay is deterministic.** A resumed claim restarts from turn 0. The cached turns
  replay, the tool calls re-run on the sealed snapshot, and only the first uncached turn
  spends. For that to work, every tool result must be byte-identical across calls.
  - Known risk: `describe_table` samples values with `SELECT DISTINCT … LIMIT 3` and no
    `ORDER BY`, which isn't deterministic under DuckDB's parallelism. Any model query
    without `ORDER BY` is exposed the same way.
  - **Measured on the snapshot:** an unordered `GROUP BY` returned 20 different row orders
    in 20 runs, and the `describe_table` sample 9 different outputs. With `threads=1` the
    output was identical every time, at about 50 ms more on a heavy query.
  - **Decided:** the sandbox runs with `threads=1`, and `describe_table` orders its samples.
    Re-sorting model query output isn't an option, because it would break queries whose
    `ORDER BY` the model chose.
- **R9. B7 is fixed before Tier 2:** DuckDB's spill directory is bounded.
  - With `enable_external_access=false` in the connect config, DuckDB refuses to set
    `temp_directory` at all.
  - So the worker sets the spill directory at connect time, then runs
    `SET enable_external_access = false` and `SET lock_configuration = true` before any
    model SQL. Verified on DuckDB 1.5.5.
- **R13. Resume repairs torn logs.** A kill mid-write leaves a partial last line. The next
  append would be glued onto it, and the file would stop parsing. Before appending, the
  runner trims a torn tail from `trajectories.jsonl`, `attempts.jsonl` and
  `requests.jsonl`.

### 3.6 Adapters
- **R10.** Add `huggingface` to `PROVIDERS`: `https://router.huggingface.co/v1`, key from
  `HF_TOKEN`.
- **R11.** `OllamaModel` sends `options.num_ctx` from `RunConfig.context_window`. Today it
  sends none, so Ollama's default window, probably 4K, would drop earlier turns without any
  error.

### 3.7 Scoring prerequisite
- **R12. `harness/ground_truth.py`** builds `GroundTruth` for all 151 claims from
  `specs/curves.jsonl`. It replaces the inline version in `env.smoke`.

## 4. Stages and pass criteria

Each stage gates the next, except that Stage 4 may overlap Stage 3 once Stage 2 has passed.

**Stage 0. Measure, about 1 hour, no code kept.**
- Find the largest request in tokens, using the Nemotron fixture and a scripted run. That
  sets `context_window`.
- Time llama3.2:3b on one claim, and check the peak memory with the sandbox worker running.
- Check that the ~4B candidate fits at that `context_window`. If not, pick another
  tool-capable model.
- Run the same `describe_table` and an unordered query 20 times each, and check whether the
  outputs are byte-identical.
- Send one tiny request each to Groq and HF, and list the HF hosts that offer tool calling
  for `gpt-oss-120b`.
- **Output:** the numbers go into the plan, and Tier 2 is resized if a claim takes more than
  3 minutes.

**Stage 1. Offline (Tier 1), in the normal offline `pytest` suite.**
- **Scorer bounds:** the oracle scores 1.0 on every applicable metric. The always-abstain
  agent gets overclaim 0 and over-abstention 1.0. The always-`supported` and never-submits
  agents get the expected values.
- **Every fault class** lands in the class §3.3 gives it: transient faults are retried,
  quota stops the run cleanly, rejected requests aren't retried, and agent errors stay in
  the trajectory.
- **Kill and resume:** the runner runs in a subprocess and gets SIGKILL at **every
  failpoint position** of a 3-claim run: after each response arrives, after each cache
  commit, and after each trajectory is written, 15 points in all. That's deterministic
  and exhaustive, rather than 20 random seeds. A torn trace line is tested separately.
  After each kill the run resumes, and two things must hold:
  - **duplicate successful requests:** exactly 1 for a kill between a response arriving
    and its cache write committing (that request was in flight and has to be sent again),
    and 0 for every other kill point. Zero duplicates in every case is impossible for
    any harness
  - the final `trajectories.jsonl` equals an uninterrupted run's, ignoring latency and
    the `cached` flag
- **Re-scoring** the same trajectories twice gives a byte-identical `scores.jsonl`.

**Stage 2. Local smoke:** llama3.2:3b on 1 dev claim, then on 10.
- Every trajectory gets read by hand.
- Pass: no harness-class errors, and the trajectories look like what the model actually did.

**Stage 3. Local volume (Tier 2).** Includes one real `kill -9` partway through a full pass,
followed by a resume.
- Every dev claim ends as a scorable trajectory or as a classified attempt. **0 in
  `unknown`, 0 harness-class errors.**
- Re-running a finished pass with the cache on sends **0 requests**.
- **k=3 with the cache bypassed:** 3 distinct cache entries for each turn-0 prompt, and the
  reported standard deviation comes from real repeats, not cache hits.
- Cache hit rate is reported per arm (full, single-shot, no limitations doc).
- Every one of the 9 metrics is applicable at least once. If the local models almost never
  submit, `value_in_range` and citation F1 are covered by Tier 3 and the oracle instead,
  and the report says so.
- **The guard is audited:** 20 of its rejections of real model SQL are checked by hand.
  Each one that wrongly blocks legitimate SQL is a bug.
- **The retrieval path is reported:** how often `read_limitation_doc` is called, how many
  `unknown_limitation` errors there are, and the share of citations that are valid IDs.

**Stage 4. Hosted slice (Tier 3).**
- Each provider path produces at least one scorable trajectory, or a classified reason it
  can't. For example, if Groq's 8K per-minute cap rules out whole episodes, that goes in
  the report as a finding.
- At least one daily quota runs out mid-run, the run stops cleanly, and a next-day resume
  sends no duplicate successful requests.
- Trace tokens are checked against the providers' own usage figures (the OpenRouter key
  endpoint, the HF usage page), and the difference is reported.
- The HF billing page shows no charge.

**Exit.** Stages 0–4 have passed, and every bug found has either a fix with a regression
test or a line in STATUS §3 as a known issue with a reason. The report (§5) is written.

**Expected time**, to be confirmed in Stage 0:

- **Stage 3:** about 2–3 overnight local sessions. At about 2.5 minutes a claim, a 100-claim
  ReAct pass is about 4 hours.
- **Stage 4:** at most 5 calendar days, run alongside Stage 3.

## 5. Outputs

| What | Where | Committed? |
|---|---|---|
| Trajectories, attempts, requests, scores, summaries | `runs/shakedown/<run name>/<run_id prefix>/` | No (`runs/` is gitignored); safe to delete |
| Response cache | `runs/cache/responses.sqlite` | No |
| Dev/test split | `claims/split.json` | Yes |
| Shakedown report | `experiments/SHAKEDOWN.md` | Yes |
| New regression fixtures, one small real trajectory per newly found failure mode | `experiments/results/smoke/` | Yes |
| Progress | `STATUS.md` §5 and §6 | Yes |

**`experiments/SHAKEDOWN.md`** opens with a banner: *these are harness diagnostics from
unpinned and small models; they are not results*. It covers:

- what ran
- the stage outcomes against §4
- a table of error classes by provider
- each bug and its fix or test
- the timings
- the token check against providers
- the guard audit
- what the evidence says about the three open scoring-contract issues

It reports **no accuracy tables per model**.

A small reporting command summarizes `requests.jsonl`, `attempts.jsonl` and the scores into
those tables. Counting error classes by hand across about 420 LLM episodes (about 380 local and 40 hosted) isn't practical.

## 6. Risks

| Risk | Mitigation |
|---|---|
| The local 3B model almost never submits, so scorer paths go unexercised | The oracle agents cover them deterministically. Tier 3 and the ~4B model cover real submissions. The report says which metric was covered by what |
| Free models or HF hosts disappear mid-shakedown (the free list went from 20 to 16 in 4 days) | Stage 0 picks from what's live. A replacement changes the config hash, which is correct. The report records the substitution |
| Groq's 8K per-minute cap makes every episode impossible | That counts as a finding. The path is still exercised through `request_rejected` |
| Classifying errors from provider body text is brittle | Raw error bodies are logged (R5), and the classifier is refined from them |
| Nondeterministic tool output breaks the zero-duplicate guarantee | Measured in Stage 0, fixed under R8, proven in Stage 1 |
| 8 GB of RAM: the model, KV cache and sandbox worker don't all fit | Measured in Stage 0. Concurrency is 1, and `context_window` is sized to the measured largest request |
| Scope: this is the Phase 5 build plus a shakedown, not only a run plan | Deliberate: the shakedown *is* Phase 5's acceptance test. The implementation plan is split into milestones that follow the stages, so each milestone ends in something runnable |

## 7. Corrections made while planning (2026-09-27)

Found by reading the code and running probes on the real snapshot while writing the
implementation plan:

1. **The kill guarantee was impossible as written.** If a kill lands after a response
   arrives but before its cache write commits, that request has to be sent again. The
   criterion is now: at most one duplicate per kill, and zero for kills after the commit
   (§4, Stage 1).
2. **Resume would corrupt its own logs.** A torn last line gets the next append glued onto
   it. Added R13.
3. **R8 is decided and R9 is made concrete.** Both are backed by measurements (§3.5).
4. **4 claims have an infinite value range** (percent change from a zero base:
   `bpd-55042-part-one-homicide-a07`, `-a15`, `-d14`, `hand-globe-20250815-d14-homicides`).
   No finite reported value can land in `(inf, inf)`, so `value_in_range` can never score 1
   on them. That's evidence for the value-contract fix (out of scope, §1). The Tier 1 tests
   pin the current behavior.
5. **Two runs added to the stop rules** (R4):
   - A run stops after 3 claims in a row fail on infrastructure. Otherwise a provider or
     Ollama being down burns every claim's attempts within seconds.
   - OpenRouter's free daily quota is account-wide, so its quota counter is shared across
     models.
