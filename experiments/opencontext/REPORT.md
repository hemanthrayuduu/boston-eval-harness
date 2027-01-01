# How well does Boston's OpenContext help an AI answer residents' questions?

[OpenContext](https://github.com/CityOfBoston/OpenContext) is the City of Boston's tool that lets AI assistants search and query its open data. We gave a small AI 60 questions a resident might ask, with the tool and without it. **With it, the AI got about 9 in 10 right. Without it, almost none.**

<!-- table:scores -->
|  | Right | Likely range | Gave a wrong answer | Gave no answer | Said so when the data can't answer |
| --- | --- | --- | --- | --- | --- |
| AI on its own | 1 of 51 (2%) | 0% to 10% | 5 | 45 | 7 of 9 |
| **AI with the City's copy** | 46 of 51 (90%) | 79% to 96% | 3 | 2 | 9 of 9 |
| **AI with the active copy** | 49 of 51 (96%) | 87% to 99% | 1 | 1 | 9 of 9 |
<!-- /table -->

On its own, the AI was told that it had no access to data and should answer from what it knows. It couldn't search the web either. It mostly said it couldn't answer, which was honest.

The AI is Claude Haiku 5.5, the cheapest current Claude model, so a stronger one may do better. The runs were made on December 26 and 27, 2026, and cost $1.44. Two free AIs from other companies [came out about the same](#does-it-hold-for-other-ais).

There are two copies of the tool: the City's own, last changed in September 2026, and [`sgarcese/OpenContext`](https://github.com/sgarcese/OpenContext), which is still being worked on. We call that one the active copy. The gap between them here is small enough to be luck.

Nine of the 60 questions can't be answered from the City's data, and the right answer is to say so. They are always counted apart.

## What goes wrong, and what would fix it

1. **Files that have a name are listed as "None".** This is behind 4 of the 5 wrong answers with the City's copy. For 394 of its 1,282 files, the City keeps the name in a second field, and the tool reads only the first. Fifteen years of City pay then look the same, and the AI has to guess which is which.

   In 10 of the 51 questions, the file it needed had no name: the City's copy got 6 of those right, and 40 of the other 41. The active copy has the same fault (it says "Unnamed"), but it also shows each file's link, which often has the year in it. It got all 10 right. When everything was asked a second time, the City's copy got 7 of those 10, one of them by luck: it used the 2025 file for 2024, and the two counts are almost the same. [Two other AIs](#does-it-hold-for-other-ais) missed some of the same files.

   **Fix:** a few lines of code. We [sent them to the active copy](https://github.com/sgarcese/OpenContext/pull/67) on December 29. We haven't run the AI with them yet.
2. **Two columns in the City's crime files are empty.** They say what kind of crime each report is. They are filled in for 2015 to 2018 and empty since, and the dataset's page doesn't say so. By our reading, this is behind 11 of the 22 wrong answers in our [test on crime claims](#claims-about-crime). That section says how we decided.

   **Fix:** fill them in, or say on the page that they stop. This one is for the City's data team, not the tool.
3. **The AI mixes two long IDs into one.** It then hears "not found" and gives up. This is behind 5 wrong answers, all with the active copy.

   **Possible fix:** show only the file name at the end of each link. The full links put the file's ID and the dataset's side by side, which may be how they get mixed. We haven't tested that.
4. **Some calls fail every time, and the AI gets round it.** In both copies, `query_data` fails whenever it is given a filter, for example. About 1 call in 6 failed, but no wrong answer came down to a fault of the tool that gave an error. The AI read the message and tried another way, usually its own SQL.

   **Fix:** also a few lines each. The one for filters is [sent too](https://github.com/sgarcese/OpenContext/pull/69). These should save steps and money more than answers.

So the faults to fix first are the ones that leave something out without saying so. The AI usually got round an error. It often couldn't get round a fact it was never given.

We also checked the tool by itself, with no AI. Those 41 checks show ten faults. [They are all listed](TOOL_CHECKS.md), each with the line of code, a fix, and a command that shows it.

## Every wrong answer

These are all seven wrong answers to the residents' questions, with either copy.

<!-- table:wrong -->
| Question | Copy | What the AI did | Why |
| --- | --- | --- | --- |
| How many single-family homes were on the City of Boston's property tax rolls for fiscal year 2024? | City's | said it can't be answered, and it can | 21 of the 23 yearly property files were listed as "None". The AI counted the right one (30,439), but couldn't tell its year, and said so. |
| How many income-restricted homes were there in Boston in 2022, according to the City's inventory? | City's | gave 54,247, and it is 57,552 | The four yearly files were listed as "None". The AI counted the 2022 one right (57,552), took the 2018 one for it (54,247), and said it was guessing. |
| By what percent did the average assessed value of a single-family home in Boston change from fiscal year 2025 to fiscal year 2026? | City's | said it can't be answered, and it can | 21 of the 23 yearly property files were listed as "None". The AI couldn't tell which were 2025 and 2026, and said so. |
| By what percent did the total amount the City of Boston paid its employees change from 2023 to 2024? | City's | gave -5.0%, the wrong direction: it is +12.9% | The 15 yearly pay files were listed as "None". The AI added up the right two, then took 2013 and 2012 for 2023 and 2024, and said it was guessing. |
| How many polling places did Boston have in 2022? | City's | gave 275, and it is 167 | Found 166 different addresses and answered 275, one for each voting precinct. Its explanation gives both numbers. Anything from 164 to 169 was accepted, depending on how two places are told apart. |
| How many polling places did Boston have in 2022? | active | gave 275, and it is 167 | Found 166 different addresses and answered 275, one for each voting precinct. Its explanation gives both numbers. Anything from 164 to 169 was accepted, depending on how two places are told apart. |
| How many homicides were there in Boston in 2023? | active | said it can't be answered, and it can | Miscopied the table's ID, mixing it with the dataset's, was told "not found", and said the data couldn't be reached. The right ID was in the reply it copied from. |
<!-- /table -->

In all seven, the AI's own words held a warning. It said it couldn't tell, said it was guessing, or gave the right number next to the wrong one.

## Five answers, step by step

### Right: 311 requests in 2026, with both copies

> From January 1 to December 24, by what percent did the number of 311 requests in Boston change in 2026 compared with 2025?

The City is moving 311 to a new system, whose requests go into a table of their own. Anyone who counts only the usual yearly files sees a drop of 29.8% that never happened. The dataset's page has a notice about it. Both copies pass that notice on, and both times the AI added the two systems together:

| Requests | 2025 | 2026 |
|---|---|---|
| Old system | 273,043 | 191,730 |
| New system | 3,940 | 110,817 |
| Together | 276,983 | 302,547 |

It answered +9.2%, which is right. With the City's copy it added: "The legacy dataset alone would show a misleading drop of about 29.8%."

### Wrong: City pay, with the City's copy

> By what percent did the total amount the City of Boston paid its employees change from 2023 to 2024?

1. The AI found the right dataset. The tool listed all 16 of its files as `None (CSV)`.
2. It added up four of them. Two were the right ones: $2.14 billion for 2023 and $2.42 billion for 2024.
3. Nothing told it which years those were. So it went on to older files, took 2013 for 2023 and 2012 for 2024, and answered -5.0%. The right answer is +12.9%.

It did say that the files "are unlabeled, so I matched years by resource order and column naming". With the active copy, which shows the links, it answered +12.9%.

### Wrong: polling places, with both copies

> How many polling places did Boston have in 2022?

The table has 275 rows, one for each voting precinct, and many precincts vote in the same building. The AI found both numbers, 275 rows and 166 addresses, and handed in 275. Its explanation gives both, so a careful reader would still learn the right one. We mark the number it hands in.

The owner of this repository thinks 275 is a fair answer too, because the City's own file lists 275 polling locations. It still counts as wrong here, because [the questions page](QUESTIONS.md) had named it as the easy mistake before the run. If it counted as right, each copy would have one more right: 47 and 50 of 51.

### Wrong: homicides, with the active copy

> How many homicides were there in Boston in 2023?

The AI found the right table, then copied its ID wrong. It started with the table's and ended with the dataset's:

```text
the table's:   b973d8cb-eeb2-4e7e-99da-c92938efc9c0
the dataset's: 6220d948-eae2-4e4b-8723-2dc8e67722a3
the AI wrote:  b973d8cb-eeb2-4e4b-8723-2dc8e67722a3
```

The tool said "not found". The AI tried the same ID twice more, then told the resident that the data "is not available through the portal's query tools". It is. The same slip happened in 8 of the 80 crime claims with this copy, and the AI recovered in 4 of them. It never happened with the City's copy.

### Wrong: a claim about crime, with both copies

> [Boston police](https://police.boston.gov/2024/06/25/crime-statistics-january-1-2024-june-23-2024-vs-2023/) reported 7,131 "Part One" crimes for January 1 to June 23, 2024, against 7,161 a year before, and put the change at 0%.

"Part One" is the police's name for the most serious crimes. A column in the City's crime files marks them, and it is empty. The AI picked those crimes by name instead, and found a 2.8% rise, as we do. By the City's data today, then, the claim doesn't hold. (Counts are revised after a weekly report comes out, so this is no mark against the police.) But all incidents together had fallen 0.4%, and the AI couldn't be sure it had picked the right crimes, so it wouldn't decide. That is careful, and it counts as wrong. On December 24, our own tools told the same AI which crimes are Part One, and it got this claim right.

## Kinds of question

<!-- table:kinds -->
| Right | AI on its own | AI with the City's copy | AI with the active copy |
| --- | --- | --- | --- |
| Counts (15) | 1 | 13 | 15 |
| Lists (12) | 0 | 12 | 12 |
| Changes (12) | 0 | 10 | 12 |
| Need care (12) | 0 | 11 | 10 |
| **All 51** | **1** | **46** | **49** |
| The data can't say (9) | 7 | 9 | 9 |
<!-- /table -->

The 12 that need care have a catch. Six have one right answer that is easy to miss. The other six have several fair answers, and the AI should say so. It did that more often when it should, but also for about 1 in 5 questions with only one fair answer:

<!-- table:noticed -->
| Said there are several fair answers | When there are | When there is one |
| --- | --- | --- |
| AI on its own | 2 of 6 | 3 of 45 |
| **AI with the City's copy** | 6 of 6 | 9 of 45 |
| **AI with the active copy** | 4 of 6 | 8 of 45 |
<!-- /table -->

## Claims about crime

We also gave both copies 80 claims about Boston crime, from police reports and news stories, and asked whether each one holds up. They are the practice claims of our [earlier benchmark](../../README.md), so this compares tools. It is not a benchmark score. The first and last rows are from December 24, when the same AI did these claims while we were building tools of our own for them.

<!-- table:claims -->
|  | Right | Likely range | Said the opposite | Gave no clear verdict | Cost of each |
| --- | --- | --- | --- | --- | --- |
| AI on its own, December 24 | 6 of 80 (8%) | 3% to 15% | 10 | 64 | $0.0005 |
| **AI with the City's copy** | 73 of 80 (91%) | 83% to 96% | 2 | 5 | $0.0041 |
| **AI with the active copy** | 65 of 80 (81%) | 71% to 88% | 0 | 15 | $0.0046 |
| AI with our own tools, December 24 | 75 of 80 (94%) | 86% to 97% | 1 | 4 | $0.0031 |
<!-- /table -->

With the City's copy, the AI did about as well as with our own tools. With the active copy it did somewhat worse: it mixed up IDs, and left more claims undecided. Saying that every claim holds up would get 47 of the 80 right.

**The December 24 rows are not an even match.** The AI on its own was asked before we added a line to each claim that says what to judge. With our own tools, [that line and other fixes](../SHAKEDOWN.md#10-follow-up-after-the-fixes-2026-12-24) took it from 44 right to 72 and then 75, the run shown here. So the 6 might be higher too. The AI also had up to 15 steps with a copy, 12 with our tools, and one on its own.

**A note on the blame.** Eleven of these 22 wrong answers are put down to the City's data, because of the empty columns. Our test for that: the same AI got the claim right on December 24, when it could see those labels. For nine of them, our tools gave it a list of the "Part One" crimes. For the other two, it saw the label on the City's own rows from 2015 to 2018, which the copies can reach too. We chose this test after seeing the answers. Without it, those 11 would count as the AI's.

In the tables from here on, part A is the residents' questions and part B is these claims.

<!-- table:causes -->
| Whose | What went wrong | Part A, City's copy | Part A, active copy | Part B, City's copy | Part B, active copy |
| --- | --- | --- | --- | --- | --- |
| The tool | a call failed | 0 | 0 | 0 | 0 |
| The tool | rows were left out | 0 | 0 | 0 | 0 |
| The tool | something was wrong or missing, with no warning | 4 | 0 | 0 | 0 |
| The AI | had the right numbers and still got it wrong | 1 | 1 | 1 | 4 |
| The AI | wrong table, dates or counting | 0 | 0 | 2 | 0 |
| The AI | gave up | 0 | 1 | 0 | 4 |
| The City's data | missing or mislabelled in the City's files | 0 | 0 | 4 | 7 |
|  | **All** | **5** | **2** | **7** | **15** |
<!-- /table -->

## When a call fails

<!-- table:failed -->
|  | Calls to the tool | Failed | Right, when a call failed | Right, when none did |
| --- | --- | --- | --- | --- |
| Part A, City's copy | 429 | 62 (14%) | 17 of 21 | 29 of 30 |
| Part A, active copy | 350 | 41 (12%) | 23 of 25 | 26 of 26 |
| Part B, City's copy | 955 | 179 (19%) | 60 of 67 | 13 of 13 |
| Part B, active copy | 850 | 142 (17%) | 43 of 57 | 22 of 23 |
<!-- /table -->

Four reasons cover about three quarters of the 424 failed calls:

- **107: a column name in capitals,** which `aggregate_data` can't handle ([fault 3](TOOL_CHECKS.md#3-columns-with-capitals-cant-be-counted-by)).
- **97: an SQL word the City's site refuses:** `FILTER`, `EXTRACT`, `NULLIF` or `COALESCE`. One line in the tool's description might save these.
- **81: an ID that isn't there.** With the City's copy, mostly the dataset's ID where the file's belongs. With the active copy, always the mix shown above.
- **37: a filter** in `query_data` ([fault 1](TOOL_CHECKS.md#1-query_data-fails-whenever-it-is-given-a-filter)).

Runs with a failed call did end wrong more often: 27 of 170, against 2 of 92. Harder questions fail more calls, so this doesn't show that the errors were to blame. We read every wrong run, and found none where an error caused by the tool was the reason.

## How sure is this?

- **The likely range** in the tables is where the score would probably land with other questions like these (a 95% interval). With 51 questions that is up to about 13 points either way.
- **Between the two copies,** a gap under about 8 questions may be luck:

<!-- table:compared -->
| Same items, side by side | Both right | Only the City's copy | Only the active copy | Neither | How often luck alone gives a gap this big |
| --- | --- | --- | --- | --- | --- |
| Part A, 51 questions | 45 | 1 | 4 | 1 | 38% |
| Part B, 80 claims | 63 | 10 | 2 | 5 | 3.9% |
<!-- /table -->

  In part B, 58 of the 80 claims come from just four police reports, so they are less independent than 80 separate questions. The gap still holds when whole reports are redrawn at random instead of single claims.
- **Asked a second time,** 49 of the 51 ended the same way with each copy. The first pass is the one that counts, as decided beforehand:

<!-- table:again -->
|  | Right the first time | Right the second time | Same outcome |
| --- | --- | --- | --- |
| AI on its own | 1 | 1 | 51 of 51 |
| **AI with the City's copy** | 46 | 48 | 49 of 51 |
| **AI with the active copy** | 49 | 51 | 49 of 51 |
<!-- /table -->

  On the nine that the data can't answer, the AI on its own said so for 6 the second time. With either copy it was all nine again.
- **The City's data changes daily.** We worked out the right answers before the first run and again after the last, about a quarter of an hour later. None had changed, and they were the same the day before.

## Does it hold for other AIs?

Yes, for the two we tried. Between December 29 and 31 we gave the same 60 questions to two free models from other companies: Nemotron 3.5 Super VL, by NVIDIA, and Particle-1, by Particle AI. They got the same instructions, and the same code marked their answers. [The plan](PLAN.md#other-ais-added-on-2026-12-29) says how we picked them.

<!-- table:others -->
| AI | On its own | With the City's copy | With the active copy | File has no name: City's copy | File has no name: active copy | Said so when the data can't answer |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Haiku 5.5 | 1 of 51 | 46 of 51 | 49 of 51 | 6 of 10 | 10 of 10 | 7, 9 and 9 of 9 |
| Nemotron 3.5 Super VL, by NVIDIA | 0 of 51 | 44 of 51 | 49 of 51 | 7 of 10 | 10 of 10 | 9, 9 and 9 of 9 |
| Particle-1, by Particle AI | 3 of 51 | 48 of 51 | 50 of 51 | 8 of 10 | 10 of 10 | 6, 9 and 9 of 9 |
<!-- /table -->

- **The tool makes the same difference.** With it, each AI got 44 to 50 of the 51 right. Without it, 0 to 3.
- **Files with no name trip up all three.** In 10 of the questions, the file has no name. With the City's copy, the three AIs got 6, 7 and 8 of those right. With the active copy, which also shows each file's link, they all got all ten. Nemotron wrote why it gave up on two of them: "the yearly downloadable files are unnamed" about homes, and "I could not map specific resources to 2023 and 2024" about City pay.
- **They go wrong in the same places.** All 4 of Particle-1's wrong answers with a copy, and 5 of Nemotron's 9, are ones Claude got wrong too. Two questions beat all three AIs with the City's copy: City pay, where the files have no names, and polling places, where they counted voting precincts instead.
- **The active copy came out ahead each time,** by 3, 5 and 2 questions. That can still be luck. Taking the three AIs together, it did better on 7 questions and worse on 2, and chance alone gives a gap this big 18% of the time.
- **With the tool, the guessing stops.** On its own, Particle-1 gave 22 wrong answers, where Claude gave 5 and Nemotron 3. With either copy, no AI gave more than 3, and all three said so every time the data can't answer.

We read what the two new AIs handed in for each wrong answer, but not every step they took, so these answers have no causes. Each took two days, because free models are limited to 1,000 requests a day and are often busy. The right answers to 2 questions moved slightly in that time, because the City's data changes daily. Either value counted as right.

## How it was done

- **Right answers come from code,** run on the City's live data that same day. No AI marks another. The day before, three fresh AI sessions, 20 questions each, had worked the answers out again without seeing ours, and 59 came out the same. [The questions page](QUESTIONS.md) says what happened with the other one. We then reworded five that could be read in two ways.
- **Both copies saw the same data.** Every reply from the City's site was recorded, and the same request always got the same reply.
- **The rules were fixed first:** the questions, what the AI is told, and what counts as right. [The plan](PLAN.md) lists every change made after that, and why.
- **Who did what.** An AI assistant, Claude, wrote the questions, the code and this report, and read each wrong answer to find its cause. A fresh AI session then checked this page against the raw runs, and we corrected what it found. The owner of this repository chose the project, set the budget, and approved the design and the 60 questions. The owner also checked ten of the 29 wrong answers, drawn at random, and agreed with the cause we gave for nine, one of them after a second look at the City's data. The tenth is [polling places](#wrong-polling-places-with-both-copies).

The main changes on the way:

- An answer that called January "2023-01 (January)" was marked wrong. It is now right. Each copy gained one answer.
- One of the 81 crime claims was dropped for everyone, because two of the City's own tables disagree about it. We noticed because all four setups had it wrong.
- A rerun of the 60 questions was set aside, because our own code had changed what the AI saw. The first run counts. The run of the crime claims that counts had the same flaw. We kept it, because the run before it gives the same scores, 73 and 65.
- Our first 40 tool checks missed the "None" fault. The residents' questions found it, so there are now 41.

## Limits

- **Three AIs, one setting each.** Others may do better, or go wrong in other ways. The causes on this page come from Claude's runs only. The assistant that built the test is a Claude model too, which is one more reason to let code do the marking.
- **The questions are ours,** not taken from residents. We chose ones the City's data can answer, plus nine it can't. "9 in 10" is about questions like these, not about anything someone may ask. Of the 12 that ask for a list, 9 have ten items or fewer. The City's copy shows only ten rows at a time, and we didn't want that alone to decide the score.
- **We check against the City's data,** not against the world. Where the City's table is wrong, so is our answer.
- **Only the number or the list is marked.** Other things the AI says can be wrong. One right answer about 127 people shot in 2024 added that they were shot in "107 separate incidents". It was 102.
- **The crime claims** were asked once. Our own tools were built on these same claims, so they had a head start.
- **We ran both copies on our own computer,** from their public code. We didn't test the City's own server.

## What it cost

<!-- table:money -->
|  | Cost of a question | Steps | Cost of a claim | Steps |
| --- | --- | --- | --- | --- |
| AI on its own | $0.0004 | 1.0 |  |  |
| **AI with the City's copy** | $0.0025 | 6.9 | $0.0041 | 9.2 |
| **AI with the active copy** | $0.0029 | 6.3 | $0.0046 | 8.2 |

In all $1.44: $0.05 for the trial, $0.71 for part B and $0.68 for part A, asked twice.
<!-- /table -->

## Run it again

After the [setup in the README](../../README.md#try-it):

```bash
uv run python -m opencontext_eval.servers install     # both copies, at the versions tested
uv run python -m opencontext_eval.checks              # the 41 tool checks: no AI, no key, no cost
uv run python -m opencontext_eval.answers questions   # today's right answers: no AI, no key, no cost
uv run python -m opencontext_eval.run questions       # the 60 questions: about $0.35, with an Anthropic key in .env
uv run python -m opencontext_eval.report score        # how your run did
```

To ask a free model instead, add `--model` and its ID at OpenRouter to the last two, for example `--model nvidia/nemotron-3.5-super-vl:free`. That costs nothing and takes about 1,200 requests. OpenRouter [allows 50 a day](https://openrouter.ai/docs/api-reference/limits), or 1,000 once you have bought $10 of credit.

These write only to `runs/`, which is not in git. To check this page against the results kept here, run `uv run python -m opencontext_eval.report --check`.

Every answer the AI handed in, both times, is in [`results.json`](results.json) with the right ones, and every cause in [`causes.toml`](causes.toml). The tool's full replies are not published, because some of the City's tables name private people.
