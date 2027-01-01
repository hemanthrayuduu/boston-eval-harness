# What will be run, and how it is judged

Fixed on 2026-12-26, after a trial and before any run that counts. The reasons are in the [design](../../docs/superpowers/specs/2026-12-25-opencontext-evaluation-design.md). Part C, the [tool checks](TOOL_CHECKS.md), needs no AI and is done.

## What the trial settled

Five practice questions went to every setup and three practice claims to each copy: 21 runs, $0.05. None of them count.

| Setup | Asked | Cost of each | Steps used |
|---|---|---|---|
| AI on its own | 5 questions | $0.0003 | 1 |
| City's copy | 5 questions | $0.0016 | 6 to 7 |
| City's copy | 3 claims | $0.0045 | 9 to 13 |
| Active copy | 5 questions | $0.0019 | 5 to 7 |
| Active copy | 3 claims | $0.0052 | 8 to 11 |

- **Steps:** no run used all 15, so the limit stays at 15.
- **Claims:** all 81 fit on both copies, so there is no need to drop to 40.
- **Money:** $1.95 of the $2 is left. The claims should need at most $0.98 and the questions $0.28. $0.60 is set aside for the questions before the claims start, and $0.25 for runs that must be done again.
- **Results:** with a copy, all ten answers were right. On its own, the AI said it couldn't answer, all five times.

## What will be run

| | Asked | Setups | Runs |
|---|---|---|---|
| **Part B** | 81 practice claims about crime, all with a clear answer | City's copy, active copy | 162 |
| **Part A** | 60 residents' questions | AI on its own, City's copy, active copy | 180 |

- **The AI** is Claude Haiku 5.5 at medium effort, the cheapest current Claude model.
- **What it is told** is frozen. `test_the_instructions_are_the_frozen_ones` holds the fingerprint of every text of ours that the AI sees.
- **The data** is the City's, live. Within a part, the same request always gets the same reply, so both copies see the same data.
- **If there is money left after part A,** the 60 questions are asked a second time, to see how much answers vary. The first pass stays the headline.

## What counts as right

**Part B.** The AI's verdict matches ours, worked out from the City's data the same day. A claim that is no longer clear that day, or whose answer has flipped since December, is left out for everyone. For comparison, December's runs of the same AI are scored again on the same claims.

**Part A.** Code decides, from the number or the list the AI hands in. No AI judges another.

| Kind | Right when |
|---|---|
| Count | within 1% of a fair reading; exact below 100 |
| Change | within 1 percentage point, in the right direction |
| List | the same items, no more and no fewer, and any numbers within 1% |
| Ranking | the same, in the same order; ties may swap |
| Needs care | as above, against any fair reading |
| Data can't say | it says so. These nine are always scored apart |

A question left without an answer is wrong. One whose three tries all crashed the copy is the tool's failure. If the City's site was down, the question is asked again.

## What happens to wrong answers

Each gets one cause: **the tool, the AI or the data**. Code suggests it from the saved replies. The AI assistant doing this work then reads each one, and the owner checks ten before anything is published.

If one of our own answers turns out wrong, the fix is logged and every setup is graded again. If our code changed what the AI saw, those runs are thrown away and redone for every setup.

## How sure the result will be

With 51 questions, a score is good to about 13 points either way. The two copies get the same questions and are compared one by one (an exact sign test). A gap under about 8 questions may be luck.

## Changes made after the first counted run

