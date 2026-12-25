# Shakedown notes

Harness diagnostics, not results. Working notes behind `experiments/SHAKEDOWN.md`.

**Change of plan, 2026-12-24.** The local volume (Llama 3.2 3B, Qwen3 4B) and most of the
hosted slice are replaced by Claude on a $10 budget: Haiku 5.5 for volume, then ten claims
each on Sonnet 5.6 and Opus 5.6. Reason: this Mac has 8 GB of memory and was already
swapping, and a local pass was estimated at 4 hours an arm. Runs:
`experiments/shakedown-claude.toml`.

## Stage 0 (2026-10-13, finished 2026-12-24)

| Measured | Value |
|---|---|
| Largest prompt in the Nemotron fixture | 3,493 tokens |
| Same query, 10 runs / `describe_table`, 3 runs | 1 distinct output each |
| First Haiku claim | 6 requests, 27 s, $0.0034 |
| Haiku, first 10 claims | $0.0031 a claim (estimated beforehand: $0.008) |
| Characters a token, on Claude's own count | 2.3 to 2.7. The repo's estimate of 4 runs about 40% low for these models |
| Prompt caching | Works: every turn reads all of the previous one's prompt |

Not measured: the Ollama probes. The local runs they were for have been replaced.

## Stage 1 (2026-10-13, re-run 2026-12-24: 649 tests)

| Stage 1 criterion | Proven by |
|---|---|
| Scorer bounds (oracle, always-abstain, always-supported, never-submits) | `tests/test_scorer_bounds.py` |
| Each fault class lands in its §3.3 class | `tests/test_shakedown_faults.py::test_transient_faults_*`, `::test_permanent_faults_*`, `::test_exhausted_retries_*`, `::test_a_request_too_big_*`; for Claude, `tests/test_claude.py::test_failures_are_classified` |
| Agent errors stay in the trajectory | `::test_agent_mistakes_*`, `::test_unparseable_tool_arguments_*` |
| Kill at every failpoint: at most 1 repeat, and only for `response_received` | `::test_kill_then_resume_matches_an_uninterrupted_run` (15 cases) |
| Replay through the real sandbox is free | `::test_a_resumed_run_replays_query_turns_from_the_cache` |
| Re-scoring is byte-identical | `tests/test_scorer_bounds.py::test_scores_from_the_trace_file_match_scores_in_memory` |

## Stage 2 (2026-12-24): Haiku 5.5, 1 claim, then 10. Passed

All ten ended in a submitted verdict, with no infrastructure, harness or unknown errors. Every
trajectory was read by hand, and each one is coherent: look at the tables, find the offense
codes, count, check a limitation, answer. The only failed calls were the model's own SQL
(columns guessed on the wrong table), each corrected on the next turn.

The out-of-steps path was forced separately, with a 2-step budget on one claim each for
Sonnet 5.6 and Opus 5.6. Sonnet ran out, and its final request replayed a signed thinking
block with the full tool list and was accepted. Opus submitted before running out, so that
path is proven live on Sonnet only.

### What reading them showed about the labels

The model and the label disagreed on 4 of the 10. None is a harness fault, and none of the
labels has been changed.

| Claim | Label | What the model did | Reading |
|---|---|---|---|
| Auto theft, published +1.4% | supported | Computed +5.1%; said contradicted | The ±5-point tolerance (STATUS §4j) accepts it. The agent is never told a tolerance |
| Robbery, published +9.8% | supported | Computed +14.2%; said contradicted | Same |
| Larceny from vehicles, published −10.9% | supported | −6.8% with code 615, +11.3% without; said underdetermined | Whether parts and accessories (615) count is a choice our spec space does not vary |
| Non-domestic aggravated assault, published −13.7% | unverifiable | Computed −1.7%; said contradicted | **Likely a label gap.** `specs/compute.py` marks this category "not in data", but LIM-EXCLUDED-OFFENSES says the open data matches BPD's non-domestic count (median ratio 1.008). Affects 4 claims: 3 dev, 1 test |

**Corrected after the full run:** tolerance is the smaller part of this. The claims also state
two counts, which the label ignores and the model checks. See `experiments/SHAKEDOWN.md` §8.

## Stage 3 (2026-12-24): Haiku 5.5, every dev claim. Passed

| Check | Result |
|---|---|
| Full agent, 100 claims | 100 scorable, about $0.32 |
| Real `kill -9` at 14 claims, then resume | 100 of 100, 0 duplicate fetches, no orphan workers |
| Same pass again with the cache on | 0 requests, $0, identical trajectories |
| Two processes at once | Shared one ledger and one cache without errors |
| k=3 on 20 claims | 3 distinct first responses on all 20; same verdict all three times on 16 |
| No tools, 100 claims | 100 scorable |
| No limitations docs, 20 claims | 20 scorable |

The no-tools and no-docs arms were run again at `f224e58`, after their prompt stopped naming a
tool they don't have. The model reached for it in 4 of 20 no-docs episodes before, 0 after.

Guard audit: 12 rejections, all read. 6 `information_schema`, 6 multiple statements. No guard bug.

## Stage 4 (2026-12-24): ten claims each on Sonnet 5.6 and Opus 5.6. Passed for Claude

20 of 20 scorable, $0.455 and $0.748. Not done: Groq and Hugging Face (replaced), a live stop
at the spending cap (never reached), and a check of our ledger against Anthropic's usage page.

## Follow-up (2026-12-24)

Re-run after telling the agent what each claim is judged on. See `experiments/SHAKEDOWN.md` §10.
Sonnet's full run stopped at 28 of 100 when the account's own spend limit was reached, which also
meets the Stage 4 criterion for a quota running out mid-run. It resumed
once the limit was raised: the 28 finished claims replayed with 0 requests, and the run reached 100 of 100.
