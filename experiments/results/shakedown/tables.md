# Shakedown tables

_Harness diagnostics from unpinned and small models. They are not results, and there are deliberately no accuracy tables here._

## Runs

| run | provider / model | scorable | attempts | cache hit rate | requests sent | tokens in / out | cost | duplicate fetches |
|---|---|---|---|---|---|---|---|---|
| haiku-k3-subset20 r0 125a31bf@4952477 | anthropic / claude-haiku-5-5 | 20 | none | 0.00 | 131 | 746,847 / 70,842 | $0.0622 | 0 |
| haiku-k3-subset20 r2 4e8d160b@4952477 | anthropic / claude-haiku-5-5 | 20 | none | 0.00 | 130 | 762,531 / 70,444 | $0.0569 | 0 |
| haiku-k3-subset20 r1 fe8c59ae@4952477 | anthropic / claude-haiku-5-5 | 20 | none | 0.00 | 130 | 743,468 / 71,386 | $0.0572 | 0 |
| haiku-no-limitations-subset20 r0 c6e04e0c@f224e58 | anthropic / claude-haiku-5-5 | 20 | none | 0.00 | 141 | 850,053 / 77,605 | $0.0680 | 0 |
| haiku-react-dev r0 125a31bf@4952477 | anthropic / claude-haiku-5-5 | 100 | none | 1.00 | 0 | 0 / 0 | $0.0000 | 0 |
| haiku-single-shot-dev r0 7c717c7b@f224e58 | anthropic / claude-haiku-5-5 | 100 | none | 0.00 | 101 | 121,464 / 65,438 | $0.0478 | 0 |
| opus-forced-turn r0 4ba80396@bbacdb6 | anthropic / claude-opus-5-6 | 1 | none | 0.00 | 2 | 4,713 / 860 | $0.0324 | 0 |
| opus-react-slice10 r0 639d6e5a@4952477 | anthropic / claude-opus-5-6 | 10 | none | 0.00 | 39 | 190,843 / 15,309 | $0.7484 | 0 |
| sonnet-forced-turn r0 60152b9a@bbacdb6 | anthropic / claude-sonnet-5-6 | 1 | none | 0.00 | 3 | 11,697 / 978 | $0.0280 | 0 |
| sonnet-react-slice10 r0 fc04f4ef@4952477 | anthropic / claude-sonnet-5-6 | 10 | none | 0.00 | 48 | 261,649 / 22,743 | $0.4553 | 0 |

## Error classes

| provider | where | class | count |
|---|---|---|---|
| anthropic | agent | bad_arguments | 4 |
| anthropic | agent | guard:disallowed_qualifier | 6 |
| anthropic | agent | guard:multiple_statements | 6 |
| anthropic | agent | sql_error | 69 |
| anthropic | agent | syntax_error | 2 |
| anthropic | agent | unknown_limitation | 5 |
| anthropic | agent | unknown_table | 7 |

**Unexplained (unknown or harness classes): 0.** The exit bar is 0.

## Metric applicability

How many claims each metric applied to. Means are left out on purpose.

| run | verdict_accuracy | spec_sensitivity_recall | overclaim_rate | over_abstention_rate | value_in_range | limitation_citation_f1 | steps_used | tool_error_rate | cost_usd |
|---|---|---|---|---|---|---|---|---|---|
| haiku-k3-subset20 r0 125a31bf@4952477 | 20 | 4 | 4 | 11 | 15 | 4 | 20 | 20 | 20 |
| haiku-k3-subset20 r2 4e8d160b@4952477 | 20 | 4 | 4 | 11 | 15 | 4 | 20 | 20 | 20 |
| haiku-k3-subset20 r1 fe8c59ae@4952477 | 20 | 4 | 4 | 11 | 15 | 4 | 20 | 20 | 20 |
| haiku-no-limitations-subset20 r0 c6e04e0c@f224e58 | 20 | 4 | 4 | 11 | 15 | 4 | 20 | 20 | 20 |
| haiku-react-dev r0 125a31bf@4952477 | 100 | 4 | 4 | 75 | 79 | 4 | 100 | 100 | 100 |
| haiku-single-shot-dev r0 7c717c7b@f224e58 | 100 | 4 | 4 | 75 | 79 | 4 | 100 | 100 | 100 |
| opus-forced-turn r0 4ba80396@bbacdb6 | 1 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 1 |
| opus-react-slice10 r0 639d6e5a@4952477 | 10 | 2 | 2 | 6 | 8 | 2 | 10 | 10 | 10 |
| sonnet-forced-turn r0 60152b9a@bbacdb6 | 1 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 1 |
| sonnet-react-slice10 r0 fc04f4ef@4952477 | 10 | 2 | 2 | 6 | 8 | 2 | 10 | 10 | 10 |

## Retrieval path (read_limitation_doc)