- **2026-12-26, before anything was graded.** The City's site answers "HTTP 500" to a few queries every time, for example any with `interval '0' day` in it, while it answers others. Our recorder called that an outage, so the question was asked again and got stuck. Now the City's error is passed on, as it would be for anyone, and the AI goes on from there. It touched one claim on the City's copy, which had no answer yet. All 162 were then run again from the saved replies.
- **2026-12-26, after part B was graded.** One of the 81 claims is now left out for everyone, December's runs included: that gunfire fell 14% in 2024. The City has two tables that measure gunfire. Crime reports marked as gunfire fell 23%, which makes the claim false, and that was our answer. The Shots Fired table fell 17%, which makes it true. So the claim never had one clear answer. All four setups had been marked wrong on it, so each loses one wrong answer. We then looked for a second City table behind each of the other 80 claims. The only one is a yearly homicide table, and it stops in 2020, before any of these claims.
- **2026-12-26, while settling the causes in part B.** Our rule says the first thing to go wrong is the cause. The City's crime files have two empty columns, and we needed a test for whether they played a part. We chose it after seeing the answers: they did if the same AI got the claim right in December using those labels, which our own tools gave it. By that test 11 of the 22 wrong answers are down to the data. Without it those 11 would be the AI's. The details are at the top of `causes.toml`.
- **2026-12-27, after part A was graded.** "How many 311 requests in each month of 2023?" was marked wrong for both copies. Both had all twelve numbers right, but called the months "2023-01 (January)" and so on, and our code didn't see that as January. Now a name may come with a code or a note in brackets. Each copy gains this one right answer, and no other answer changed. All three setups were graded again.
- **2026-12-27, a rerun that doesn't count.** After that change we ran part A again from the saved replies, expecting the same answers. Our store had put the parts of each request in alphabetical order. The City's replies then listed their columns in another order, and the AI went a different way on 7 of the 180 questions. One that had been wrong came out right: polling places, on the City's copy. So the rerun is set aside and the first run counts. The store now keeps the order. Part B's counted run was such a rerun too, and it makes no difference there: the City's copy went the same way on all 80 claims it had already answered, and the active copy went a different way on 2 of 81, right both times.
- **2026-12-27, a 41st tool check.** Part A turned up a fault our 40 checks had missed: files that have a name are listed as "None" or "Unnamed". `dataset-names-files` now looks for it. All 41 were run that day, and none of the first 40 changed.
- **2026-12-27, after a fresh AI session had checked the report against the raw runs.** No score, grade or cause changed. The test for "data" above is now worded exactly: in December our tools gave the AI a list of Part One crimes for nine of the eleven claims, and for the other two it saw the label on the City's own rows from 2015 to 2018. The report now says that December's run of the AI on its own came before each claim said what to judge, so it is not an even match. The results file also keeps what was said in the second pass, the day's right answers, and why each call failed.
- **2026-12-31, the owner's check.** The owner read ten of the 29 wrong answers, drawn at random, and agreed with the cause for nine, one of them after a second look at the City's data. They think 275 is a fair answer to the tenth, polling places. The questions page had named 275 as the easy mistake before the run, so it stays wrong, and the report gives their view. No score, grade or cause changed.

## Other AIs, added on 2026-12-29

Everything above was run with one AI, Claude Haiku 5.5. The same 60 questions now also go to free models from other companies, through OpenRouter. This is not a contest between AIs. It shows whether what we found about the two copies holds for an AI that isn't Claude. These rules were written before any of them was tried.

- **The same test.** The same questions, instructions, step limit, three setups and grading. Each AI has its own day, with that day's right answers worked out before and after. One pass each.
- **Its maker's settings.** No temperature is sent. Its own thinking is passed back to it between steps, as Claude's is.
- **Which AIs.** One can take part if it is free, can use tools, has a dated version and answers when we try it. Each of those gets the five practice questions on the City's copy. The one with the most right goes first. A tie goes to the one with fewer failed requests, because a full run needs about 850. If that is a tie too, the faster one goes first. If there is a second AI, it comes from another company.
- **Busy services.** Free models are often busy. A request that fails for that reason is sent again, and the question doesn't lose a try.
- **What is left out.** The claims are not run. Nobody reads these AIs' wrong answers one by one, so they get no causes.
- **What can't be promised.** A free service can change or stop without notice, so someone else may not get the same result. Its host may keep what it is sent, which is only our questions and the City's public data.
- **Cost.** Nothing. The code refuses any model that isn't free.

**What the practice showed, the same day.** Four models answered, and each got all five right, so failed requests decide the order:

| Model | Right | Failed requests |
|---|---|---|
| Nemotron 3.5 Super VL, by NVIDIA | 5 of 5 | 0 of 42 |
| Nemotron 3.5 Lightning, by NVIDIA | 5 of 5 | 1 of 43 |
| Nemotron 3 Ultra, by NVIDIA | 5 of 5 | 1 of 56 |
| Particle-1, by Particle AI | 5 of 5 | 14 of 55 |
| GLM 5.3, Gemma 4 31B, Intellect-4 | too busy to finish one | nearly all |

**Nemotron 3.5 Super VL goes first and Particle-1 second.** Five questions this easy show which models work here, not which is best.

We didn't keep to the rule that every model that answers gets the practice. Twelve free models can use tools, and five were left out: three small ones (LFM3 1.7B, Nemotron 3 Nano Omni, Gemma 4 26B), Toolcall, which never writes text, and Flint 1.1. OpenRouter lists Flint without the setting our test uses to make a model hand in an answer on its last step.

**After the first of them had run (2026-12-30).** Nemotron 3.5 Super VL answered all 60 questions on all three setups. One day's limit didn't cover that, so it ran on December 29 and 30, all on one commit.

- We read what it handed in for each of its nine wrong answers with a copy, which the rules above don't mention. They still get no causes.
- Two questions lost one of their three tries because a reply broke off halfway. Both were answered on the next try. From now on such a request is simply sent again.
- We had counted requests that came back "too busy" toward the 1,000 a day. OpenRouter took more after our count had reached 1,000, so it doesn't count them, and now we don't either.

**After the second had run (2026-12-31).** Particle-1 answered all 60 questions on all three setups, on December 30 and 31.

- About 4 in 10 of its requests failed, nearly all because its host was too busy. Each was sent again.
- The first model's results were committed while it ran, so its first 56 answers were replayed from the saved replies under the new commit. All 56 came out the same, with the same calls to the tool.
- We read what it handed in for each of its four wrong answers. They get no causes either.
