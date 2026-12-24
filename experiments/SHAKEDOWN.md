# Harness shakedown

> **These are harness diagnostics from unpinned and small models. They are not results.**
> There are deliberately no per-model accuracy tables here.

Finished 2026-12-24. Everything ran on the 100 dev claims or subsets of them; the 51 test
claims were not touched. Raw tables: `experiments/results/shakedown/tables.md`. Working
notes: `experiments/results/shakedown/notes.md`.

**In short.** The harness works: every claim in every arm ended in a scorable verdict, a
real `kill -9` lost nothing, and no error is unexplained. It cost $2.01 of the $10 budget.
The answer key is what needs work before any number is worth publishing: **most claims ask
the agent about two counts and a percentage, and the label checks only the percentage**
(section 8).

## 1. What ran

The local models and most of the hosted slice in the original plan were replaced by Claude,
on a $10 budget: the Mac has 8 GB of memory and a local pass was estimated at 4 hours an arm.

| Arm | Model | Claims | Scorable | Cost | Per claim |
|---|---|---|---|---|---|
| Full agent | Haiku 5.5 | 100 | 100 | $0.32 | $0.0032 |
| No tools (single shot) | Haiku 5.5 | 100 | 100 | $0.048 | $0.0005 |
| No limitations docs | Haiku 5.5 | 20 | 20 | $0.068 | $0.0034 |
| Full agent, 3 repeats | Haiku 5.5 | 20 × 3 | 60 | $0.176 | $0.0029 |
| Full agent | Sonnet 5.6 | 10 | 10 | $0.455 | $0.046 |
| Full agent | Opus 5.6 | 10 | 10 | $0.748 | $0.075 |
| Forced out-of-steps | Sonnet 5.6, Opus 5.6 | 1 each | 2 | $0.060 | |

The no-tools and no-docs arms were each run twice, before and after the prompt fix in
section 4; the table shows the second run. Total spent, including both and $0.018 still held
for three requests in flight at the kill: **$2.01**. The cap is $9.50.

## 2. Stage outcomes

| Stage | Outcome | Notes |
|---|---|---|
| 0. Measure | Pass | Ollama probes dropped along with the local runs |
| 1. Offline | Pass | 650 tests, including a kill at each of 15 failpoints |
| 2. Smoke, read by hand | Pass | 10 of 10 coherent |
| 3. Volume | Pass, one shortfall | The guard audit has 12 rejections, not the 20 asked for: that is all there were |
| 4. Higher models | Pass for Claude; two criteria not met | See below |

Stage 3 in detail:

- **Real `kill -9`:** killed at 14 claims, resumed to 100 of 100, 0 duplicate fetches, no
  orphan workers.
- **Free replay:** re-running all 100 claims sent 0 requests and cost $0, with identical
  trajectories.
- **Repeats are real:** 3 distinct first responses on all 20 claims. The verdict was the same
  all three times on 16 of 20.
- **Metrics:** all 9 applied at least once.

Not met in Stage 4:

- **No quota ran out mid-run**, so a live stop at the spending cap is unproven. Offline tests
  cover it.
- **Groq and Hugging Face were not run.** Claude replaced them.

## 3. Errors

No infrastructure, harness or unknown errors in any arm. **Unexplained: 0.** The rest are the
models' own mistakes, returned to them as data:

| Class | Count |
|---|---|
| `sql_error` | 69 |
| `unknown_table` | 7 |
| `guard:disallowed_qualifier` | 6 |
| `guard:multiple_statements` | 6 |
| `unknown_limitation` | 5 |
| `bad_arguments` | 4 |
| `syntax_error` | 2 |

## 4. Bugs found by the live runs

| Bug | Fix | Test |
|---|---|---|
| The two ablation arms were told to use `read_limitation_doc`, which they don't have. In 4 of 20 no-docs episodes the model reached for it, once as SQL. After the fix: 0 | `f224e58`; both arms re-run | `tests/test_loop.py::test_the_prompt_names_only_tools_the_model_has` |
| The spending cap's worst case assumed 2 characters a token. Real prompts run 2.3 to 2.7, too close for a guarantee | `bbacdb6`: now 1.5 | `tests/test_budget.py::test_the_worst_case_is_a_full_length_answer_to_an_uncached_prompt` |

**Open: `submit_verdict` asks the no-docs arm for limitation IDs it cannot look up.** In 5 of
20 episodes the model made some up, was rejected, and resubmitted. It costs a turn, not a
claim. The fix changes that arm's tool definition, so it should go in with the change in
section 8, and the arm be re-run once.

Bugs found while building the offline tiers are in the commit log, `5767351` to `44bf20f`.

## 5. Timings

Model time per claim, excluding SQL. Runs go three claims at a time.

