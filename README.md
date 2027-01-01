# boston-eval-harness

[![tests](https://github.com/hemanthrayuduu/boston-eval-harness/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/hemanthrayuduu/boston-eval-harness/actions/workflows/tests.yml)

**Can an AI agent check a claim about Boston crime against the city's open data, and notice when
the data can't settle it?**

This is a benchmark of 151 real claims from police reports, news stories and official statements,
plus the harness that runs AI agents on it. The answer key is worked out by code from the city's
own data, so no AI is grading another AI.

It also puts the City of Boston's own AI tool to the test.

## How good is the City's own AI tool?

[OpenContext](https://github.com/CityOfBoston/OpenContext) lets AI assistants look things up in the
City's open data. We asked an AI 60 questions a resident might ask, with the tool and without it.
The data can answer 51 of them:

| | Right answers, of 51 |
|---|---|
| The AI on its own | 1 |
| With the City's copy of the tool | 46 |
| With the [newer copy](https://github.com/sgarcese/OpenContext), which is still being worked on | 49 |

The AI was Claude Haiku 5.5. Two free AIs from other companies came out about the same. Four of the
five mistakes with the City's copy came from files that the tool lists without a name. We've sent a
[fix for that](https://github.com/sgarcese/OpenContext/pull/67) to the newer copy.
**[Read the report](experiments/opencontext/REPORT.md).**

## An example from the benchmark

In December 2025 the [Boston Herald](https://www.police1.com/crime/boston-homicides-up-36-in-2025),
citing police figures, reported 116 shootings through November 23, against 120 a year earlier.
That is a 3.3% drop. Does the city's data agree?

| What you count | 2024 | 2025 | Change | Does the claim hold? |
|---|---|---|---|---|
| People shot | 118 | 114 | −3.4% | Yes |
| Shooting incidents | 94 | 96 | +2.1% | No |

Both are fair readings of "shootings", and they point in opposite directions. The right answer is
"it depends what you count". An AI that gives a confident yes or no has missed that, and catching
that mistake is what this benchmark is for.

Every claim is worked out this way, under each reading the harness knows about:

| Answer | Meaning | Claims |
|---|---|---|
| Supported | It holds under at least 95% of the readings | 68 |
| Contradicted | It holds under 5% or fewer | 51 |
| It depends | The readings disagree | 8 |
| Can't be checked | The data doesn't cover it (18), or the harness can't work it out yet (6) | 24 |

## What the benchmark has found so far

**Police comparisons with last year start out looking too good.** Boston police publish weekly
counts before they are final, and within a year revise them up by about 4%. Last year's counts
have already had that correction; this year's haven't. In 69 of 152 weekly reports from 2023 to
2026, the police count of major crime was down or flat on the year before, but the city's data as
of September 2026 shows an increase. That counts only crimes both include, and the reverse never
happened. It comes from comparing early numbers with final ones, not from anyone doing something
wrong. [Read the audit](experiments/REPRODUCIBILITY.md).

**Some official totals can't be checked with public data.** Shooting counts typically match the
police figures to within 1%. But the public crime data has no rapes, and the numbers show it
leaves out domestic assaults too, so totals that include them can't be rebuilt from it.

**The benchmark had a fault of its own.** Claims often quote two counts and a percentage. The
answer key judged only the percentage and the question didn't say so, so careful models were
marked wrong for checking the counts. Practice runs exposed it, and it's fixed.
[Read the practice-run report](experiments/SHAKEDOWN.md).

There are no scores on the benchmark itself yet. Runs so far used the 100 practice claims, to test
it. The other 51 are held back, and no model has been run on them.

## What's next

The maintainers of OpenContext have two fixes from us to look at, for
[file names](https://github.com/sgarcese/OpenContext/pull/67) and for
[filters](https://github.com/sgarcese/OpenContext/pull/69). If they take them, asking the same
questions again will show how much they help.

## How it works

```text
City's open data, frozen ─┐     ┌─> Answer key, worked out by code ─┐
                          ├─────┤                                   ├─> Score
151 real claims ──────────┘     └─> AI agent with read-only SQL ────┘
```

1. **Freeze the data.** 54 files from [Analyze Boston](https://data.boston.gov), 2.3 million rows,
   are downloaded and built into one DuckDB database with checksums, so every run sees the same
   numbers.
2. **Work out the answers.** Code computes each claim under every reading: what to count, which
   offenses to include, what to do with reports that have no location.
3. **Run the agent.** It gets read-only SQL and 15
   [notes on known problems in the data](corpus/limitations/README.md), and has to submit a
   verdict with the number behind it.
4. **Score it.** Scoring never calls a model, so changing a metric costs nothing.

Some details that matter in practice:

- **Unsafe SQL is contained.** Model-written queries have to pass an allowlist, then run in a
  separate process with time and memory limits.
- **Runs survive a crash.** A run picks up where it stopped. In a test with a real `kill -9`, no
  finished work was lost.
- **Spending is capped.** The most each request could cost is set aside before it is sent.
- **Scores come in pairs.** An agent that always says "it depends" would look perfect at spotting
  uncertainty, so that score is always shown next to its false-alarm rate.

## Try it

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/hemanthrayuduu/boston-eval-harness.git
cd boston-eval-harness
uv sync --locked --extra dev
uv run pytest
```

The 1,299 tests take about a minute and need no API key, data or network access.

To download the city's data and rebuild the answer key:

```bash
uv run python -m ingest.pull --datasets ingest/catalog.txt
uv run python -m ingest.build_db
uv run python -m specs.run
```

The city keeps updating its data, so a new download can change some answers. Between September and
December 2026, 8 of the 151 changed.

With the data built, you can run an agent on one practice claim. It costs less than a cent on
Claude Haiku 5.5. Copy `.env.example` to `.env`, add your Anthropic API key, then:

```bash
uv run python -m harness.shakedown run experiments/shakedown-claude.toml \
    --only haiku-react-dev --limit 1
```

## Where things are

| Folder | What's in it |
|---|---|
| `claims/` | The 151 claims with their sources, and the code that reads the police reports |
| `specs/` | Works out the answer key |
| `ingest/` | Downloads the city's data and builds the database |
| `env/` | The agent: its tools, SQL checks, sandbox and model connections |
| `harness/` | Running, resuming, caching, the spending cap and scoring |
| `corpus/` | Notes on known problems in the data |
| `opencontext_eval/` | The code that tests OpenContext |
| `experiments/` | The OpenContext report, the police-figures audit and the practice-run report |
| `docs/` | Design and planning documents |

Progress and open problems are in [`STATUS.md`](STATUS.md).

## Limits

- The answer key is a first version. Six of the 8 "it depends" answers are there only because a
  number sits right at a cutoff. Two truly turn on what you count, including the example above.
  That has to improve before a score on them means much.
- Most claims are worked out under only four readings, which differ in technical details such as
  how to treat reports with no location.
- 85 offense labels were assigned by hand and still need a second look.
- It covers crime reported to police in one city, which isn't all crime.

## Data and license

Crime data comes from [Analyze Boston](https://data.boston.gov), which releases it under the
[Open Data Commons PDDL](https://opendatacommons.org/licenses/pddl/). Police figures come from the
Boston Police Department's
[weekly crime reports](https://police.boston.gov/category/crime-stats/). The code is under the
[MIT License](LICENSE).

This is an independent project. It isn't affiliated with the City of Boston or the Boston Police
Department.