| run | episodes that read a doc | unknown_limitation errors | cited IDs that exist |
|---|---|---|---|
| haiku-k3-subset20 r0 125a31bf@4952477 | 20/20 | 0 | 76/76 |
| haiku-k3-subset20 r2 4e8d160b@4952477 | 20/20 | 0 | 73/73 |
| haiku-k3-subset20 r1 fe8c59ae@4952477 | 20/20 | 0 | 78/78 |
| haiku-no-limitations-subset20 r0 c6e04e0c@f224e58 | 0/20 | 5 | - |
| haiku-react-dev r0 125a31bf@4952477 | 100/100 | 0 | 362/362 |
| haiku-single-shot-dev r0 7c717c7b@f224e58 | 0/100 | 0 | - |
| opus-forced-turn r0 4ba80396@bbacdb6 | 1/1 | 0 | 4/4 |
| opus-react-slice10 r0 639d6e5a@4952477 | 10/10 | 0 | 26/26 |
| sonnet-forced-turn r0 60152b9a@bbacdb6 | 1/1 | 0 | 3/3 |
| sonnet-react-slice10 r0 fc04f4ef@4952477 | 10/10 | 0 | 31/31 |

## Token estimate vs the provider's count

Ollama's prompt_eval_count leaves out tokens already in its KV cache, so its ratio runs high.

| provider | ok requests | estimate / reported prompt tokens |
|---|---|---|
| anthropic | 725 | 0.65 |

## Guard rejections: 12 in all, the first 20 for the hand audit

For each: could an analyst legitimately need this SQL? A yes is a guard bug.

- `haiku-k3-subset20 r0 125a31bf@4952477` bpd-63955-part-one-commercial-burglary-city step 1: `SELECT column_name FROM information_schema.columns WHERE table_name='crime_incidents_legacy'` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `haiku-k3-subset20 r0 125a31bf@4952477` hand-bostoncom-20260112-homicides-up-30 step 4: `SELECT YEAR, COUNT(DISTINCT INCIDENT_NUMBER) incidents FROM crime_incidents WHERE OFFENSE_CODE IN (111,121,122,123,100,990) AND YEAR IN (2024,2025) GROUP BY YEAR ORDER BY YEAR; SELECT 'shootings' src,` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `haiku-k3-subset20 r2 4e8d160b@4952477` bpd-24164-part-one-commercial-burglary-city step 4: `SELECT YEAR, COUNT(*) n_code_540_542, SUM(CASE WHEN OFFENSE_CODE IN (540,541,542) THEN 1 ELSE 0 END) codes FROM crime_incidents WHERE OFFENSE_CODE IN (540,541,542,560,561,562) AND YEAR IN (2022,2023) ` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `haiku-no-limitations-subset20 r0 c6e04e0c@f224e58` bpd-63955-part-one-commercial-burglary-city step 4: `SELECT CAST(OCCURRED_ON_DATE AS DATE) d, COUNT(*) n FROM crime_incidents WHERE OFFENSE_CODE IN (540,541,542) AND OCCURRED_ON_DATE >= '2026-09-15' GROUP BY 1 ORDER BY 1; SELECT YEAR, MONTH, COUNT(*) n ` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 3"}
- `haiku-no-limitations-subset20 r0 c6e04e0c@f224e58` hand-bostoncom-20260112-homicides-up-30 step 0: `SELECT table_name FROM information_schema.tables LIMIT 0` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `haiku-no-limitations-subset20 r0 c6e04e0c@f224e58` hand-herald-20251206-shootings-116-vs-120 step 0: `SELECT table_name FROM information_schema.tables LIMIT 0` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `haiku-react-dev r0 125a31bf@4952477` bpd-39449-part-one-totals-e step 1: `SELECT column_name FROM information_schema.columns WHERE table_name='crime_incidents_legacy'` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `haiku-react-dev r0 125a31bf@4952477` bpd-55042-part-one-homicide-d14 step 3: `SELECT YEAR, OCCURRED_ON_DATE, INCIDENT_NUMBER, OFFENSE_DESCRIPTION, DISTRICT, SHOOTING FROM crime_incidents WHERE OFFENSE_CODE=111 AND DISTRICT='D14' AND YEAR>=2023 ORDER BY OCCURRED_ON_DATE; SELECT ` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `haiku-react-dev r0 125a31bf@4952477` bpd-55042-part-one-totals-a07 step 5: `SELECT c.YEAR, o.* FROM (SELECT DISTINCT OFFENSE_CODE, YEAR FROM crime_incidents WHERE YEAR IN (2024,2025)) c LIMIT 3; SELECT * FROM offense_codes LIMIT 5` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `haiku-react-dev r0 125a31bf@4952477` bpd-63955-part-one-homicide-city step 3: `SELECT YEAR, COUNT(*) n_murder_manslaughter_nonneg, COUNT(DISTINCT INCIDENT_NUMBER) distinct_incidents FROM crime_incidents WHERE OFFENSE_DESCRIPTION ILIKE 'MURDER, NON-NEGLIGENT%' AND OCCURRED_ON_DAT` -> {"error_class": "guard:multiple_statements", "error": "expected 1 statement, got 2"}
- `opus-forced-turn r0 4ba80396@bbacdb6` bpd-31422-part-one-totals-city step 0: `SELECT table_name, column_name, data_type FROM information_schema.columns` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
- `opus-react-slice10 r0 639d6e5a@4952477` bpd-39449-part-one-commercial-burglary-city step 0: `SELECT table_name, column_name, data_type FROM information_schema.columns` -> {"error_class": "guard:disallowed_qualifier", "error": "qualifier not permitted: information_schema"}
