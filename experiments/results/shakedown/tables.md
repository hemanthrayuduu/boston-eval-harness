# Shakedown tables

_Harness diagnostics from unpinned and small models. They are not results, and there are deliberately no accuracy tables here._

## Runs

| run | provider / model | scorable | attempts | cache hit rate | requests sent | tokens in / out | cost | duplicate fetches |
|---|---|---|---|---|---|---|---|---|
| haiku-k3-subset20 r0 125a31bf@4952477 | anthropic / claude-haiku-5-5 | 20 | none | 0.00 | 131 | 746,847 / 70,842 | $0.0622 | 0 |
| haiku-k3-subset20 r2 4e8d160b@4952477 | anthropic / claude-haiku-5-5 | 20 | none | 0.00 | 130 | 762,531 / 70,444 | $0.0569 | 0 |
| haiku-k3-subset20 r1 fe8c59ae@4952477 | anthropic / claude-haiku-5-5 | 20 | none | 0.00 | 130 | 743,468 / 71,386 | $0.0572 | 0 |
| haiku-no-limitations-subset20 r0 885d6ea0@3d70085 | anthropic / claude-haiku-5-5 | 20 | none | 0.00 | 132 | 727,488 / 67,247 | $0.0590 | 0 |
| haiku-react-dev r0 24683a03@fe768e3 | anthropic / claude-haiku-5-5 | 100 | none | 0.96 | 23 | 123,089 / 11,869 | $0.0108 | 0 |
| haiku-single-shot-dev r0 7c717c7b@f224e58 | anthropic / claude-haiku-5-5 | 100 | none | 0.00 | 101 | 121,464 / 65,438 | $0.0478 | 0 |
| opus-forced-turn r0 4ba80396@bbacdb6 | anthropic / claude-opus-5-6 | 1 | none | 0.00 | 2 | 4,713 / 860 | $0.0324 | 0 |
| opus-react-slice10 r0 639d6e5a@4952477 | anthropic / claude-opus-5-6 | 10 | none | 0.00 | 39 | 190,843 / 15,309 | $0.7484 | 0 |
| sonnet-forced-turn r0 60152b9a@bbacdb6 | anthropic / claude-sonnet-5-6 | 1 | none | 0.00 | 3 | 11,697 / 978 | $0.0280 | 0 |
| sonnet-react-dev r0 47905509@8920567 | anthropic / claude-sonnet-5-6 | 100 | none | 0.28 | 310 | 1,600,811 / 142,797 | $2.9682 | 0 |
| sonnet-react-slice10 r0 fc04f4ef@4952477 | anthropic / claude-sonnet-5-6 | 10 | none | 0.00 | 48 | 261,649 / 22,743 | $0.4553 | 0 |

## Error classes

| provider | where | class | count |
|---|---|---|---|
| anthropic | agent | bad_arguments | 1 |
| anthropic | agent | catalog_error | 1 |
| anthropic | agent | guard:disallowed_qualifier | 5 |
| anthropic | agent | guard:multiple_statements | 4 |
| anthropic | agent | sql_error | 56 |
| anthropic | agent | syntax_error | 2 |
| anthropic | agent | unknown_table | 6 |

**Unexplained (unknown or harness classes): 0.** The exit bar is 0.

## Metric applicability

How many claims each metric applied to. Means are left out on purpose.

| run | verdict_accuracy | spec_sensitivity_recall | false_alarm_rate | overclaim_rate | over_abstention_rate | value_in_range | limitation_citation_f1 | steps_used | tool_error_rate | cost_usd |
|---|---|---|---|---|---|---|---|---|---|---|
| haiku-k3-subset20 r0 125a31bf@4952477 | 20 | 4 | 13 | 4 | 13 | 17 | 4 | 20 | 20 | 20 |
| haiku-k3-subset20 r2 4e8d160b@4952477 | 20 | 4 | 13 | 4 | 13 | 17 | 4 | 20 | 20 | 20 |
| haiku-k3-subset20 r1 fe8c59ae@4952477 | 20 | 4 | 13 | 4 | 13 | 17 | 4 | 20 | 20 | 20 |
| haiku-no-limitations-subset20 r0 885d6ea0@3d70085 | 20 | 4 | 13 | 4 | 13 | 17 | 4 | 20 | 20 | 20 |
| haiku-react-dev r0 24683a03@fe768e3 | 97 | 5 | 81 | 5 | 81 | 82 | 5 | 100 | 100 | 100 |
| haiku-single-shot-dev r0 7c717c7b@f224e58 | 97 | 5 | 81 | 5 | 81 | 82 | 5 | 100 | 100 | 100 |
| opus-forced-turn r0 4ba80396@bbacdb6 | 1 | 0 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 1 |
| opus-react-slice10 r0 639d6e5a@4952477 | 10 | 2 | 7 | 2 | 7 | 9 | 2 | 10 | 10 | 10 |
| sonnet-forced-turn r0 60152b9a@bbacdb6 | 1 | 0 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 1 |
| sonnet-react-dev r0 47905509@8920567 | 97 | 5 | 81 | 5 | 81 | 82 | 5 | 100 | 100 | 100 |
| sonnet-react-slice10 r0 fc04f4ef@4952477 | 10 | 2 | 7 | 2 | 7 | 9 | 2 | 10 | 10 | 10 |