| Arm | Median | Slowest | Calls per claim |
|---|---|---|---|
| Haiku 5.5, full agent | 17 s | 40 s | 6.6 |
| Haiku 5.5, no tools | 3 s | 5 s | 1.0 |
| Haiku 5.5, no docs | 17 s | 32 s | 7.0 |
| Sonnet 5.6, full agent | 15 s | 28 s | 4.8 |
| Opus 5.6, full agent | 13 s | 19 s | 3.9 |

## 6. Token check

- The repo's own estimate (4 characters a token) comes to 0.65 of what Claude reports. It
  only feeds the free-tier token gates, so it is left alone. The dollar cap does not use it.
- **Not checked:** our ledger against Anthropic's own usage page. That needs the account
  owner. The ledger is computed from the token counts Anthropic returns, at list prices.

## 7. Guard audit

All 12 rejections were read. None is a guard bug.

- **6 queried `information_schema`.** `list_tables` and `describe_table` give the same facts.
- **6 sent several statements in one call.** Each can be sent alone, which is what the models
  did next.

## 8. What this says about the answer key

No label has been changed. These are decisions for the project owner.

### The question and the label don't match (the main finding)

A typical claim reads: *"BPD put Part One crimes in district A01 at 2,174 for January 1 –
December 28, 2025, down from 2,258 (−4.0%)."* That is two counts and a percentage. The label
tests only the percentage, within 5 points. The agent is told neither fact.

The counts often don't reproduce from the open data, so a careful agent says "contradicted"
where our label says "supported". For A01, Haiku computed −3.95%, noted that it matches, and
rejected the claim because the counts were 1,993 and 2,075.

On the 100 dev claims, Haiku's full run:

| Claims labelled "supported" | Haiku agreed |
|---|---|
| Text gives counts and a percentage (35) | 6 |
| Other claims (9) | 6 |

- Haiku said "contradicted" on 22 of those 44. In **20 of the 22 its own number was within 1
  point of ours**, so it did the analysis we wanted and was marked wrong.
- In 19 of those 20, its stated reasons include counts that don't reproduce. The other one
  (aggravated assaults, published +3%, computed +6.9%) is purely about tolerance.
- About 115 of the 151 claims have counts and a percentage in the text.
- The ten-claim Sonnet and Opus slices can't show whether those models do the same: they
  contain only 3 "supported" claims, and both models agreed with all 3.

**Recommendation:** tell the agent what is being judged (the stated change, and how close
counts as a match), and leave the counts in as context. Testing the counts as well is the
alternative, but it would turn many "supported" labels into "contradicted", because the
open data omits some of what BPD counts.

### The tolerance treats near-identical claims differently

- Auto theft, published +1.4%, computed about +5%: **supported**, inside ±5 points.
- WBUR's major crime, published +1%, computed +4.2%: **contradicted**.

The second is encoded as "flat", which allows only ±1 point. 14 claims state a percentage and
are encoded this way; 9 of them are labelled "contradicted". Sonnet and Opus both called the
WBUR claim supported.

### `value_in_range` marks rounding as an error

The range is often a single point, so −5.5 fails against −5.5118. Of the values that missed,
45 of 56 (Haiku), 5 of 6 (Sonnet) and 4 of 5 (Opus) were within 5% of the range. It needs a
tolerance.

Four claims have a range that runs to infinity, because the earlier count is zero. The three D14, A15 and A07 homicide claims from BPD and the Globe's D14 claim
need their own rule.

### `computed_value` has no stated unit

On the Herald shootings claim, Sonnet and Opus both submitted 114, the count. Our range is a
percent change, −3.4 to 2.1. Both scored as wrong. The tool should say which it wants.

### Required citations

Citation F1 applied to only 4 of the 100 dev claims, so this run adds no evidence on whether
required citations are too broad. The headline metric, `spec_sensitivity_recall`, also rests
on those 4. The spec space has to widen before either can say anything.

### Two likely label errors

- **Non-domestic aggravated assault** (4 claims: 3 dev, 1 test) is labelled "unverifiable".
  `LIM-EXCLUDED-OFFENSES` says the open data matches BPD's figure (median ratio 1.008).
- **Larceny from vehicles** flips from −6.8% to +11.3% depending on whether parts and
  accessories (code 615) count. The spec space always includes them.

## 9. What a next run would cost

At the measured rates, one pass over the 100 dev claims is about $0.32 on Haiku 5.5, $4.60 on
Sonnet 5.6 and $7.50 on Opus 5.6. The Sonnet and Opus figures extrapolate from ten claims.
$7.49 is left under the cap: enough for Haiku and Sonnet in full with Opus on about 30, but
not for both Sonnet and Opus in full. It should wait until section 8's first item is settled,
since that changes the prompt and would make earlier runs incomparable.
