# STATUS — BostonClaimBench

Where the project stands, and what to do next. This is the working checklist.
`docs/planning/ROADMAP-CLAIMBENCH.md` is the original design; this file tracks progress.
Update it at the end of every work session.

**Last updated:** 2026-12-31 · **Branch:** `opencontext-evaluation`, online since 2026-12-31, in a pull request to `main`.
Everything before 2026-12-25 was built on `claude/eval-harness-roadmap-review-yr1bxk`.

---

## 1. Snapshot

| | |
|---|---|
| Direction | **Evaluate [OpenContext](https://github.com/CityOfBoston/OpenContext), the City of Boston's official tool for asking its open data through an AI assistant.** Chosen 2026-12-25. **Design approved 2026-12-26, with a $2 limit:** `docs/superpowers/specs/2026-12-25-opencontext-evaluation-design.md`. **All three parts are run, and the report is written: `experiments/opencontext/REPORT.md`.** Two fixes went to the maintainers on 2026-12-29, and the branch went online on 2026-12-31. What's left is in §5. |
| Original design | `docs/planning/ROADMAP-CLAIMBENCH.md`, the claim-verification benchmark. Built through its Phase 5. Its later phases wait on the OpenContext work. |
| Code | ~12.8k lines of Python in 7 packages (`env/` 1.9k, `harness/` 2.4k, `specs/` 1.5k, `ingest/` 1.9k, `claims/` 1.6k, `experiments/` 0.5k, `opencontext_eval/` 3.0k) plus ~9.3k lines of tests (counted 2026-12-27) |
| Tests | **1,299, all passing on macOS** (2026-12-31, DuckDB 2.0.0), including the 15 kill-and-resume cases. CI runs them on Linux after every push. About 300 are one check repeated per claim. All offline. |
| Data | **Pulled, built and sealed 2026-12-24** on this Mac (§4n). 54 resources, 2,299,608 rows; build: 12 tables, 1,943,371 rows. `data/raw/` and `data/boston.duckdb` are gitignored; `data/manifest.json` is committed and sealed. Earlier snapshots: 2026-12-23 (§4m), 2026-09-23 (§4a, §4b). |
| Claims | **Corpus v0.2.0: 151 claims** (unchanged; `specs/curves.jsonl` recomputed on the December snapshot, 8 labels moved — §4m). 108 from BPD's weekly reports (`claims/corpus/bpd.jsonl`, selected from 29,661 candidates) and 43 hand-sourced from 11 news and official pages (`claims/hand_sourced.toml` → `claims/corpus/hand.jsonl`). See §4g–4i and `claims/CHANGELOG.md`. |
| LLM calls | **Shakedown done 2026-12-24 on Claude** (§4n, `experiments/SHAKEDOWN.md`): Haiku 5.5 and Sonnet 5.6 on all 100 dev claims, Opus 5.6 on 10. $6.43 spent. You allowed $2 more for OpenContext (2026-12-26), so the hard cap is now $8.43. **$7.87 spent in all, $1.44 of it on OpenContext** (`python -m harness.shakedown budget`). The shakedown's runs are diagnostics only; no published result yet. The API key is in `.env`. |
| CI | **`.github/workflows/tests.yml`**: offline suite on ubuntu × py3.12+3.13 on every push, `uv sync --locked`, plus a `uv lock --check` job. **macOS runs only when started by hand** (since 2026-12-25): GitHub had no Mac machine free for two pushes in a row, which marked them as failed. Once machines were free, a crash-recovery test failed there too, on a different case each time. That was a fault in the test's kill switch, not in crash recovery: macOS lets a worker thread run on for a moment after it sends SIGKILL, long enough to save the response the kill was meant to lose. Fixed 2026-12-25 in `harness/failpoints.py` (the save slipped through in 55 of 120 local runs before, 0 of 300 after). Eval regression gates (pr_smoke replay, nightly, data_refresh) still to come. |

**In one line:** the benchmark and its harness are built, tested, and proven live on Claude (§4n), and
the reproducibility audit is written. **The OpenContext evaluation is finished and waits for your check and your yes** (§5). The
"underdetermined" labels still need work before any score on them is published (§4n, 1).

Hitting the network was blocked in the environment where the code was written. **It works from
this Mac**, which unblocks Phase 1 (verified 2026-09-22, see §4).

---

## 2. Built so far (mapped to roadmap phases)

| Phase | Item | File(s) | State |
|---|---|---|---|
| 0 | Project setup | `pyproject.toml` | Done. Locked by `uv.lock`; key names are in `.env.example`. LiteLLM turned out not to be needed. |
| 1 | CKAN client, datastore plus direct-download fallback | `ingest/ckan_client.py`, `ingest/http.py` | Done, tested offline against fakes |
| 1 | Pull to Parquet, seal manifest | `ingest/pull.py` (`python -m ingest.pull`), `ingest/manifest.py` | Done. **Run live** 2026-09-23: 0 failures, 9 alternate renderings skipped and listed |
| 1 | XLSX parsing (all sheets), fallback when the datastore is empty | `ingest/ckan_client.py` | Done. Needed for the offense-code table and field dictionaries |
| 1 | Parquet → DuckDB with measured cast loss and dual checksums | `ingest/build_db.py` (`python -m ingest.build_db`) | Done. Multi-resource tables, strptime formats, coverage check, seals the manifest |
| 1 | Snapshot table definitions | `ingest/tables.py` | Done. 11 tables from 20 resources; 33 resources listed as unused, each with a reason |
| 1 | Snapshot verification | `ingest/verify_snapshot.py` (`python -m ingest.verify_snapshot`) | Done |
| 1 | Limitations corpus: 15 docs with stable `LIM-*` IDs, plus a validating loader | `corpus/limitations/`, `env/limitations.py` | Done (§4f) |
| 1 | Offense-code lookup (UCR part + crime flag per (code, description)) | `ingest/offense_codes.py`, `ingest/offense_code_labels.csv` | Done. Derived table `offense_codes`, 308 pairs. **85 hand labels are drafts, not yet reviewed** (§4c) |
| 2 | Dimensions with written justifications | `specs/dimensions.py` | Done (measure, window, geography, denominator, offense_set, multi_offense, missing_geo) |
| 2 | Per-claim spec space, capped at 48 | `specs/space.py` | Done |
| 2 | Claim assertions (change / level / comparison / rank) | `specs/assertions.py` | Done |
| 2 | Curve computation plus driver attribution | `specs/curve.py` | Done. Takes an `Evaluator` protocol |
| 2 | Label derivation (0.95 / 0.05 thresholds) | `specs/labels.py` | Done |
| 2 | The real snapshot evaluator plus per-claim spec spaces | `specs/compute.py` | Done (§4j). Trusted SQL on a verified read-only connection |
| 2 | Curves and labels for the whole corpus | `specs/run.py` (`python -m specs.run`) → `specs/curves.jsonl`, `specs/summary.json` | Done (§4j). **Labels are v0 and provisional** |
| 4 | Allowlist SQL guard | `env/guard.py` | Done, with malicious-query suite |
| 4 | Subprocess sandbox (timeout, DuckDB `memory_limit`, plus `RLIMIT_AS` where the OS allows) | `env/sandbox.py`, `env/_worker.py` | Done. Portable since B1 fix |
| 4 | Tools, agent loop, model adapters | `env/tools.py`, `env/loop.py`, `env/models.py` | Done (§4l). Scripted, Ollama, and OpenAI-compatible adapters (OpenRouter, Groq, Ollama `/v1`), plus `python -m env.smoke` |
| 5 | Config hash vs run ID, dated model IDs | `harness/config.py` | Done |
| 5 | Typed trajectory JSONL, resumable writer | `harness/trace.py` | Done |
| 5 | Pure scorer, 10 metrics incl. over-abstention and false-alarm pairing | `harness/score.py` | Done (`SCORER_VERSION = 1.2.0`) |
| 5 | Ground truth, runner, cache, request log, quota gate, shakedown CLI | `harness/ground_truth.py`, `runner.py`, `cache.py`, `runlog.py`, `quota.py`, `shakedown.py` | Done (shakedown M1, 2026-09-27); proven live 2026-12-24 (§4n) |
| 5 | Claude adapter, dollar cap | `env/claude.py`, `harness/budget.py`, `experiments/shakedown-claude.toml` | Done 2026-12-24 (§4n) |

Phases 3 and 6–12 have not started.

---

## 3. Bugs and gaps found in this review

B1–B4 fixed 2026-09-22, B5 fixed 2026-09-23, B7 fixed 2026-09-27 (`303cf9f`, `976ec77`), B6 and B8 closed 2026-11-17.

- ~~**B1. Sandbox fails on macOS.**~~ **Fixed.** `env/_worker.py::_apply_memory_cap` calls
  `setrlimit(RLIMIT_AS, …)`. Darwin rejects that with `ValueError: current limit exceeds maximum
  limit`, and it rejects `RLIMIT_DATA` too. So every sandboxed query fails with `sql_error`, which
  breaks `test_valid_query_returns_rows` and `test_timeout_kills_runaway_query`. Fix: wrap the
  rlimit in `try/except (ValueError, OSError)` and fall back to DuckDB's own
  `config={"memory_limit": ...}`, which is portable and arguably the better primary cap. Keep
  `RLIMIT_AS` as defense-in-depth on Linux. Record which cap was applied in `ExecutionResult`.
  *Done:* the worker always sets DuckDB `memory_limit` to 75% of the cap and tries `RLIMIT_AS`
  (it's skipped on macOS). `ExecutionResult.rlimit_applied` reports which happened, and
  `OutOfMemoryException` now maps to `memory_exceeded`. There are 2 new tests.
  *Linux re-run 2026-11-17: it failed.* `RLIMIT_AS` kills the worker with SIGSEGV on connect
  under DuckDB 2.x at 256MB/512MB/1GB (2GB is the first survivable value), because DuckDB
  reserves a large virtual arena and `RLIMIT_AS` bounds virtual address space. Now
  `RLIMIT_DATA`, which bounds the data segment and behaves. See B8.
- ~~**B2. `pyproject.toml` only packages `env` and `harness`.** `specs/` and `ingest/` are left out
  of the wheel. Tests pass only because they run from the repo root. Add both to
  `[tool.hatch.build.targets.wheel] packages`.~~ **Fixed.** The wheel now builds with all 4 packages plus `catalog.txt`.
- ~~**B3. Two catalog slugs are wrong** (`ingest/catalog.txt`).~~ **Fixed.** See §4.
- ~~**B4. README is stale.**~~ **Fixed.** It says "169 tests" and doesn't list ingest as done. It should say 249
  tests and add the ingest line.
- ~~**B5. No `build_db` or `verify_snapshot` CLI.**~~ **Fixed.** Both exist (see §4b).
- ~~**B6. Toolchain.**~~ **Partly fixed.** `uv run pytest` is now the single entry point, and
  `uv.lock` is committed (it was gitignored), so every machine and CI resolve identically. `uv` is
  now installed on the Mac too.
- ~~**B8. Unpinned deps let DuckDB 2.0 in silently.**~~ **Fixed 2026-11-17.** A fresh install
  resolved py3.13 + DuckDB 2.0.0 and broke 4 tests that were green on macOS in September: the
  sandbox segfault above, and byte-identity of the built database (2.0 writes a random
  per-database header). The byte-identity assertions are gone rather than inverted — that
  behaviour has moved twice now, and only `content_sha256` is depended on. `duckdb` is
  upper-bounded at `<3`, `uv.lock` is committed, `experiments` added to the wheel packages.
- **B7 (fixed 2026-09-27). DuckDB spills to disk under `memory_limit`.** A group-by past the limit completed by
  spilling instead of raising. Spilling is fine, but on a file-backed snapshot the spill goes to
  `<db>.tmp` next to it, with no size bound. Before running agents at scale, set
  `max_temp_directory_size`, and possibly `temp_directory` to a per-run scratch dir, in
  `env/_worker.py`.
- **B9 (found 2026-12-26, left alone). Most of December's run IDs can't be worked out again from their
  saved settings.** Settings made with the default tool list are hashed with the list in its written
  order; reading them back sorts it, which gives another ID (16 of 19 runs). The runs and their scores
  are fine. Fixing it would change the ID of every run made with the default list, so don't unless the
  runs are redone.

---

## 4. Catalog verification (live, 2026-09-22)

Checked each slug in `ingest/catalog.txt` against `https://data.boston.gov/api/3/action/package_show`:

| Slug | Result |
|---|---|
| `crime-incident-reports-august-2015-to-date-source-new-system` | OK. 11 resources, CSV, datastore-active |
| `crime-incident-reports-july-2012-august-2015-source-legacy-system` | OK. CSV + XLSX |
| `shootings` | OK. 2 CSV |
| `firearm-recovery-counts` | **Not found.** Replaced with `boston-police-department-firearm-recovery-counts` |
| `boston-police-department-fio` | OK. 28 resources |
| `fire-incident-reporting` | OK. 5 CSV |
| `boston-neighborhoods` | **Not found.** Replaced with `bpda-neighborhood-boundaries` |
| `police-districts` | OK. GeoJSON (not in datastore) + CSV |

Also on CKAN and relevant to the spec curve:
- `2025-boston-population-estimates-neighborhood-level`,
  `historical-boston-population-estimates-1950-2020-{neighborhood,tract}-level`. A possible
  second denominator source that avoids some of the ACS area-weighting work.
- `boston-neighborhood-boundaries-approximated-by-2020-census-{tracts,block-groups1}`. These are
  tract-aligned neighborhoods and would make the census-tract-rollup geography option cheap.

---

## 4a. First live pull (2026-09-23)

`python -m ingest.pull --datasets ingest/catalog.txt --out data/` took 172s, exit 0, peak memory 2.8 GB.

The first attempt with the original code got 50 resources and 12 failures:
- 3 XLSX data dictionaries are marked datastore-active but serve 0 rows there. Fix: fall back to the file.
- XLSX wasn't parsed at all. Fix: `fastexcel`, reading every sheet.
- 8 boundary resources (KML, SHP, ArcGIS, HTML) plus 1 PDF are alternate renderings of data
  that's already fetched. Fix: list them as skipped. A dataset that yields nothing still fails.
- **Correction:** I first wrote that the boundary CSVs carry geometry as `shape_wkt`. That was
  wrong, inferred from column names without checking values: `shape_wkt` is **empty at source**.
  The geometry exists only in the GeoJSON, and the parser was dropping it. Fixed: GeoJSON
  geometry is now kept as a `_geometry` column, and the snapshot uses the GeoJSON resources for
  `districts` and `neighborhoods`.

Other checks:
- **Both fetch paths agree:** for `shootings`, the datastore and direct download produce identical
  content hashes.
- **Paging is fast:** about 0.7s per 10k rows.

### Data findings (seed for `notes/surprises.md`)

1. **`UCR_PART` and `OFFENSE_CODE_GROUP` are 100% blank from 2019 on** (BPD's move to a new
   records system). The `offense_set=part_one` spec option can't be read off the row after 2018.
   **Correction:** I first wrote that mapping by code recovers 97.6% of 2019+ rows. That
   overstated it, because **codes were reused with new meanings** (see §4c). Keyed on the
   (code, description) pair: 78.1% of 2019+ rows match a pre-2019 pair exactly, 19.5% reuse a
   code under a different description, and 2.4% use new codes.
2. **Row grain changes in 2019.** In 2015–2018, rows exceed distinct `INCIDENT_NUMBER`s by about
   12% (one row per offense). From 2019 on, rows equal incidents. Counting rows versus incidents
   manufactures a trend break at 2019. That's a candidate for a new spec dimension (count unit)
   and a limitation doc (`LIM-SCHEMA-BREAK-2019`).
3. **Timestamp format changes:** `2016-01-01 00:30:00` in the yearly files versus
   `2026-09-20 02:41:00+00` in the "2023 to Present" file (and in `shootings`). **The `+00` is a
   mislabel. These are local times.** The hour-of-day distribution of `+00` rows matches the
   unstamped rows hour for hour, where UTC would shift it 4–5h. Of 1,946 shootings that match a
   crime incident, 997 carry the identical timestamp and 5 differ by 4–5h. The snapshot loads
   all of them as `TIMESTAMP` (no zone) in local time.
4. **`SHOOTING` has three encodings:** `0`/`1`, `Y`, and NULL (NULL on 351k rows).
5. **Missing geo on 2.5–7.2% of rows per year** (5.1% overall). District is blank or `External`
   on under 1%. **Correction:** I first wrote "null, 0, -1, or out of range". There are *no* 0 or
   -1 placeholders (checked); unusable locations are NULL, and only 7 rows fall outside Boston's
   latitude range.
6. **All 9 yearly crime files share one 17-column schema.** Coverage runs from 2015-06-15 to
   2026-09-20.
7. **FIO ships as paired contact and person files per year** (28 resources, with names changing
   across systems: RMS vs Mark43). One XLSX key has no header row, so its first data row became
   the header.
8. **The 2019 grain break in one query:** from 2018 to 2019, rows fall 12% (98,888 → 87,184)
   while distinct incidents *rise* 0.5% (86,734 → 87,184). "Crime fell 12% in 2019" and "crime
   was flat in 2019" are both computable from the same table. That's a ready-made
   spec-sensitive claim.
9. **312 of 2,258 shootings (14%) have no matching `INCIDENT_NUMBER` in `crime_incidents`.**
10. **Offense codes are zero-padded in some years' files and not others** (353k rows). All of
    them cast cleanly to `INTEGER`, which is the join key to `offense_codes_source`.
11. **Boundary geometry is only in the GeoJSON.** See the correction above.

---

## 4n. Shakedown on Claude (2026-12-24)

Full report: `experiments/SHAKEDOWN.md` (section 10 is the latest). **The harness is accepted.**
Measured cost a claim: Haiku 5.5 $0.003, Sonnet 5.6 $0.04, Opus 5.6 $0.075.

**Main finding, now fixed.** Most claims state two counts and a percentage, and the label tests only
the percentage. The agent was told neither. Each claim now carries its own rule
(`claims/judging.py`), built from the range the label accepts. Haiku's agreement went from 52 to 86
of 100, and from 6 of 35 to 35 of 38 on "supported" claims that quote counts.

**Sonnet's full run is done** (100 of 100, $4.06). Against the v0 key, of the 97 claims with an answer:
Haiku agrees on 86, Sonnet on 92. The table is in `experiments/SHAKEDOWN.md` §10; diagnostics, not results.

**Open, most important first. Don't spend more on models before 1:**
1. **Only 2 of the 8 "underdetermined" labels are real.** The other 6 have a value within 0.35 points of
   the tolerance cutoff. The headline metric rests on those two. Needs a tolerance that doesn't
   make knife-edge labels (§4j, issue 1) and a wider spec space (§4j, issue 2). Candidates: what counts
   as a gunfire incident, and whether negligent manslaughter is homicide.
2. Both models are near the ceiling on clear claims, so harder ones are needed.
3. The tolerance is uneven: ±1 point for the 14 claims encoded as "flat", ±5 for the rest.

**Snapshots.** This Mac now holds the 2026-12-24 pull (413 rows more than §4m's, no schema change).
September's and December's databases are both kept in `runs/snapshots/` (gitignored).

---

## 4m. Snapshot rebuilt on a December pull; three months of drift (2026-12-23)

A new container wiped everything gitignored: `data/raw/`, `data/boston.duckdb`, the 420 scraped
BPD PDFs, `figures.jsonl`, and `claims/candidates/`. The committed artifacts survived (code,
`data/manifest.json`, the 151-claim corpus, `specs/curves.jsonl`, `REPRODUCIBILITY.md`), and the
committed `uv.lock` rebuilt the environment exactly: **458 tests passed on a machine that had
never seen the project**.

The September manifest was kept aside before re-pulling, so the refresh could be diffed rather
than silently overwritten. This is the first time the drift machinery has run on real drift.

**Data drift, 2026-09-23 → 2026-12-23**

- Pull: **54 resources** (+1), **2,299,195 rows** (+36,736), 0 failures, 9 alternate renderings
  skipped. Build: 12 tables, **1,942,958 rows** (+36,598).
- `Manifest.diff`: 1 added, 0 removed, 6 changed, 2 schema changes, **`is_breaking: True`**.
- Growth is concentrated where it should be: `crime_incidents` +21,122, `fire_incidents`
  +15,372, `firearm_recovery` +90, `shootings` +14. 47 resources unchanged byte for byte.
- **A new resource appeared** and `build_db`'s coverage check refused to build until it was
  classified — a fire incident classification lookup (138 rows, 7 categories), now recorded as a
  data dictionary in `ingest/tables.py`. The guard worked: a new resource cannot be silently
  ignored.
- **`police-districts` renamed every column**, UPPERCASE to lowercase (`DISTRICT` → `district`,
  `ID` → `id`, and three more), in both the CSV and GeoJSON resources. Same 12 rows, same values,
  different schema. Harmless here only because DuckDB identifiers are case-insensitive — in a
  stricter engine it would have broken every query against `districts`. `is_breaking` flagged it
  correctly, which is the whole point of separating schema change from row growth.

**Label drift: 8 of 151 labels changed (5.3%), with no change to the claims or the code.**

Distribution: supported 67→66, contradicted 46→49, unverifiable 32→28, underdetermined 6→8.
Underdetermined share of computable claims: **5.0% → 6.5%**. All eight moved claims come from one
BPD report (`bpd-63955`), through two cleanly separable mechanisms.

*1. Coverage caught up (4 claims).* In September the shootings table ended 2026-09-05, so the
claim window ran past the data and the curve returned
`unverifiable: coverage:after_data_end`. December covers it: 2 now supported, 2 contradicted.

*2. Preliminary data matured (4 claims).* The prior-year counts are **identical** across both
runs; only the current-year counts grew, by backfill:

| Claim | prior | current (Sep → Dec) | value | label |
|---|---|---|---|---|
| homicide, citywide | 19 | 17 → 20 | −10.53% → **+5.26%** | supported → **contradicted** |
| auto theft, citywide | 914 | 911 → 924 | −0.33% → +1.09% | contradicted → underdetermined |
| Part One totals, C06 | 925 | 1081 → 1099 | +16.9% → +18.8% | supported → contradicted |
| Part One totals, E05 | 335 | 366 → 370 | +9.3% → +10.5% | supported → underdetermined |

The homicide row is the one to quote: the same claim, scored by the same code over the same
window, says homicides were **down 10.5%** on September's data and **up 5.3%** on December's.
Only the data matured.

This is direct, quantified evidence for `LIM-PRELIMINARY-DATA`, and it turns the proposed
`data_vintage` spec dimension (compare against data as of the claim's date, or as of now) from a
good idea into a measured one. It is also the clearest demonstration so far of why the harness
distinguishes model regression from ground-truth drift.

September's curves remain in git at `9ceb842:specs/curves.jsonl` for comparison; `curves.jsonl`
and `summary.json` carry `snapshot_content_sha256`, so labels stay keyed to the snapshot that
produced them.

**Not restored:** the BPD PDF scrape and `claims/candidates/`, so
`experiments.reproducibility_audit` cannot run (it needs `--candidates`). Its committed write-up
and tables still describe the September run. Re-running it needs
`claims.bpd_scrape` → `bpd_extract` → `bpd_claims` (police.boston.gov is now allowed), and
`REPRODUCIBILITY.md` would need updating alongside so prose and tables stay in step.

---

## 4l. Agent environment, Phase 4 (2026-09-23)

- **`env/tools.py` has five typed tools:**
  - `list_tables`
  - `describe_table` (columns, types, share null, examples)
  - `query` (guard, then row limit, then the sandbox subprocess)
  - `read_limitation_doc` (a document, or the index when given no ID)
  - `submit_verdict` (validated verdict label and limitation IDs)

  Arguments are Pydantic models, and their JSON Schemas become the tool definitions. **Every
  failure comes back as data** (`guard:*`, `timeout`, `bad_arguments`, `bad_verdict`,
  `unknown_limitation`, and so on), so an agent can recover and the trace shows it. The roadmap's
  `compute` and `search_schema` tools are deferred; `search_schema` belongs to the Phase 8
  retrieval ablation.
- **`env/loop.py` runs one claim per episode** and outputs `harness.trace.Trajectory`:
  - every model turn becomes an `LLMCall` with a prompt hash
  - every tool call becomes a `ToolCall` with its arguments, result summary, error class and
    latency
  - a turn without a tool call gets a nudge and counts against the budget
  - when the budget runs out, there's one forced submit-only turn; after that the episode ends
    `step_budget_exhausted`
  - there's a wall-clock timeout, and model failures are recorded as `fatal_error`, not raised

  Scaffolds are pluggable: `ReactScaffold`, and `SingleShotScaffold` (no data access, the floor
  for the tool ablation).
- **The prompt is deliberately neutral.** An early draft told the agent to "count distinct
  incidents"; that was removed because it gives away a documented limitation. A test now checks
  that the opening prompt mentions no counting rule or known pitfall.
- **`env/models.py`:** `ScriptedModel` for tests and demos, and `OllamaModel` (`/api/chat` with
  tool calling, injectable HTTP).
- **DoD, end to end.** A scripted analyst ran the Herald "116 vs 120 shootings" claim through the
  real tools, guard, sandbox and snapshot in 6 steps (each query about 160 ms). The trajectory
  was written to `trajectories.jsonl`, replayed byte-identical, and scored by the pure scorer
  against the claim's curve-derived ground truth: verdict accuracy 1.0, spec-sensitivity recall
  1.0, overclaim rate 0. The runaway-query and malicious-query tests pass through the tool layer
  too.
- **No real model has run yet.** No API keys are set. Ollama is installed and its server is up,
  but it has no models pulled.
- **Free hosted models (checked 2026-09-23):**
  - **OpenRouter**'s public models API lists 20 models that are free (`:free`) *and* support tool
    calling, including open-weight Qwen 3.8 27B, Gemma 4 31B, and NVIDIA Nemotron 3 Super 120B
    and Ultra 550B. Limits: 20 requests a minute, and 50 a day without purchased credit (1,000
    a day once $10 has been bought at any point). No card is needed for the free tier.
  - **Groq**'s free tier has `gpt-oss-120b`, `gpt-oss-20b` and `qwen3.8-27b` at 10–30
    requests a minute and up to 14,400 a day, but tight tokens-per-minute (1.2K–15K).
  - Both speak the OpenAI chat-completions protocol, so **`env.models.OpenAICompatibleModel`
    covers both, and Ollama's `/v1` too**. It has provider presets, reads keys from the
    environment or a gitignored `.env`, never includes the key in its repr, and retries 429 and
    5xx responses with Retry-After.
  - **`python -m env.smoke --provider openrouter --model qwen/qwen3.8-27b:free`** runs one claim,
    prints each step, appends the trajectory to `runs/smoke/`, and scores it.
  - **Caveats:**
    - An episode is about 6–12 requests, so 50 a day means about 5 claims a day. The whole
      corpus needs the 1,000-a-day tier or Groq.
    - Free endpoints aren't version-pinned (the list changes monthly), so their numbers are for
      development, not publication (see `RunConfig`'s pinning rule).
    - Tool-calling reliability varies, so smoke-test a model before relying on it.
- **First real-model runs (2026-09-23), with your OpenRouter free key:**
  - **Upstream capacity failures:** `qwen/qwen3.8-27b:free` and `google/gemma-4-31b-it:free`
    both returned 429 "temporarily rate-limited upstream". A first
    `nvidia/nemotron-3-super-120b-a12b:free` attempt got 503 "provider overloaded".
  - **Nemotron 3 Super did run, twice, using tools well.** It had zero tool errors. It counted
    victims and incidents and pulled five years of history. In its last message it correctly
    noted that the Herald's "116" matches the *victim* count (114), not incidents (96). But it
    spent the whole 10- and 12-step budgets and answered the forced turn with prose instead of
    `submit_verdict`, so there was no verdict.
  - **A third run** recovered from a guard parse error (an alias starting with a digit), then
    stalled on a read timeout after 6 steps and 29 minutes.
  - **Harness fixes from these runs:**
    - retry upstream errors that OpenRouter returns inside a 200 body
    - retry transport timeouts and connection drops
    - send `tool_choice: "required"` on the forced turn
    - allow 2 forced attempts, the second stricter (still no prose parsing)
    - raise the output cap to 8,192 tokens so reasoning models can finish
    - record `finish_reason`
  - **So free tiers are too flaky for anything but smoke tests today.** OpenRouter's key
    endpoint reports credit usage in dollars, not free-request counts, so the 50-a-day
    remainder isn't observable.
  - **First real scored verdict (a retry at 18:26, on the first attempt).** `nvidia/nemotron-3-super-120b-a12b:free`
    on the Herald "116 vs 120 shootings" claim:
    - 12 steps plus the forced turn, with zero tool errors. It counted incidents and rows
      (victims) for both years, plus five years of history.
    - It submitted **"contradicted"**, spec_sensitive=True, computed_value 96, and no citations.
      Its reasoning noted that the row count (114, victims) "is closer" to the claim's 116.
    - Ground truth: underdetermined (driver `measure`). Scores: verdict accuracy 0, **overclaim
      rate 1.0**, spec-sensitivity recall 1.0, citation F1 0, value_in_range 0. 44,640 tokens,
      $0.
    - That's the benchmark's target failure on the first real run: the model noticed the
      ambiguity, flagged it, and still committed to a definite verdict by treating incidents as
      the meaning. The trajectory is kept as a fixture at
      `experiments/results/smoke/2026-09-23-nemotron-3-super-herald.jsonl`.
    - **Third scoring-contract issue:** for a change claim stated in counts ("116 against 120"),
      the model reported a count (96), while the ground truth is a percent change. The
      `computed_value` instruction must say which to report, or the scorer must accept either.
  - **Paid versions of the same open-weight models are cheap.** At about 40K input and 3K output
    tokens per claim (measured on the Nemotron runs), a full 151-claim pass costs about $0.69
    (Nemotron 3 Super), $0.70 (Gemma 4 31B), $0.54 (DeepSeek V4 Flash) or $1.18
    (gpt-oss-120b). Buying $10 of OpenRouter credit also lifts the free cap to 1,000 requests a
    day.

Two scoring issues the end-to-end run exposed:
1. **`value_in_range` has no tolerance.** The agent reported −3.4 against a curve range starting
   at −3.3898 and scored 0. This is the roadmap review's "comparison contract" gap. It needs a
   stated tolerance, and fits the tolerance decision in §4j.
2. **Deriving required citations as "every doc covering the driving dimension" is too coarse.**
   The Herald claim's driver is `measure`, which also pulls in `LIM-SCHEMA-BREAK-2019` (listed
   for the crime table's `SHOOTING` flag, irrelevant to the shootings table). Citation F1 came out
   0.67 for a correct citation. Required citations should also be filtered by the tables the
   claim's computation touches.

---

## 4k. Reproducibility audit, Phase 3 (2026-09-23)

`python -m experiments.reproducibility_audit` runs in about 7 seconds with no model. It compares
every figure in 305 BPD weekly reports (June 2023 to September 2026) with the open data over the
same windows, using the open-data definition closest to BPD's. The write-up is
**`experiments/REPRODUCIBILITY.md`**. Generated tables are in
`experiments/results/reproducibility_audit/tables.md` and `summary.json`.

Findings:
35. **Shootings reproduce almost exactly:** victims at 0.993 of BPD's figures, with direction
    agreeing in 99% of reports.
36. **The open data omits domestic aggravated assaults.** Its aggravated assaults match BPD's
    *non-domestic* row (median ratio 1.008 across 152 reports) and are 62% of the combined count.
37. **Rape plus domestic assault explain most of the Part One gap:** the ratio goes from 0.906 to
    0.914 without rape, and to 0.972 without domestic assault as well. District ratios converge
    from 0.78–0.98 to 0.93–1.03.
38. **BPD revises its own figures up by a median 4.3% within a year** (Part One total; 2.4% for
    robbery to 6.3% for residential burglary).
39. **So BPD's weekly year-over-year comparisons read 3–4 points too favorable.** They set a
    preliminary current year against a matured prior year. The gap grows with report age (+0.7
    points for recent reports, +7 for 2023's), entirely through the current column maturing.
    BPD reported "down" or "flat" in **73 of 152** weekly Part One reports where the open data
    now shows "up".
40. **Unexplained:** residential burglary (0.857) and robbery (0.902). Homicide varies widely
    (0.77–1.40), which fits ruling-date counting.

What changed as a result:
- `LIM-EXCLUDED-OFFENSES` now covers domestic aggravated assault.
- `LIM-PRELIMINARY-DATA` now has the measured revisions and the bias.
- It explains most of §4j's 46 contradictions. It also means that **checking an old
  year-over-year claim against today's open data measures maturation as much as the claim.**
  That's a candidate spec dimension: compare against data as of the claim's date, or as of now.

---

## 4j. Spec curves v0 (2026-09-23)

`python -m specs.run` verifies the snapshot, then computes a curve and a derived label for all
151 claims. It takes 6 seconds and writes `specs/curves.jsonl` (every outcome with its value,
its counts, or the reason it isn't computable) and `specs/summary.json`.

**How it evaluates** (`specs/compute.py`):
- **Windows come from the claim's stated dates**, including five-year averages, year-by-year
  ranks, and partial-year-vs-full-year comparisons.
- **The spec varies only what the claim leaves open:**
  - `offense_mapping`: new, by description vs by BPD code range.
  - `missing_geo`: incidents with no district dropped vs allocated.
  - `multi_offense`: varied only if the window reaches before 2019.
  - `measure`: for shootings claims that don't say victims or incidents. `non_fatal_only` is new.
- **Counts are distinct incidents.**
- **"Not computable" carries a reason:** `out_of_scope` (the data can't address it), `coverage`
  (the window falls outside the data), or `engine_gap` (not built yet). The summary keeps
  them apart.

**Results, v0:**

| Label | Claims |
|---|---|
| supported | 67 |
| contradicted | 46 |
| underdetermined | 6 |
| unverifiable | 32 |

The 32 unverifiable claims:
- **20 out of scope:** 5 cross-city, 5 rape, 9 domestic/non-domestic aggravated assault, 1
  arrests.
- **6 coverage:** 4 shootings claims past the data's end (2026-09-05), 2 ranks reaching before
  2015.
- **6 engine gaps:** 4 neighborhood, 1 gun-recovery channels, 1 population rate.

**Underdetermined: 6 of 119 computable claims (5%).** Drivers: `offense_mapping` 3, `measure`
2, `missing_geo` 1. The two `measure`-driven ones are the purest cases:
- The Herald's "116 vs 120 shootings" holds counted as **victims** (−3.4%) and fails counted as
  incidents (+2.1%).
- The Globe's "64 vs 67" holds as **incidents** (−3.1%) and fails as victims (−12.2%).
- **Correction:** I first wrote these the other way round, in this section and in the commit
  messages for `9ceb842` and `786a0d3`. The labels and drivers were right; which measure holds
  was swapped. The two outlets were counting different things under the same word.

**What the 46 contradictions are.** They're mostly **gaps between official figures and the
open data**, not spec sensitivity:
- **Homicides:** the open data has 24 "murder" incidents in 2025 against the 31 officials
  report. Every official 2025 homicide-change claim fails.
- **Part One totals:** 9–14% lower in the open data (no rape), and growing faster in some
  years.
- **Small district counts:** percentages on counts like 2 → 8 fail a ±5-point tolerance.
- **Direction flips:** WBUR's "violent crime −2% in 2024" is +3.1% in the open data; the
  Globe's "property crime −3%" is +3.4%.

These are real findings, but they're the Phase 3 reproducibility audit's subject. The audit can
now run directly on the 305 extracted BPD reports.

**Two design issues for you:**
1. **The tolerance is doing a lot of work.** `ChangeAssertion`'s absolute ±5-point tolerance is
   absurdly tight for "+300%" on 2 → 8. It also makes knife-edge labels: 2024 gunfire vs its
   5-year average comes out −42.2% or −41.9% against a stated −37%, so one spec holds and one
   fails. A count-based or relative tolerance would fix both, but it changes the answer key,
   so it's your call.
2. **The v0 space is narrow, which is why only 5% are underdetermined.** With windows pinned to
   stated dates, the implemented choices rarely flip a claim: the two mappings agree except
   around reused codes, and missing districts are about 0.5% of incidents. The choices most
   likely to move labels aren't modeled yet:
   - how to read partial-year-vs-full-year windows (WBUR's "31 so far vs 24" style)
   - homicide counting by ruling date (not in the data)
   - neighborhood boundaries
   - population denominators

   **The 5% is a floor for this engine, not a finding about Boston claims yet.**

Correction: my §4h hand-verification of "shooting victims, 2026 year-to-date: holds" was
invalid, because the shootings data ends 2026-09-06. The engine now refuses such windows
(`coverage:after_data_end`).

---

## 4i. Hand-sourced claims (2026-09-23)

43 claims from 11 pages:

| Source | Date |
|---|---|
| City of Boston year-end release | 2025-12-19 |
| WBUR | 2024-12-27, 2025-12-15 |
| GBH News | 2024-10-07, 2025-12-15 |
| Boston.com | 2024-12-29, 2026-01-12 |
| Boston Globe | 2025-08-15 |
| Boston Herald (via Police1) | 2025-12-06 |
| CBS Boston | 2026-07-06 |
| NBC Boston | 2026-08-15 |

They're authored in `claims/hand_sourced.toml` (readable, commented) and built by
`python -m claims.hand_claims`. A test fails if `hand.jsonl` drifts from the TOML. Unknown
sources, unknown fields, unused sources and duplicate IDs all fail the build.

**How they were sourced.** Search results and a summarizing fetch tool were used only to *find*
claims. Every claim's publication date and key phrases were then confirmed in the page's raw
HTML. That caught three summarizer errors:
- It gave the city release's date as Dec 22; the page says Dec 19.
- It reported a "9th of 50 largest cities" ranking. GBH actually says "eight other cities had
  even lower rates", so the rank is implied and is now marked as such.
- It missed that GBH's "4 homicides" came with "against 18 a year earlier". That claim is now
  a change claim.

Axios (2026-08-14, "homicides down 52%") returns 403 to automated fetches. It's left out even
though search results quoted it, because it couldn't be read.

**What the corpus now covers.**
- **Assertions:** 30 change, 7 rank ("lowest since 1957", "safest major city", FBI and MCCA
  rankings), 4 level, 2 comparison ("fewer than 200 victims three years running", "more than
  100 survived").
- **Windows:** 6 kinds, including partial-year-vs-full-year and vs-five-year-average.
- **Geography:** citywide, two named neighborhoods without official boundaries (Downtown,
  Mass & Cass), a district group (B-2 + B-3), a district, and 5 cross-city claims.
- **Unverifiable by construction:** cross-city rankings, arrests, rape, per-capita rates (no
  population yet), and history before 2012.

Findings:
32. **Published news claims contradict their own counts.** The Globe (2025-08-15) says
    non-fatal shooting victims "declined by 14 percent: 60… compared to 74", which is −18.9%,
    and shootings "declined by 3 percent… 64… compared to 67", which is −4.5%. Confirmed
    verbatim in the raw page.
33. **2025's homicide count depends on the date you ask:**
    - 24 (Globe, through Aug 13)
    - 30 (Herald, through Nov 23, "+36%" against 22)
    - 31 "to date" (WBUR and GBH, Dec 15, against *all* of 2024's 24)
    - 31 for the full year (Boston.com, Jan 12, "+30%")

    The 2024 baseline is 22 year-to-date or 24 for the full year. Window choice is visibly
    doing work in published claims.
34. **The CBS weekend claim reproduces exactly:** 13 people shot, 2 fatally, in B2 and C11 on
    July 4–5, 2026. But the data records 6 incidents where CBS says "five shootings".

---

## 4h. Claim corpus v0.1.0 (2026-09-23)

**Schema** (`claims/schema.py`, Pydantic):
- **Source:** kind, organization, URL, published and retrieved dates, document plus SHA-256,
  and a cell locator.
- **Content:** a paraphrase (not a quote), measure, geography (BPD label plus open-data code,
  e.g. `B02` → `B2`), and window (`ytd_vs_prior_ytd` or `calendar_year`).
- **Assertion:** the spec engine's own `ChangeAssertion`.
- **Audit fields:** the numbers as published, `source_checks_failed` (where BPD's document
  contradicts itself), notes, `cluster_id` (same measure and place across reports, for the
  clustered bootstrap), and `selection_rule`.
- **No labels.** Those come from spec curves later.

**Layout:** `claims/corpus/*.jsonl`, one file per source, loaded and validated together by
`claims.corpus.load_corpus()` (unique IDs across files). This departs from the roadmap's single
`claims.jsonl`, so that the BPD generator can't overwrite hand-sourced claims.

**Generation** (`python -m claims.bpd_claims`):
- Every claimable report row becomes a candidate: 29,661, written to `claims/candidates/`
  (gitignored).
- Weekly year-to-date reports are near-duplicates, so the corpus is *selected* by six
  documented rules defined relative to the data. The table is in `claims/CHANGELOG.md`.
- Where BPD printed a percent, the claim asserts the printed one, and a contradiction with its
  own counts is flagged.

**Bug found and fixed while hand-verifying:** `offense_codes.ucr_part` collided with
`crime_incidents.UCR_PART`, because DuckDB column names are case-insensitive. A natural
`JOIN … USING (…) WHERE ucr_part = 'Part One'` silently read the crime table's column (blank from
2019) and returned 0.
- Renamed to `ucr_category` and `ucr_category_source`.
- The build now **refuses** any lookup column that shadows a `crime_incidents` column.
- My earlier §4c numbers used an explicit `oc.` prefix and were unaffected.

**Five claims hand-verified against the snapshot** (Phase 1 DoD). Each uses a single naive
spec, not a curve:

| Claim | BPD | Open data | Holds? |
|---|---|---|---|
| Shooting incidents, 2023 vs 2022 | 145 → 110 | 143 → 109 | yes |
| Shooting victims, Jan 1–Sep 20, 2026 vs 2025 | 94 → 95 | ~~94 → 94~~ | **invalid check**: the shootings data ends 2026-09-06, so the 2026 side was undercounted. `specs.compute` now marks it not computable (§4j) |
| Part One, district A1, Jan 1–Dec 28, 2025 vs 2024 | 2,258 → 2,174 (−3.7%) | 2,075 → 1,993 (−4.0%) | yes |
| Homicides, 2023 vs 2022 | 40 → 37 (−7.5%) | 40 → 33 (−17.5%) | **no** |
| Robbery, Jan 1–Sep 20, 2026 vs 2025 | 549 → 532 (−3.1%) | 468 → 473 (+1.1%) | **no: direction flips** |

29. **Open-data counts run lower than BPD's** (Part One A1 about 8% lower, robbery about 12%
    lower). Part of that is rape, which BPD includes and the open data lacks. Part is category
    mapping, which is exactly what the spec engine will vary.
30. **The homicide gap fits BPD's ruling-date counting** (finding 24).
31. **The robbery claim changes direction** between BPD's report and a straightforward
    open-data count: the first candidate spec-sensitive claim observed in the wild.

---

## 4g. BPD crime-stats archive (2026-09-23)

`python -m claims.bpd_scrape --out claims/sources/bpd` reads the WordPress REST API
(`/wp-json/wp/v2/posts?categories=21`), one request per second, with an identifying
User-Agent. `robots.txt` allows it. Every post is recorded in `posts.jsonl` (committed): id,
publication and modification dates, link, title, rendered content, and each linked PDF's URL,
file, size and SHA-256. The PDFs are gitignored and can be re-fetched and verified against the
hashes. Re-runs skip PDFs already on disk unless the post's `modified_gmt` changed.

What the archive actually is:
- **639 posts, but not continuous.**
  - **2005–2011:** 480 "UPDATED CRIME DATA" posts. Their content was lost in a site migration
    and links nothing.
  - **2012–2022: nothing.**
  - **2023–2026:** 159 weekly "Crime Statistics: January 1 – {date} vs. {prior year}" posts.
  - The roadmap's feasibility check assumed a continuous multi-year archive. **Only the 159
    posts from 2023 on are usable**, and they all fall inside the snapshot's coverage.
- **The numbers are in linked PDFs, not the posts:** 2–3 per post (Part One crime by offense
  and district; shooting victims; firearm arrests/recoveries "FARR"). They're rendered by SQL
  Server Reporting Services with real text and cell borders, and `pdfplumber.extract_tables()`
  recovers them as clean rows (prototyped). Filenames are inconsistent, so the report type
  must come from the PDF's own title.
- **12 PDFs are lost:** four posts from June–July 2023 linked `bpdnews.squarespace.com`, which
  now returns 404. The Internet Archive has only the redirect, not the file, and the Squarespace
  CDN copy is gone too. Recorded in `posts.jsonl` with the error. Unrecoverable.
- **420 PDFs downloaded** (2023: 72 of 84, 2024: 137, 2025: 139, 2026: 72).

Findings from the prototype parse (2026-09-20 report):
23. **BPD's official Part One includes rape** (128 → 108 year-to-date). The open data has no
    rape rows (finding 18), so open-data Part One can never match BPD's published totals.
24. **BPD counts homicides by the date they were ruled a homicide**, not when they occurred.
    Per the footnote, the 2025 year-to-date total includes 3 incidents from prior years. That's
    another definitional choice the open data doesn't make.
25. **BPD's reports contain arithmetic errors.** In the Part One totals, the N/D row goes
    86 → 59 and is labeled "0%" (should be −31%). In the shootings PDF, total 2026 victims are
    95 in the first table and 94 in the second, in the same document.

### Extraction

`python -m claims.bpd_extract` recognizes tables by header content (a `District` column means
Part One; `Shooting Category` or `Incident Type` means shootings), not by position, title or
filename. It writes:
- `figures.jsonl`: 113,556 figures, 64 MB, gitignored. Each is one cell with post, PDF hash,
  page, table, row, column, raw text, and period (prior / current / five_year_avg / change /
  pct_change / pct_change_vs_avg).
- `extraction.json` (committed): the per-PDF outcome and every failed consistency check.

Every PDF is in exactly one bucket: **304 parsed** (153 Part One, 152 shootings, with one
combined file carrying both), **114 firearm reports** (police activity, not parsed), and
**2 image-only scans** (would need OCR: 2025-06-30 and 2025-11-19). None were unrecognized.
Weekly coverage runs from 2023-06-11 to 2026-09-20.

**Consistency checks recompute BPD's own arithmetic.** They found 312 failures in 156 reports,
all verified as BPD's rather than the parser's:
- Zero subtotal or grand-total failures across all reports, so the parse aligns.
- The failing A15 row was checked against the raw page text.

26. **BPD's template always prints 0% change for the N/D (no district) row**, in 151 of 153
    Part One reports.
27. **Five reports' two shootings tables disagree on current-year victims:** 2023-08-28 (109
    vs 101), 2024-05-29, 2024-06-10, 2025-05-19, 2026-09-21. The published total depends on
    which table you read.
28. **The full-year 2023 report (posted 2024-01-02) prints wrong percent changes for five
    districts.** For example, A15 goes 298 → 209 but is printed as −43% instead of −29.9%.

---

## 4f. Limitations corpus (2026-09-23)

`corpus/limitations/` has 15 docs, indexed in its `README.md`. `env/limitations.py` loads them
and enforces the rules: the ID format and filename match, the front-matter keys, four sections in
order, `applies_to` naming real snapshot tables, `dimensions` naming real spec dimensions, and no
dangling `LIM-…` cross-references. A test checks that **every spec dimension is covered by at
least one doc**, which `limitation_citation_f1` needs in order to derive required citations from
a curve's driver.

Every Evidence number was measured on the 2026-09-23 snapshot or comes from the city's own
dataset descriptions (sources listed per doc). The docs describe mechanisms, not claim answers,
so the oracle/anti-oracle ablation measures whether an agent can *use* a limitation.

IDs: `LIM-REPORTS-VS-INCIDENCE`, `LIM-SCHEMA-BREAK-2019`, `LIM-OFFENSE-CODE-REUSE`,
`LIM-UCR-PART-DEFINITION`, `LIM-EXCLUDED-OFFENSES`, `LIM-LEGACY-SCHEMA-BREAK`,
`LIM-STATION-GEOCODE`, `LIM-MISSING-GEO`, `LIM-SHOOTINGS-VS-VICTIMS`, `LIM-PRELIMINARY-DATA`,
`LIM-SMALL-N`, `LIM-FIO-POLICE-ACTIVITY`, `LIM-NO-CROSS-CITY`, `LIM-CENSUS-UNDERCOUNT`,
`LIM-OFFENSE-DUPES`. The roadmap's `LIM-BLOCK-GEOCODE` is **not** written: I found no source
saying how BPD geocodes, and the station finding below is what the data actually shows.

New findings while writing them:
17. **Reports taken at police stations are geocoded to the station.** In all 12 districts, the
    most common coordinate is 19–71 m from that district's station (checked against the city's
    `boston-police-stations-bpd-only` dataset). Those 12 points hold 111,203 rows, 12.3% of
    geocoded rows, from 5.8% of A1's to 18.4% of E5's. This inflates any neighborhood or tract
    containing a station.
18. **Sexual offenses are absent from the crime data.** Zero rape, sexual-assault or
    indecent-assault rows in any year, though the published code list has 26 rape codes. The
    city says records under MGL ch.41 §98F are excluded. **Correction:** I first said the
    legacy system had 816 sexual-offense rows, so they "vanish at the 2015 system change". That
    was wrong: 814 of those are sex-offender *registrations*, and only 2 are "Rape and
    Attempted". Both systems effectively exclude them.
19. **Domestic-violence and restraining-order descriptions:** 477–533 a year in 2016–2018, none
    in 2019, 230 in 2020, none in 2021–2025.
20. **The crime table's `SHOOTING` flag changed meaning in 2019:** 170 flagged incidents (2018),
    then 810 (2019). From 2019 it's carried by INVESTIGATE PROPERTY, BALLISTICS EVIDENCE/FOUND
    and VANDALISM rows, so it tracks gunfire generally, not people struck. The `shootings`
    table counts victims struck (e.g. 2024: 127 victims in 102 incidents).
21. **The legacy and new systems overlap:** 182 of the 200 legacy incidents dated on or after
    2015-06-15 are also in `crime_incidents`. Combining the tables double-counts them.
22. **Homicide counts are tiny by district:** 57 of 61 district-years (2019–2025) are under 10,
    with a median of 2.

---

## 4e. Population denominators: CKAN estimates vs Census (2026-09-23), BLOCKED

**The Census API now requires a key.** Keyless requests to `api.census.gov` redirect to
`missing_key.html`. Keys are free and instant at https://api.census.gov/data/key_signup.html.
That's a signup with your email, so it's yours to do.

Is the city's own data on CKAN enough instead? **No, not for `acs_5yr` or `decennial`:**
- `2025-boston-population-estimates-neighborhood-level`: the Planning Department's estimate
  for Jan 1, 2025. One vintage, **24** tract-approximated neighborhoods (our `neighborhoods`
  table from the city boundary file has **26**), and no district level.
- `historical-boston-population-estimates-1950-2020-{tract,neighborhood}-level` (ZIP of
  per-decade JSON/XLSX): decennial counts 1950–2010 adjusted to 2020 tracts. **But its 2020 is
  the city's estimate, not the census count.** The city states that **the 2020 Decennial Census
  and later ACS releases undercounted Boston**, and its estimates correct for that.

So:
- **ACS 5-year by tract per year** (for year-matched rates) and **2020 decennial by tract** both
  need the API key.
- **Recommendation:** add the city estimate as a *third* denominator option (`city_estimate`),
  not a substitute. The census-vs-city gap is exactly the kind of defensible choice that flips
  per-capita claims. Also add a `LIM-CENSUS-UNDERCOUNT` doc. Not done yet: it changes
  `specs/dimensions.py`, and the data isn't loaded.
- **Geography mismatch to resolve:** 26 city-boundary neighborhoods vs 24 tract-approximated
  ones. The `tract_rollup` geography option should use the 24 (the dataset
  `boston-neighborhood-boundaries-approximated-by-2020-census-tracts`).
- **Rollup to police districts still needs tract geometry.** TIGERweb serves it as GeoJSON
  without a key (not yet tested). Area weighting needs DuckDB's spatial extension at build time.

---

## 4d. Decision: counting grain across 2019 (2026-09-23)

The facts:
- **Before 2019, `crime_incidents` has one row per offense.** About 20% of rows sit in
  multi-row incidents. 31,132 incidents list several distinct offense codes, and only 354 have
  exact duplicate rows.
- **From 2019, exactly one row per incident.**
- **Rows overstate incidents** by about 13% overall and 3.7–4.6% for Part One before 2019.

Decided:
1. **The spec engine always counts distinct `INCIDENT_NUMBER`s, never rows.** Rows change
   meaning at the break (2018→2019: rows −12%, incidents +0.5%), so counting rows is an error,
   not a defensible choice. It's deliberately *not* a spec option: that would flip every
   multi-year claim on an artifact, the straw-man failure `dimensions.py` warns about. Instead
   it goes into `LIM-SCHEMA-BREAK-2019` and is a source of `misleading` claims.
2. **New dimension `multi_offense`**: `any_offense` (NIBRS style) vs `most_serious_offense`
   (UCR hierarchy rule). For Part One totals the two give identical counts (verified
   2016–2018). They differ only for single-category claims spanning 2019. Which offense BPD
   keeps after 2019 is undocumented.

---

## 4c. Offense-code lookup (2026-09-23)

`offense_codes` is a derived table built after the loads. It's keyed on the exact
`(OFFENSE_CODE, OFFENSE_DESCRIPTION)` pair from `crime_incidents`, so agents join with
`USING (OFFENSE_CODE, OFFENSE_DESCRIPTION)`. It covers all 956,125 crime rows. Every label
records where it came from (`ucr_category_source`, `is_crime_source` = observed/hand/rule), plus a
`rationale` and a `reviewed` flag for hand labels.

- **UCR part:** BPD's own pre-2019 label where the pair was observed (223 + 21 pairs), otherwise
  a hand label (64 pairs).
- **`is_crime`:** a rule (Part One and Two are crimes, Part Three isn't) unless a hand label
  overrides it. "Other" has no default and must be hand-labeled.
- **The build refuses:** unlabeled pairs, hand labels contradicting BPD, stale labels, and pairs
  with two observed parts. A new code in a refresh stops the build.

**Hand labels: 85 rows in `ingest/offense_code_labels.csv`, drafted by Claude, all
`reviewed=no`.** They cover 199,208 crime rows (21%). The ones that matter most:
- **1831 "SICK ASSIST" (33,545 rows) and 1832 (5,446).** Before 2019 these codes were "DRUGS -
  SICK ASSIST" (Part Two). The draft keeps Part Two for continuity but sets `is_crime=false`.
  This one decision moves the drug trend: counting Part Two drug codes, drug incidents
  *triple* from 3,438 (2019) to 11,196 (2025); counting only crimes, they go 3,020 → 2,688.
- **Code reuses:** 530 (commercial burglary became B&E of a motor vehicle) and 3305
  (demonstrations/riot became drunkenness).
- **`is_crime` overrides against the Part rule:** hit-and-runs 3830/3831 (53k rows) and witness
  intimidation 3170 count as crimes. Pre-2019 drug sick assists, CHINS, truancy/runaway,
  ballistics found, and stolen-then-recovered don't.
- **New codes labeled by analogy:** human trafficking (1610/1620) is Part One per the FBI (no
  BPD analog). Justifiable homicide (990) isn't a crime.

**Series check.** Through the lookup, Part One incidents run 17,214 (2018) → 16,646 (2019), and
crimes run 45,116 → 45,321. Neither series shows a cliff at the system change.

Findings from building it:
12. **Codes were reused with new meanings in 2019:** 1831 (drug sick assist became plain sick
    assist), 530 (burglary became B&E of a motor vehicle), 3305 (riot became drunkenness), 1848
    (Class D became Class B). Mapping by code alone would silently mislabel 19.5% of 2019+ rows.
13. **BPD's `UCR_PART` isn't the FBI's.** ARSON is "Other", though it's FBI Part I. Negligent
    manslaughter and B&E-no-property-taken are also "Other". The lookup follows BPD's labels,
    because `part_one` is defined as "what BPD reports".
14. **Part Three isn't non-crime.** It holds hit-and-runs (57k rows) and witness intimidation.
15. **The published code list is ambiguous:** 576 rows but only 425 distinct codes, some with
    conflicting names (301 is both "ROBBERY - STREET" and "ROBBERY - FIREARM - BANK"). Also, 30
    codes seen in the data aren't in the list. `offense_codes.published_names` keeps all names.
16. **The drug trend depends on one label (1831).** See above. That's a ready-made
    spec-sensitive claim.

---

## 4b. Snapshot build (2026-09-23)

`python -m ingest.build_db` then `python -m ingest.verify_snapshot`. The build takes 5s and
produces 11 tables with 1,906,052 rows. Every cast was measured lossless before it went into
`ingest/tables.py`.

| Table | Rows | From |
|---|---|---|
| `crime_incidents` | 956,125 | 9 yearly resources, identical columns |
| `crime_incidents_legacy` | 268,056 | Jul 2012 – Aug 2015, older system, `FROMDATE` via strptime |
| `offense_codes_source` | 576 | `rmsoffensecodes.xlsx` |
| `shootings` | 2,258 | |
| `firearm_recovery` | 3,701 | |
| `fire_incidents` | 596,508 | 2014 onward |
| `fire_incidents_legacy` | 78,448 | 2012 + 2013, older column layout |
| `fire_incident_types`, `fire_property_uses` | 188, 154 | code lists |
| `districts`, `neighborhoods` | 12, 26 | GeoJSON, with `_geometry` |

Left out, each with a reason in `ingest/tables.py`: all 28 FIO resources (deferred, since the
schemas need harmonising), 3 data dictionaries, and the 2 boundary CSVs (no geometry).

- **Coverage is enforced.** The build refuses to run if any pulled resource is neither loaded nor
  listed as unused. A new catalog file can't slip through.
- **Rebuilds move the file hash.** The file hash changed between two consecutive builds of the
  same data at the same path, while the content hash held. The old docstring claim ("same path
  is byte-identical") holds only for small tables. Any rebuild re-seals, which the CLI does.
- **End to end works:** a real query goes through `env.guard` and `env.sandbox` against the
  snapshot in 134 ms, and the guard still blocks `read_csv(...)`.
- **Spatial joins will need precomputing.** The sandbox runs with `enable_external_access=false`,
  which likely blocks loading DuckDB's spatial extension. Neighborhood assignment would then
  need to happen at build time rather than in agent SQL (see §5).

---

## 5. Next tasks, in order

Work top-down. Tick boxes and move items to §6 as they land.

### Now: evaluate OpenContext
- [x] Choose an official project to evaluate: OpenContext (2026-12-25). The City runs it from `CityOfBoston/OpenContext`; active development is at `sgarcese/OpenContext`, which welcomes issues and pull requests
- [x] **You: pick how to evaluate it.** Picked 2026-12-25: all three. In order: tool checks with no AI (C), 81 practice crime claims (B), then 60 resident questions, the main result (A)
- [x] Design doc: `docs/superpowers/specs/2026-12-25-opencontext-evaluation-design.md`
- [x] **You: approve the design.** Approved 2026-12-26: "yes but spend only $2". The cap in `harness/provider_limits.toml` is now $8.43 ($6.43 was spent before)
- [x] Implementation plan: `docs/superpowers/plans/2026-12-26-opencontext-evaluation.md` (11 tasks). Parts, limits and every change to the plan: `experiments/opencontext/PLAN.md`
- [x] Start both copies of OpenContext through the recorder
- [x] Part C, 41 checks of each copy with no AI: `experiments/opencontext/TOOL_CHECKS.md`. City's copy: 22 work, 6 give a missing or wrong answer with no warning. Active copy: 30 and 4. Ten faults explain every bad grade. The first 40 checks missed the tenth; part A found it
- [x] Trial, $0.05
- [x] Part B, 80 practice crime claims, $0.71. Right: 73 with the City's copy, 65 with the active copy, 6 for the same AI with no data, 75 with our own tools on December 24. None of the 22 wrong answers is the tool's fault. Results: `experiments/opencontext/results.json`, causes: `causes.toml`
- [x] Write the 60 questions, and have three fresh AI sessions work them all out again (59 of 60 the same; the other had a second fair answer): `experiments/opencontext/QUESTIONS.md`
- [x] **You: read the 60 questions.** Read and agreed 2026-12-27, and frozen the same day
- [x] Part A, the 60 questions, run twice, $0.68. Right, of the 51 that can be answered: 46 with the City's copy, 49 with the active copy, 1 without the tool (the second time 48, 51 and 1). With either copy, the AI also said so all nine times the data can't answer. One fault, named files listed as "None", is behind 4 of the 5 wrong answers with the City's copy
- [x] The report: `experiments/opencontext/REPORT.md`. Its tables come from `results.json` (`python -m opencontext_eval.report`), and tests hold the page to it
- [x] The owner checked ten of the 29 wrong answers on 2026-12-31 and agreed with the cause for nine. They think 275 is a fair answer to the tenth, polling places. It stays marked wrong, because the questions page named it as the easy mistake before the run, and the report gives their view
- [x] A second AI, from another company, at no cost: Nemotron 3.5 Super VL (NVIDIA), a free model at OpenRouter, on 2026-12-29 and 30. Right, of the same 51: 44 with the City's copy, 49 with the active copy, 0 without the tool. It got wrong 5 of the 7 that Claude got wrong with a copy, and said itself that it couldn't tell which year's file was which
- [x] A third, Particle-1 (Particle AI), also free, on 2026-12-30 and 31. Right, of the same 51: 48 with the City's copy, 50 with the active copy, 3 without the tool. All 4 of its wrong answers with a copy are ones Claude got wrong too. Without the tool it guessed: 22 wrong answers, against Claude's 5. No more AIs are planned
- [x] Two fixes sent to the active copy, `sgarcese/OpenContext`, on 2026-12-29 with the owner's yes: file names ([issue 66](https://github.com/sgarcese/OpenContext/issues/66), [pull request 67](https://github.com/sgarcese/OpenContext/pull/67)) and filters ([issue 68](https://github.com/sgarcese/OpenContext/issues/68), [pull request 69](https://github.com/sgarcese/OpenContext/pull/69)). Their automatic tests wait for a maintainer's go-ahead. Answer any review there:
  - **File names** (branch `fix/ckan-resource-names`, `names-issue.md`, `names-pr.md`): shows the names of 394 files now listed as "None" or "Unnamed". This is the fault that cost the most answers
  - **Filters** (branch `fix/ckan-filters`, `filters-issue.md`, `filters-pr.md`): one line that makes filters work. That copy goes from 30 to 35 of the first 40 checks
- [x] Published on 2026-12-31 with the owner's yes: the branch is online, in a pull request to `main`, and the README leads with the result
- [ ] **You: look over the pull request, then say whether to merge it.** The README on the main page changes only then
- [ ] Optional, about $0.15 of the $0.56 that is left: the same 60 questions on the City's copy with only the name fix, to show before and after
- [ ] Tell the City that `UCR_PART` and `OFFENSE_CODE_GROUP` are empty in its crime files since 2019

### Done: unblock and clean up
- [x] **B1**: make the sandbox portable (DuckDB `memory_limit` plus a guarded rlimit). 251/251 on macOS.
- [x] Re-run the suite on Linux — found and fixed the `RLIMIT_AS`/DuckDB 2.0 segfault (B8)
- [x] **B2**: add `specs` and `ingest` to wheel packages
- [x] **B3**: fix the two catalog slugs. Remove the UNVERIFIED banner from `catalog.txt`.
- [x] **B4**: update the README test count and status list
- [x] **B6**: `uv run pytest` is the single entry point; `uv.lock` committed. (Still install `uv` on the Mac.)
- [x] **CI**: `.github/workflows/tests.yml` — ubuntu+macos × py3.12+3.13, locked installs, lockfile freshness job

### Phase 1: data and claims (the risky track, so start it first)
- [x] First live pull: `python -m ingest.pull` into `data/raw/` (§4a)
- [x] `ingest/build_db.py` CLI plus `TableSpec`s for the core tables (§4b)
- [x] `ingest/verify_snapshot.py` CLI
- [ ] Assign each crime incident to a neighborhood at build time (point-in-polygon against `neighborhoods._geometry`), since agent SQL likely can't load the spatial extension. Needed for the `geography=neighborhood` spec option.
- [ ] FIO harmonisation (RMS vs Mark43, contact vs person files), then load as tables
- [x] `ingest/offense_codes.py`: UCR part and crime flag per (code, description), description variants normalized, originals kept (§4c)
- [ ] **You: review the 85 draft labels** in `ingest/offense_code_labels.csv` and flip `reviewed` to `yes` as you go. Start with 1831/1832 (39k rows, moves the drug trend), then 530, 3305, and the `is_crime` overrides. Rebuild afterwards (`python -m ingest.build_db`)
- [x] Decide incident vs offense counting grain across the 2019 break (§4d): distinct incidents always; new `multi_offense` dimension
- [ ] **BLOCKED on you: get a Census API key** (https://api.census.gov/data/key_signup.html) and put it in `.env` as `CENSUS_API_KEY=...` (`.env` is gitignored)
- [ ] `ingest/acs_population.py` (Census API, tract level, area-weighted to neighborhood and district). Decided (§4e): the CKAN estimates are *not* enough for `acs_5yr`/`decennial`; they're a candidate third option `city_estimate`
- [ ] Add the city population datasets and the tract-approximated neighborhood boundaries to `ingest/catalog.txt`. The historical data is a ZIP (unsupported format), so it needs a parser or a manual extract
- [x] `corpus/limitations/*.md`: 15 docs with stable `LIM-*` IDs, plus a validating loader (§4f)
- [ ] Manual exploration, 3+ hours. Write `notes/surprises.md` with 20 entries. 22 are already recorded in §4a, §4c and §4f from my queries; this item is your own hands-on pass
- [x] `claims/sources/`: scrape the BPD weekly crime-stats archive with dates preserved (§4g). 159 usable posts (2023–2026), 420 PDFs
- [x] `claims/bpd_extract.py`: parse the PDFs into figures with provenance, classify report type from content, recompute BPD's arithmetic and flag mismatches (§4g)
- [ ] Optional: OCR the 2 image-only PDFs, and parse the firearm-arrest reports if firearm claims are wanted
- [x] Claim schema and BPD claim generation: `claims/schema.py`, `claims/bpd_claims.py`, `claims/corpus/bpd.jsonl` (108 claims, v0.1.0, §4h)
- [x] Hand-verify 5 BPD claims against the snapshot (§4h): 3 hold, 2 don't on a naive spec
- [x] Hand-source about 40 claims: 43 from 11 pages (§4i). Not yet covered: Universal Hub, council statements, and forums (r/boston). Forums were skipped for now because they attribute to individuals
- [x] **DoD:** 5 BPD claims hand-verified (§4h); **151 claims** in the corpus (§4i). Phase 1's other items (population denominators, your label review and exploration pass) remain open

### Phase 2 finish: the real evaluator
- [x] `specs/compute.py`: `(claim, spec) -> float | None`, counting distinct incidents and joining `offense_codes`, plus `space_for(claim)` (§4j). It uses a verified read-only connection rather than `env/sandbox`, which exists to contain *model* SQL
- [x] CLI: `python -m specs.run` writes `specs/curves.jsonl` and `specs/summary.json` in one step (instead of the roadmap's two)
- [x] **DoD:** every corpus claim has a curve. Headline, v0: **6 of 119 computable claims (5%) are underdetermined** (§4j). That's provisional: the space is still narrow
- [ ] **You: decide the change-claim tolerance** (§4j, issue 1; §4n, 3). For now it stays at ±5 points (±1 for "flat") and the agent is told. Options: count-based tolerance, or one relative to the stated magnitude
- [ ] Widen the spec space (§4j, issue 2): window reading for partial-year vs full-year claims; homicide counting (the open data has no ruling-date field); neighborhood geography (spatial join at build time); population denominators (needs the Census key)
- [ ] Engine gaps: gun-recovery channels (`firearm_recovery`), neighborhood geography (4 claims)

### Phase 3: reproducibility audit (first finding with no model)
- [x] `experiments/reproducibility_audit.py` plus `experiments/REPRODUCIBILITY.md`: BPD figures vs the open data, deltas by measure, year, district and report age, with diagnosed causes (§4k)
- [ ] Optional follow-ups: investigate residential burglary and robbery gaps; parse the homicide footnotes (ruled-in-year counts) to test the ruling-date explanation; consider a `data_vintage` spec dimension (claim-date vs current data)

### Phase 4–5: agent and runner
- [ ] Add `litellm` dependency; `.env` via `pydantic-settings`; a hello-world call per provider, plus Ollama
- [x] `env/tools.py`: list_tables, describe_table, query, read_limitation_doc, submit_verdict; errors as data (§4l). `compute` and `search_schema` deferred
- [x] `env/loop.py` plus `env/models.py`: step budget, forced submit, nudges, timeout, pluggable scaffold (ReAct, single-shot); scripted and Ollama adapters (§4l)
- [x] **Phase 4 DoD:** malicious and runaway queries contained at the tool layer; one claim end to end (scripted agent on the real snapshot, traced, replayed, scored)
- [x] OpenAI-compatible adapter (OpenRouter, Groq, Ollama `/v1`) plus `python -m env.smoke` (§4l)
- [x] **You: create a free OpenRouter key (no card) at openrouter.ai and add `OPENROUTER_API_KEY=...` to `.env`**. Done; first real runs 2026-09-23 (§4l)
- [x] Settle what the agent is judging, tell it, and re-run (§4n). Decided 2026-12-24: the percentage, within the label's own tolerance
- [x] Finish the full Sonnet run (§4n): 100 of 100, $4.06
- [x] `false_alarm_rate` next to `spec_sensitivity_recall`, and claims without an answer key left unmarked (`SCORER_VERSION` 1.2.0)
- [ ] **Make the "underdetermined" labels real** (§4n, 1): 6 of 8 are tolerance accidents. Do this before any more paid runs
- [x] **Shakedown first** (done 2026-12-24, §4n; history follows) (decided 2026-09-27, $0): spec at `docs/superpowers/specs/2026-09-27-harness-shakedown-design.md`. Implementation plan: `docs/superpowers/plans/2026-09-27-harness-shakedown.md` (19 tasks). It is the acceptance test for the runner, cache and ground-truth items below, and adds R1–R12 (shakedown `purpose`, provider in config, infra failures kept out of `trajectories.jsonl`, cache keyed on full tool specs, deterministic replay, HF preset, Ollama `num_ctx`). **Progress:** M1 (Tasks 1–13) done 2026-09-27. Stage 1 gate (Task 15) passes as of 2026-10-13: 608 tests and `claims.split --check`. Stage 0 (Task 14) partly measured: largest prompt 3,493 tokens, so `context_window` stays 16384; query and `describe_table` output are deterministic on the snapshot. Still to do in Stage 0: the Ollama probes (the `qwen3:4b` pull was interrupted; re-run `ollama pull qwen3:4b`, which resumes) and the Groq and HF steps. **You:** add `GROQ_API_KEY` and `HF_TOKEN` to `.env` (Stage 0 steps 5–6, Stage 4). **Changed 2026-10-26:** HF's pricing page now lists no monthly credit for free accounts (the spec assumed $0.10), so any HF run needs prepaid credit or PRO ($2/month included). HF routes at provider prices with no markup; its live list (`router.huggingface.co/v1/models`) puts Qwen3-4B-Instruct-2507 on nscale at about $0.07 per 100 claims and gpt-oss-120b on deepinfra at about $0.32, at an estimated 40K input and 10K output tokens a claim. Moving the local volume to HF is under discussion. **Free options, surveyed 2026-10-26:** Google Gemini API free tier (per-project limits in AI Studio; third-party figures 10 RPM and 250–500 RPD per Flash model) and NVIDIA NIM at build.nvidia.com (about 40 RPM, no published daily cap, for prototyping) are the two with real volume; Groq free is 1K RPD but 8K TPM and 200K TPD per model; OpenRouter free is 50 a day. No longer free: HF, Cerebras (now a 30-day $5 trial that needs a card), GitHub Models (retired 2026-07-30). Mistral's free mode and Ollama Cloud's free starter usage publish no limits. **Claude API costed 2026-12-02** (live price list): with prompt caching, an estimated ~$0.008 a claim on Haiku 5.5, ~$0.16 on Sonnet 5.5, ~$0.32 on Opus 5.5, ~$0.62 on Fable 5.2 (assumes ~12K output, ~12K cache-write and ~80K cache-read tokens a claim; to be measured on 5 claims first). **Budget set 2026-12-24: $10 in all, Haiku first, then up.** Sonnet and Opus are now 5.6, at the 5.5 prices. Built the same day: `env/claude.py` (official SDK; thinking replayed unchanged, tools never narrowed mid-conversation, no forced `tool_choice`, no `temperature`), `harness/budget.py` (a dollar ledger that reserves each request's worst case and stops at $9.50 across all runs), and the paid plan `experiments/shakedown-claude.toml`. Haiku replaces the local Llama and Qwen volume runs. Publish runs still need a pinning rule that accepts Claude's undated IDs
- [x] **You: decide how to pay for real runs.** Decided 2026-12-24: $10 on the Claude API (above). That covers the shakedown, not a Phase 6 frontier run over the whole corpus. Background: free tiers are for smoke tests only (§4l). $10 of OpenRouter credit lifts the cap to 1,000 requests a day, and a full 151-claim pass on a paid open-weight model costs about $0.54–1.18. Phase 6's pinned frontier run needs a paid, dated model ID either way
- [x] Scorer fixes from §4l: rounding tolerance in `value_in_range`, no value for a change from zero, and each claim says which number to report (`SCORER_VERSION` 1.1.0)
- [ ] Required citations filtered by the tables a claim touches (§4l, issue 2)
- [x] `harness/ground_truth.py`: build `GroundTruth` for every claim from `specs/curves.jsonl`, replacing the demo's inline version (`66aff99`)
- [x] `harness/runner.py`: concurrency, backoff, k rollouts, resumable, attempts kept out of the trace, stop rules (`133825a`, `568032f`)
- [x] `harness/cache.py`: write-through SQLite, keyed on (provider, model, params, `tool_choice`, messages, full tool specs) plus `replicate_index` under bypass (`7979491`, `fd61314`)
- [x] **B7**: bound the DuckDB spill directory before running agents at scale (`303cf9f`, `976ec77`)
- [ ] Stream datastore pages to Parquet instead of holding all records in memory (pull peaks at 2.8 GB)
- [ ] Record skipped resources in the manifest, not just the pull report (needs `MANIFEST_VERSION` 3)
- [x] **DoD:** one claim end-to-end; kill and resume with zero duplicate spend. Proven offline at all 15 failpoints (at most 1 repeat, only for a kill between a response arriving and its cache commit, spec §7.1); proven live 2026-12-24 with a real `kill -9` at 14 of 100 claims: 0 duplicate fetches (§4n)

### Later (see `docs/planning/ROADMAP-CLAIMBENCH.md` for details)
- [ ] Phase 6: metrics CLI, dev/test split (100/50), first frontier run, numbers in README
- [ ] Phase 7: corpus to 250, hand labels, second labeler on 40, MDE
- [ ] Phase 8: experiment battery (model compare, tool ablation incl. oracle and anti-oracle, scaffolds, step budget, prompt ceiling, memorization)
- [ ] Phase 9: clustered bootstrap, variance, `sql_faithfulness` judge validation (AC1 + κ)
- [ ] Phase 10: eval regression gates (pr_smoke replay, nightly, data_refresh) — the test CI landed 2026-11-17; `analysis/drift.py`, `diff_runs.py`, suppression-boundary test
- [ ] Phase 11: leaderboard static site, claim explorer, datasheet, one-command reproduction
- [ ] Phase 12: run the test split once, writeup, Inspect AI port

---

## 6. Done log

| Date | Commit | What |
|---|---|---|
| — | `9638362`…`521a1bf` | Roadmaps v2, engineering review, ClaimBench design, and feasibility check (§0) |
| — | `0156aac` | Harness core: SQL guard, sandbox, run identity (78 tests) |
| — | `df365e2` | Spec-curve ground-truth engine (129 tests) |
| — | `b90ae74` | Trace schema and pure scoring split (169 tests) |
| — | `2cf056e` | CKAN ingest with non-datastore fallback (224 tests) |
| — | `255b634` | build_db with measured cast loss and dual checksums (249 tests) |
| 2026-09-22 | — | Status review: found B1–B6 and verified the catalog live |
| 2026-09-22 | `5fb3510` | Cleanup: portable sandbox memory cap (B1), wheel packages (B2), catalog slugs (B3), README (B4). 251 tests |
| 2026-09-23 | `2f14e40` | First live pull: XLSX parsing, empty-datastore fallback, skip list for alternate renderings. Manifest committed, 7 data findings. 260 tests |
| 2026-09-23 | `cde858c` | Snapshot build: `build_db`/`verify_snapshot` CLIs, `ingest/tables.py` (11 tables), coverage check, GeoJSON geometry kept. Sealed manifest. 274 tests |
| 2026-09-23 | `3ec16cb` | Offense-code lookup: `offense_codes` derived table, 85 draft hand labels, derived-table support in `build_db`, failed builds leave no file. 300 tests |
| 2026-09-23 | `ae8d93d` | Counting-grain decision: distinct incidents always, `multi_offense` dimension added (§4d). 300 tests |
| 2026-12-23 | — | Snapshot rebuilt on a December pull after a container reset; 3 months of data and label drift measured (§4m) |
| 2026-11-17 | `d7350c8` | CI: offline suite on Linux+macOS × py3.12+3.13, locked installs, lockfile-freshness job |
| 2026-11-17 | `6adf19c` | Linux re-run found 4 failures: sandbox SIGSEGV under `RLIMIT_AS`+DuckDB 2.0 (now `RLIMIT_DATA`), and byte-identity assertions dropped. `uv.lock` committed, `duckdb<3`. 458 tests on Linux |
| 2026-09-23 | `38f56de` | Population denominators investigated (§4e): Census API needs a key (blocked); city estimates correct a census undercount, so they're a third option, not a substitute |
| 2026-09-23 | `9514fd1` | Limitations corpus: 15 docs, validating loader, 6 new findings, 2 of my earlier claims corrected. 319 tests |
| 2026-09-23 | `552a1ad` | BPD archive scraper: 639 posts indexed, 420 PDFs, 12 lost to link rot (§4g). 329 tests |
| 2026-09-23 | `2c0467d` | BPD figure extraction: 113,556 figures from 305 reports, 312 failed consistency checks in BPD's own reports. 351 tests |
| 2026-09-23 | `9b8b7df` | Claim corpus v0.1.0: schema, 108 BPD claims from 29,661 candidates, 5 hand-verified; `ucr_part` shadowing bug fixed; extractor Grand Total fix. 365 tests |
| 2026-09-23 | `562ba63` | Corpus v0.2.0: 43 hand-sourced claims from 11 verified pages (151 total), schema v2, `ChangeAssertion.bound`. 384 tests |
| 2026-09-23 | `9ceb842` | `specs/compute.py` plus `specs/run.py`: curves and v0 labels for all 151 claims; `offense_mapping` dimension; 5% underdetermined (provisional). 413 tests |
| 2026-09-23 | `786a0d3` | Phase 3 reproducibility audit: 305 reports vs open data, domestic-assault exclusion found, 4.3% revisions, 3–4 point favorable bias in weekly comparisons. 418 tests |
| 2026-09-23 | `db15a92` | Phase 4 agent environment: tools, loop, scaffolds, scripted and Ollama models; scripted end-to-end run scored; corrected the Herald/Globe measure swap. 450 tests |
| 2026-09-23 | `addbd60` | OpenAI-compatible adapter for free hosted models (OpenRouter, Groq) plus `env.smoke`; free-model survey. 455 tests |
| 2026-09-23 | `0841d03` | First real-model runs on OpenRouter free models; adapter hardening from them (embedded upstream errors, transport retries, forced `tool_choice`, second forced attempt, 8K output). 458 tests |
| 2026-09-23 | `5cee9c2` | First real scored verdict: Nemotron 3 Super (free) overclaims on the Herald shootings claim; trajectory saved as a fixture; third scoring-contract issue recorded |
| 2026-09-26 | — | Status check: 458 tests re-run (pass); stale §1/§2/§5 entries corrected (real-model runs, adapters, code size, OpenRouter key task) |
| 2026-09-27 | `4cf2d50` | Shakedown design: $0 run strategy (local Ollama volume, hosted slice on OpenRouter/Groq/HF, offline fault injection), dev split pulled forward, 4 harness gaps found in review. Then the implementation plan; probes corrected the spec (kill guarantee, torn logs, threads=1, spill-dir order, 4 infinite ranges) |
| 2026-09-27 | `5767351`…`44bf20f` | Shakedown M1 (plan Tasks 1–13): dev/test split and subsets, per-claim ground truth, run identity v2, deterministic tool output, bounded spill dir (B7), error taxonomy, trace schema v2, HF preset and Ollama `num_ctx`, failpoints, response cache, request log, quota gate, resumable runner, Tier 1 scorer-bound and kill-and-resume tests, shakedown CLI. 608 tests |
| 2026-10-13 | — | Stage 1 gate passes (608 tests, split check). Stage 0 partial: largest prompt 3,493 tokens; outputs deterministic. `qwen3:4b` pull interrupted |
| 2026-12-24 | `3d29ef9` | Claude connection on the official SDK, $9.50 hard cap, `refused` as its own outcome, paid run plan. 649 tests |
| 2026-12-24 | `bbacdb6`…`a1e4a9d` | Shakedown run live on Claude and reported (§4n): $2.01 spent. Fixed the ablation prompt naming a missing tool and a thin worst-case token margin. Found that most claims ask about counts the label ignores. 650 tests |
| 2026-12-24 | `47f7d51`…`8920567` | Merged the other session's CI, DuckDB 2.0 and December work; dev/test split frozen when labels move; Linux CI green for the first time; claims state what they are judged on; non-domestic assault computed; scorer 1.1.0; fresh snapshot; Haiku re-run (86 of 100), Sonnet 28 of 100 before the account limit. 960 tests |
| 2026-12-24 | `6679b6e` | Full Sonnet run (100 of 100); `false_alarm_rate`; claims without an answer key unmarked; found that 6 of 8 "underdetermined" labels are tolerance accidents. 963 tests |
| 2026-12-25 | `b244009`…`c72c20f` | Repo opened up for visitors and merged to `main`: new README, planning documents moved to `docs/planning/`, `.env.example`, macOS CI by hand only. The audit re-run on September's snapshot reproduces all 39,016 rows, and now also compares direction on only the crimes both sources include: 69 of 152 reports, against 73 on raw totals. OpenContext chosen as the project to evaluate. 964 tests |
| 2026-12-25 | `1891061` | Fixed the crash-recovery test that failed on macOS now and then: a failpoint now stops the thread that hit it until the kill lands. 965 tests |
| 2026-12-26 | `064337d`…`0b0b21d` | OpenContext evaluation: design and plan, a recorder for the City's site, both copies run unchanged, parts C and B done with a cause for every wrong answer, and the 60 questions of part A written and worked out twice. Then the code that grades part A and fills the report's tables. 1,249 tests |
| 2026-12-27 | `b810f63`…(this commit) | Part A run twice, every wrong answer read, and the report written. On the way: names with a code in brackets count as the name; the reply store keeps the order of an AI's arguments (a rerun had gone another way because of it, and is set aside); a 41st tool check, for file names. Two fixes for the active copy built and tested here, not sent. 1,260 tests |
| 2026-12-27 | (this commit) | A fresh AI session checked the whole branch and the report against the raw runs. No score changed. Corrected: a false "filters never work" (they work in `aggregate_data`), the uneven December comparison, a miscount of wrong IDs (81, not 70), and several sentences stronger than the evidence. Fixed: looking at one tool check wiped the day's saved replies; a changed copy could be started under the old name; the "run it again" steps stopped halfway. New: `report score`, and tests of how `run.py` joins its parts (seven deliberate breakages, all caught). 1,280 tests |
| 2026-12-29 | (this commit) | The two fixes went to `sgarcese/OpenContext`: issues 66 and 68, pull requests 67 and 69. The report links to them. 1,280 tests |
| 2026-12-30 | `e6458ba`…`362c2f5` | Free models from other companies can now take the same test, with nothing spent. The first, Nemotron 3.5 Super VL, came out like Claude: 44, 49 and 0 of 51. The second, Particle-1, is running |
| 2026-12-31 | `6c33dba` | Particle-1 finished: 48, 50 and 3 of 51. The report now compares three AIs, and files with no name trip up all of them. $0 spent |
| 2026-12-31 | `7b535de` | The owner's check of ten wrong answers is done: nine causes agreed, and their view on the tenth, polling places, is in the report. No score changed |
| 2026-12-31 | (this commit) | Published: the README leads with the OpenContext result, and the branch goes to `main` by pull request |

---

## 7. Working conventions (from the codebase)

- Everything in `tests/` runs offline: no network, no keys, no snapshot. Ingest code sits behind the
  `Transport` protocol so it can be faked.
- Scoring is pure. Any change to a metric bumps `SCORER_VERSION`.
- `not computable` (`None`) is distinct from `false` throughout the spec engine.
- Commit messages follow `Add <thing> (<N> tests)`.
- `main` is what visitors see. Work on a branch and merge by pull request with a merge commit.
