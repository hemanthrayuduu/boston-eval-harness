# Harness shakedown

> **These are harness diagnostics from unpinned and small models. They are not results.**
> There are deliberately no per-model accuracy tables here.

Finished 2026-12-24. Everything ran on the 100 dev claims or subsets of them; the 51 test
claims were not touched. Raw tables: `experiments/results/shakedown/tables.md`. Working
notes: `experiments/results/shakedown/notes.md`.

**In short.** The harness works: every finished claim in every arm has a scorable verdict, a
real `kill -9` lost nothing, and no error is unexplained. The shakedown's main finding was in
the answer key: most claims ask about two counts and a percentage, and the label checks only
the percentage (section 8). That is now fixed, and section 10 has the re-run: Haiku's agreement
with the labels went from 52 to 86 of 100. Sections 1 to 9 describe the first runs, on the
September snapshot.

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

- **No quota ran out mid-run** in these runs. It happened in the follow-up (section 10), and the
  run stopped cleanly.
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

### Two suspected label errors: one real, one not

Both were checked against BPD's own published counts.

- **Non-domestic aggravated assault** (4 claims) was labelled "unverifiable" and is computable:
  1,570 → 1,681 in the open data for 2023 → 2024, against BPD's 1,644 → 1,667. **Fixed.**
- **Larceny from vehicles** is right as it is. The result flips if parts and accessories (code
  615) are left out, but BPD's figure plainly includes them: 2,471 with and 1,767 without,
  against BPD's 2,663. **Not changed.**

## 9. What a next run would cost

At the measured rates, one pass over the 100 dev claims is about $0.32 on Haiku 5.5, $4.60 on
Sonnet 5.6 and $7.50 on Opus 5.6. The Sonnet and Opus figures extrapolate from ten claims.
$7.49 is left under the cap: enough for Haiku and Sonnet in full with Opus on about 30, but
not for both Sonnet and Opus in full. It should wait until section 8's first item is settled,
since that changes the prompt and would make earlier runs incomparable.

## 10. Follow-up after the fixes (2026-12-24)

What changed first:

- Each claim now says what it is judged on, for example: *"The claim holds if that change is at
  least -9% and below -1%. Any counts in the claim are context: do not judge them."* The limits
  come from the same code as the label, and a test compares the two for every claim.
- The labels moved to a snapshot pulled on 2026-12-24, and the four assault claims are computed.
- `value_in_range` allows for rounding, and skips changes from zero (`SCORER_VERSION` 1.1.0).
- The no-docs arm is no longer asked for limitation IDs. It made up none this time (5 before).

| Haiku 5.5, 100 dev claims | Before | After |
|---|---|---|
| Agrees with the label | 52 | 86 |
| Agrees, "supported" claims whose text gives counts | 6 of 35 | 35 of 38 |
| Agrees, other "supported" claims | 6 of 9 | 8 of 9 |

The data and three dev labels changed as well as the wording, so not all of the gain is the
wording. The second row is where the wording matters.

**Sonnet 5.6 stopped at 28 of 100.** Anthropic refused further requests: *"You have reached your
specified API usage limits. You will regain access on 2027-01-01."* That is the limit set on the
account, not our cap; our ledger stood at $3.46 of $9.50. The run stopped cleanly, the 28
claims are saved, and no claim lost an attempt. They cost $0.038 each, so the other 72 would
come to about $2.75. On those 28, all of them BPD claims, Sonnet agreed with 26 labels and Haiku
with 25, too few to compare the two.

### What still needs work

1. **The headline metric rewards crying wolf.** `spec_sensitivity_recall` asks whether a model
   notices that a claim depends on how you count. Haiku scores 5 of 5, but it raises that flag on
   54 of 100 claims, including 44 of the 81 with one clear answer. Sonnet raised it on 0 of 28 and
   missed both. It needs a false-alarm rate beside it, as `overclaim_rate` has
   `over_abstention_rate`.
2. **Six claims are labelled "unverifiable" only because our engine can't compute them yet**
   (mostly neighborhood boundaries). A model that manages it is marked wrong: 3 of Haiku's 14
   remaining disagreements. They should be left out of scoring until the engine covers them.
3. **14 claims encoded as "flat" get ±1 point, the rest ±5.** The agent is now told which, so it is
   fair to the agent, but the rule is still uneven.
4. **Only 5 dev claims are underdetermined.** Nothing about the headline metric can be measured
   until the spec space widens.
