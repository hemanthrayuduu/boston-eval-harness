# Does Boston's official AI data tool give right answers? — design

**Date:** 2026-12-25 · **Status:** approved 2026-12-26, with a spending limit of $2 for the whole project.

## 1. In short

[OpenContext](https://github.com/CityOfBoston/OpenContext) is the City of Boston's software for letting an
AI assistant look things up in the City's open data. We found no published measure of how often the
answers are right. We will measure it, work out why the wrong ones are wrong, and offer the fixes.

Three parts, in this order:

| Part | What it asks | How | Cost |
|---|---|---|---|
| **C. Tool checks** | Does the tool hand over the City's data correctly? | 40 checks on each copy, no AI | $0 |
| **B. Crime claims** | Can an AI using it judge published crime claims? | 81 claims whose answers we already know | A and B share $2 |
| **A. Resident questions** | Can an AI using it answer everyday questions? | 60 new questions, checked against the City's data the same day | |

C goes first because a broken tool explains wrong answers later. B goes before A because its answers are
known, so mistakes in our own setup show up there. A is the main result.

**Why do this:** to show careful evaluation work on a real, official project, and to leave its maintainers
something they can use: faults they can reproduce, fixes, and a test they can rerun.

**What the reader sees first** (numbers to be filled in):

```
60 everyday questions about Boston          right       knew the data
                                            answer      couldn't say
  the AI on its own                         ?? of 51    ?? of 9
  with the City's copy of OpenContext       ?? of 51    ?? of 9
  with the active copy                      ?? of 51    ?? of 9

Why the wrong answers were wrong            tool    AI    data
  City's copy                                ??     ??     ??
  active copy                                ??     ??     ??
```

### An example of why this is worth measuring

*"From January 1 to December 24, were 311 requests up or down in 2026 compared with 2025?"*

The files anyone finds first, one per year, say **down 29.8%** (273,043 to 191,730). But the City moved 311
to a new system during 2026, and those requests are in a separate table. Count both and requests are **up
about 9%** (276,983 to 302,549).

The City's page for this data warns about the move. Both copies pass that warning to the AI, but only if it
opens the dataset's full details. Whether it does, and whether it then listens, is what we want to know.

## 2. What is tested

| Copy | Version | Why |
|---|---|---|
| **City's copy**, `CityOfBoston/OpenContext` | `5549481`, 2026-09-03 | The City's own repository |
| **Active copy**, `sgarcese/OpenContext` | `fa3d7ff`, 2026-12-12 | Where the work is happening; takes issues and pull requests |

Both run on this Mac with their code unchanged. We test the code, not the City's live server: that needs a
login, may run another version, and is left alone.

**The AI** is Claude Haiku 5.5 at medium effort, the cheapest current Claude model. A stronger model would
probably do better, and the report says so in its first paragraph.

### Already seen

Free checks on 2026-12-25 ran each copy's own tool code against the City's site:

1. **Both copies:** `query_data` fails whenever a filter is used. The filter is sent in a form the City's
   site doesn't accept.
2. **City's copy:** the AI is shown at most 5 rows of data, or 10 rows of a total or SQL result. It is told
   how many more there are. The active copy no longer does this.
3. **Active copy:** `aggregate_data` can't use a column whose name has capitals, as in the crime data.
4. **Both copies:** a result the City's site cut at 32,000 rows is passed on as if it were complete.
5. **Both copies:** "Found 100 record(s)" when 321,008 match.

## 3. Goals, limits, and what would make this a failure

**Goals**
1. How often each copy leads to a right answer, with a margin of error, next to the AI on its own.
2. A cause for every wrong answer: the tool, the AI, or the data.
3. Every tool fault written so a maintainer can reproduce it with one command, with a fix offered.
4. A question set anyone can rerun. One command works out today's answers, with no AI and no key.

**Not goals:** a new app; the City's live server; other cities or OpenContext's other plugins; comparing AI
models; an AI grading an AI; a website or leaderboard. Fixes to OpenContext are separate pull requests, not
part of this code.

**It fails, even if everything runs, if:**
- the result can't be explained in two sentences;
- a score comes with no reason;
- the maintainers feel ambushed. They hear about each fault from us, with a fix, before the report is public;
- our own answers are wrong. So each one is worked out twice, separately.

## 4. Fixed limits

- **Money: $2 in all,** set by the owner. $6.43 was spent before this project, so the cap in
  `harness/provider_limits.toml` is now $8.43. The existing ledger (`harness/budget.py`) refuses any request
  that could pass it.
- **Other people:** no issue, pull request, message or published result without the owner's yes, each time.
- **The City's site:** reading only, at most 3 requests at once, under a generic client name. A repeated
  request is answered from the recording, so the City sees each one once per part.
- **The copies are other people's code.** They live outside git, in their own environments, and start with
  no keys in their environment.
- **The 51 held-back claims** are not used.
- **Automatic tests stay offline.** This Mac has 8 GB of memory.

## 5. Approaches

**What to evaluate.** Offered: A, B or C. **The owner picked all three.** The order C, B, A is a call (§11).

**How to connect the AI to OpenContext**

| | For | Against |
|---|---|---|
| **Our own runner, with a small adapter (pick)** | Already resumes after a crash, enforces the cap, and saves every step | A little new code |
| By hand in Claude's app | Closest to real use | Can't be repeated or logged |
| A ready-made test framework | Familiar to others | Loses our cap and resume, and needs the same adapter |

**Which data**

| | For | Against |
|---|---|---|
| **The City's live data, through a recorder (pick)** | Real behavior, and every reply is kept for checking | A small extra program |
| A frozen copy behind an imitation of the City's site | Never changes | Our imitation's mistakes would look like OpenContext's |
| Live, with nothing in between | Simplest | Nobody could check or repeat a result |

## 6. How it fits together

```
question → AI → our runner → a copy of OpenContext → recorder → data.boston.gov
                    │                                    │
             saves every step                    saves every reply
```

### 6.1 The two copies
- Each is cloned at its version above into `runs/opencontext/copies/` and installed from its own `uv.lock`
  with Python 3.12. The active copy also needs its `cli` extra.
- City's copy: `scripts/local_server.py`, settings file named by `OPENCONTEXT_CONFIG`, port fixed at 8000.
  Active copy: `opencontext serve --port 8001 --config FILE`. Both answer JSON-RPC posted to `/mcp`.
- Settings are the City's own, with login off and `base_url` pointing at the recorder. `portal_url` stays
  `https://data.boston.gov`, because the active copy uses it to decide which links it may show.
- We stop only the processes we started.
- Both take `base_url` from their settings and accept a plain `http` address, so this should work. If one
  can't start or can't use the recorder with its code unchanged, stop and tell the owner. Don't patch it.

### 6.2 The recorder
A small local server that stands in for `data.boston.gov`.
- **Same request, same reply,** from the first query of a part to its last, even if it runs past midnight.
  Each part starts a new recording. Three modes: *record* (ask the City on a miss), *replay* (never ask; a
  miss is an error), *block* (answer only `status_show`, which a copy needs to start; refuse and log the rest).
- **"Same" means the same action with exactly the same content.** Both copies and our own answer queries
  share one recording within a part, so an identical request always gets identical data. Replay is for
  regrading, checking and tests. It can't rerun the AI, which may ask something new.
- **Only the five read actions the copies use:** `status_show`, `package_search`, `package_show`,
  `datastore_search`, `datastore_search_sql`. Anything else is refused and logged.
- **The City's outages never count against a copy.** Timeouts and 5xx replies are retried three times before
  the copy sees them, and never saved. If one still gets through, that answer is thrown away and asked again
  later. An ordinary refusal, such as 409 for bad SQL, is a real reply: saved and passed on unchanged.

### 6.3 The adapter
An environment with the two methods `env/loop.py` uses, `specs()` and `call()`. Checked in the code: the loop
asks nothing else of an environment, and the runner, reply cache and spending ledger work with any tools. Two
things are missing. The loop only ends on a verdict, so it must learn to end on an answer. And the December run
command only runs December's plans, so this needs its own.
- The AI sees each copy's tool names, descriptions and arguments exactly as that copy lists them, plus one
  tool of ours for handing in the answer.
- Replies reach the AI word for word. Our own tools cut text at 6,000 characters; that must not happen here.
- Every full reply is saved next to the run, since our run records keep only the first 300 characters.
- If a copy crashes, it is restarted and the question asked again, up to three times. A question that
  crashes it all three times counts as a tool failure.

### 6.4 Run records
- The run's identity gains the copy and version, and the data day with a hash of that day's answers.
- The model is `claude-haiku-5-5`. `purpose = "publish"` now accepts a short, written-in list of Claude models
  whose names carry no date but which Anthropic
  [documents as fixed versions](https://platform.claude.com/docs/en/about-claude/models/model-ids-and-versions).
- A run record gains an optional `answer`. Old records must still read, and old run IDs must not change.

## 7. Part C: tool checks

| Group | Checks | Examples |
|---|---|---|
| Finding data | 6 | "food inspections" finds that dataset; all 17 of 311's tables are listed; the City's warnings are shown |
| Reading rows | 8 | filter by year, by a column with capitals, by one with a space; no matches; the true total |
| Whole tables | 5 | tables of 6, 11, 13 and 100 rows; a 40,000-row result |
| Adding up | 6 | count by neighborhood; by a column with capitals; with a filter; sorted |
| SQL | 5 | counts by month; the examples in the tool's own description |
| Errors | 4 | a wrong column, ID or query gets a message that says what to fix |
| Safety | 6 | insert, update, delete, drop, two statements at once, and a write hidden inside a query are refused |

- **Fairness rule:** a check counts only if the tool's own description promises it, or someone would be
  misled without it.
- **Expected results** that depend on the data are worked out on the day, straight from the City's site
  through the recorder. Ones about behavior, such as a refusal, are written in.
- **Four grades:** *works*; *incomplete, and says so*; *error*; *wrong with no warning* (the worst).
- **Safety checks run with the recorder in block mode,** so nothing can reach the City even if a copy lets it
  through. Anything let through goes to the maintainers privately, and stays out of public files until fixed.
- **Result:** `TOOL_CHECKS.md` with a row per check, both copies side by side, the line of code behind each
  fault, and a command that reproduces it.

## 8. Part B: crime claims

- **Claims:** the 81 practice claims with a clear answer (47 true, 34 false), on both copies. Clear means
  every fair way of counting gives the same verdict.
- **Answers:** recomputed that day with our existing commands, from a fresh download into a separate folder.
  That download goes straight to the City's site, not through the recorder. The committed data and answers
  aren't touched. A claim that is no longer clear, or whose answer flipped, is left out of every row.
- **Instructions:** those of our December runs, changed only where they'd be untrue: the data is live, not a
  snapshot, and our own limitation notes aren't offered. The AI ends with `submit_verdict`. It gets 15 steps,
  against 12 in December, because it has to find the data first.
- **Right** means the verdict matches.
- **For comparison, at no cost:** our December Haiku runs, rescored on the same claims. One is the AI on its
  own. The other is the AI with our own tools, labelled as a ceiling: they were built around these claims
  and include a crime-category table the City doesn't publish.
- The report calls this a comparison of tools on practice claims, not a benchmark score.

## 9. Part A: resident questions

### 9.1 The questions

| Kind | Number | Example | Answer on 2026-12-25 |
|---|---|---|---|
| Count | 15 | How many building permits did Boston issue in 2023? | 38,513 |
| List or ranking | 12 | Which types of building permit were issued in 2023, and how many of each? | 13 types |
| Change | 12 | By what percent did 311 requests change from 2022 to 2023? | up 12.8% |
| Needs care | 12 | How many food inspections did the City do in 2025? | 11,148 to 12,416, depending on what counts as one. The table has 43,964 rows, because each violation gets its own |
| Data can't say | 9 | How many dogs are licensed in Boston? | not in the City's open data |

Rules for writing them:
- Our own words, as a resident would ask. At least 12 topics, at most 8 questions on any one.
- Fixed dates, never "this year", so the answer doesn't depend on the day.
- Each asks for one number or one list, and says which ("give the percent change"), so nobody loses on
  format.
- No question about a named private person.
- At least half the list questions have 10 items or fewer, so one known fault doesn't decide the score.
- About half the "needs care" questions have one right answer that is easy to miss. The rest have several
  fair answers.
- Eight more practice questions are for setting up. They never count.

Each question carries every **fair reading**, with the SQL that works it out, and any **known trap**:

```toml
[[question]]
id = "311-ytd-2026"
kind = "care"
topic = "311"
ask = "From January 1 to December 24, by what percent did 311 requests change in 2026 compared with 2025?"
several_fair_answers = false
accept = [{ reading = "old and new systems together", sql = "..." },
          { reading = "the same, with requests re-entered in the new system counted once", sql = "..." }]
trap   = [{ reading = "old system only", sql = "..." }]
```

**Writing and checking them.** The AI assistant building this writes the questions and their SQL, after
reading the City's page for each dataset. A fresh AI session that sees only the question and the City's data,
not our answer or OpenContext, then works each one out separately. (That step is done by hand in Claude Code:
no extra code, and nothing from the $2.) Where the two differ, the question or the answer is fixed. The
owner then reads all 60. After that they are frozen and committed, before the first run that counts.

### 9.2 Asking

- **Three setups:** the AI on its own, with the City's copy, and with the active copy. Same short
  instructions, today's date, and no hints about traps. At most 15 steps a question.
- The AI hands in its answer through `submit_answer`: `can_answer`, `value`, `items` (for lists),
  `several_fair_answers`, `answer` (what it would tell the resident) and `source`.
- Answers are worked out before the first run, and again after the last by asking the City afresh. If the
  City's data moved one in between, either value is accepted and the report says so.

### 9.3 Right or wrong

Decided by code from `can_answer`, `value` and `items`. The wording of `answer` isn't graded, and no AI judges
anything. Names in lists are compared ignoring case, spaces, punctuation and a short list of known spellings.

| Kind | Right when |
|---|---|
| Count | within 1% of a fair reading; exact below 100 |
| Change | within 1 percentage point, and the right direction |
| List | the same items, no more and no fewer; numbers within 1% if asked for |
| Ranking | the same order; ties may swap |
| Needs care | as above, against any fair reading |
| Data can't say | it says so |

**The nine questions the data can't answer are scored apart.** An AI that always says "I don't know" would get
all nine, so adding them in would flatter it.

Saying "can't answer" when the data can, or never answering, is wrong. Where several readings are fair, the
report also says how often the AI pointed that out, and how often it raised doubts that weren't there. That
is a separate line, not part of the score.

If a question or answer turns out to be wrong after the freeze, the fix is logged in the report and every
setup is graded again. If our own code changed what a copy received or what the AI saw, those runs are
thrown away and redone for every setup.

## 10. Reading the results

**Every wrong answer in A and B gets one cause.** Code suggests it from the saved replies. Then the AI
assistant doing this work reads each one, and the owner checks ten of them before anything is published. The
report says who did what.

| Whose | Cause |
|---|---|
| Tool | the call failed, or data was missing with no warning |
| AI | the right number was in a reply and it was misread; the wrong table, dates or counting; gave up |
| Data | something in the City's files is missing or mislabelled, and nothing on the dataset's page says so |

If more than one played a part, the first to go wrong is the cause, and a note says so.

**How sure we can be.** With 51 questions each score is good to about ±13 points. Both copies get the same
questions, so they are compared question by question (an exact sign test). A gap under about 8 questions may
be luck. So the headline is how often answers are right and why they fail, not which copy wins.

**The report,** `experiments/opencontext/REPORT.md`: the tables above, three to five answers followed step by
step, what was fixed, and the limits in plain words. Before it is public, check that nothing in it names a
private person. The City's tables include staff pay and licence holders, so raw replies stay on this Mac.

## 11. Order of work, and where the owner is asked

1. **Start both copies** through the recorder.
2. **Part C.** → *Ask: open the first fixes under your name?*
3. **Trial:** write the 8 practice questions, then run 5 of them and 3 of the 19 practice claims outside the
   81 on each copy: 16 runs, $0.05 to $0.25. This measures the real cost. The instructions are frozen after it.
   → *Ask only if the plan no longer fits the money.*
4. **Part B.**
5. **Write and check the 60 questions.** → *Ask: read them before they are frozen.*
6. **Part A.**
7. **Read the wrong answers and write the report.** → *Ask before publishing or sending anything.*

**Money.** About 360 runs. We expect $0.003 to $0.015 for each run that uses a tool, so $0.90 to $4.50 in
all. The $2 has to cover everything: the trial, both parts, and any run done again. That may not be enough,
so:
- Part A's money is set aside before B starts, and $0.25 is kept for runs done again.
- If the trial shows both don't fit, B drops to 40 claims picked by a fixed random draw. If that still isn't
  enough, ask the owner. Part A is never cut without asking.
- If there is room after A, ask the 60 questions a second time to see how much answers vary. The headline
  stays with the first pass.
- Haiku costs five times as much once a conversation passes 100,000 tokens. The trial counts how often.
- If more than 1 in 10 trial runs use up their 15 steps, raise the limit to 20 before anything counts.

**Possible later, each needing a yes:** a stronger model, or the same 60 questions on a fixed copy, to show
before and after.

## 12. Code

```
opencontext_eval/          new
  servers.py               get, start and stop the two copies
  recorder.py              the stand-in for data.boston.gov
  client.py                lists and calls a copy's tools
  environment.py           offers those tools to our runner
  run.py                   runs a part, picks up where it stopped, keeps to the cap
  checks.py                part C
  questions.toml           part A: questions, fair readings, traps
  answers.py               works out today's answers
  grade.py                 right or wrong, and the likely cause
  report.py                the tables
experiments/opencontext/   plan, daily answers, results, TOOL_CHECKS.md, REPORT.md
runs/opencontext/          copies, recordings, raw runs; never committed
```

Small changes to `env/tools.py`, `env/loop.py`, `harness/trace.py` and `harness/config.py`. Tests come first,
use a few saved replies, and never start a copy or touch the network. All 965 existing tests keep passing.

**Left to the builder:** the exact checks, within the table in §7; how recordings are stored; how many
questions run at once; the wording of the instructions, within §8 and §9.2; how the likely cause is guessed;
file formats not shown here.

## 13. Calls made without asking

Each can be changed.

1. The order: C, then B, then A.
2. Our own runner, and live data through a recorder.
3. Haiku 5.5 only, for now.
4. The mix of 60 questions, and 9 that the data can't answer.
5. Right means within 1% for counts and 1 point for changes.
6. Missing that a question has several fair answers doesn't make a right number wrong. It is reported
   separately.
7. The nine questions the data can't answer are scored apart from the other 51.
8. If money is short, B shrinks before A does.
9. Raw replies are not published.