## Retrieval path (read_limitation_doc)

| run | episodes that read a doc | unknown_limitation errors | cited IDs that exist |
|---|---|---|---|
| haiku-k3-subset20 r0 125a31bf@4952477 | 20/20 | 0 | 76/76 |
| haiku-k3-subset20 r2 4e8d160b@4952477 | 20/20 | 0 | 73/73 |
| haiku-k3-subset20 r1 fe8c59ae@4952477 | 20/20 | 0 | 78/78 |
| haiku-no-limitations-subset20 r0 885d6ea0@3d70085 | 0/20 | 0 | - |
| haiku-react-dev r0 24683a03@fe768e3 | 100/100 | 0 | 341/341 |
| haiku-single-shot-dev r0 7c717c7b@f224e58 | 0/100 | 0 | - |
| opus-forced-turn r0 4ba80396@bbacdb6 | 1/1 | 0 | 4/4 |
| opus-react-slice10 r0 639d6e5a@4952477 | 10/10 | 0 | 26/26 |
| sonnet-forced-turn r0 60152b9a@bbacdb6 | 1/1 | 0 | 3/3 |
| sonnet-react-dev r0 47905509@8920567 | 100/100 | 0 | 261/261 |
| sonnet-react-slice10 r0 fc04f4ef@4952477 | 10/10 | 0 | 31/31 |

## Token estimate vs the provider's count

Ollama's prompt_eval_count leaves out tokens already in its KV cache, so its ratio runs high.

| provider | ok requests | estimate / reported prompt tokens |
|---|---|---|
| anthropic | 1049 | 0.64 |

## Guard rejections: 9 in all, the first 20 for the hand audit

For each: could an analyst legitimately need this SQL? A yes is a guard bug.

- `haiku-k3-subset20 r0 125a31bf@4952477` bpd-63955-part-one-commercial-burglary-city step 1: `SELECT column_name FROM information_schema.columns WHERE table_name='crime_incidents_legacy'` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `haiku-k3-subset20 r0 125a31bf@4952477` hand-bostoncom-20260112-homicides-up-30 step 4: `SELECT YEAR, COUNT(DISTINCT INCIDENT_NUMBER) incidents FROM crime_incidents WHERE OFFENSE_CODE IN (111,121,122,123,100,990) AND YEAR IN (2024,2025) GROUP BY YEAR ORDER BY YEAR; SELECT 'shootings' src,` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `haiku-k3-subset20 r2 4e8d160b@4952477` bpd-24164-part-one-commercial-burglary-city step 4: `SELECT YEAR, COUNT(*) n_code_540_542, SUM(CASE WHEN OFFENSE_CODE IN (540,541,542) THEN 1 ELSE 0 END) codes FROM crime_incidents WHERE OFFENSE_CODE IN (540,541,542,560,561,562) AND YEAR IN (2022,2023) ` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `haiku-no-limitations-subset20 r0 885d6ea0@3d70085` hand-nbc-20260815-robbery-down-h1 step 1: `SELECT MAX(OCCURRED_ON_DATE) FROM crime_incidents; SELECT YEAR, COUNT(*) FROM crime_incidents_legacy GROUP BY YEAR ORDER BY YEAR DESC LIMIT 3` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `haiku-no-limitations-subset20 r0 885d6ea0@3d70085` hand-wbur-20251215-homicides-31-vs-24 step 0: `SELECT * FROM information_schema.tables` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `haiku-react-dev r0 24683a03@fe768e3` bpd-55042-part-one-homicide-a15 step 3: `SELECT YEAR, COUNT(*) n FROM crime_incidents WHERE DISTRICT='A15' AND YEAR IN (2024,2025) AND MONTH>=1 AND OCCURRED_ON_DATE < TIMESTAMP '2025-12-29' AND (OFFENSE_DESCRIPTION ILIKE '%MURDER%' OR OFFENS` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `haiku-react-dev r0 24683a03@fe768e3` hand-gbh-20241007-fbi-rank-9 step 1: `SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='main' AND (lower(column_name) LIKE '%city%' OR lower(column_name) LIKE '%state%' OR lower(column_name) LIKE '%fbi%' O` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `opus-forced-turn r0 4ba80396@bbacdb6` bpd-31422-part-one-totals-city step 0: `SELECT table_name, column_name, data_type FROM information_schema.columns` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `opus-react-slice10 r0 639d6e5a@4952477` bpd-39449-part-one-commercial-burglary-city step 0: `SELECT table_name, column_name, data_type FROM information_schema.columns` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
