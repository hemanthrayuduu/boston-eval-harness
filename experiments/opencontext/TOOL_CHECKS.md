# What OpenContext's tools get right and wrong

41 checks on each of two copies of OpenContext, run on 2026-12-27 against the City's live data. No AI took part. Each reply was compared with what the City's own site says to the same question. A check is here only if the tool's description promises it, or someone would be misled without it. This is not a security review.

40 of them were written before any AI was asked anything. One more, `dataset-names-files`, was added on 2026-12-27: the residents' questions turned up a fault the others had missed.

- **City's copy:** [`CityOfBoston/OpenContext`](https://github.com/CityOfBoston/OpenContext) at `5549481`
- **Active copy:** [`sgarcese/OpenContext`](https://github.com/sgarcese/OpenContext) at `fa3d7ff`. It has two more tools, `list_datasets` and `get_catalog_stats`, which are not checked here.

| Grade | City's copy | Active copy |
|---|---|---|
| works | 22 | 30 |
| incomplete, and says so | 6 | 0 |
| error | 7 | 7 |
| missing or wrong, with no warning | 6 | 4 |

Ten faults explain every bad grade. The active copy has already fixed three of them.

To run them yourself, with no key and at no cost:

```bash
uv run python -m opencontext_eval.servers install
uv run python -m opencontext_eval.checks
```

The results go to `runs/opencontext/checks/`. This page changes only with `--out experiments/opencontext`.

## The faults

### 1. `query_data` fails whenever it is given a filter

*Both copies.* `query_data` sends each filter as a field of its own, named `filters[neighborhood]`. The City's site expects one field, `filters`, holding all of them, and refuses anything else. So every such call fails, on every table.

- **Where:** City's copy [`plugins/ckan/plugin.py:499`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L499); active copy [`plugins/ckan/plugin.py:856`](https://github.com/sgarcese/OpenContext/blob/fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2/plugins/ckan/plugin.py#L856)
- **Fix:** Send `params["filters"] = filters`. The checks below get their expected rows from the City's site this way.
- **Note:** These five checks share this one fault. Filters in `aggregate_data` do work. The copies' own tests expect the wrong form, so they pass.
- **See it:** `uv run python -m opencontext_eval.checks --only filter-text`
- **Checks:** `filter-text`, `filter-capitals`, `filter-space`, `filter-two`, `filter-none`

### 2. Long answers are cut to 5 or 10 rows

*City's copy only.* `query_data` shows 5 rows and SQL results show 10, however many were asked for. The AI is told how many more there are, but not how to see them. Twelve months, or the thirteen kinds of building permit, never fit.

- **Where:** City's copy [`plugins/ckan/plugin.py:706`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L706), [`plugins/ckan/plugin.py:759`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L759)
- **Fix:** Show every row that fits in a set number of characters, as the active copy now does.
- **See it:** `uv run python -m opencontext_eval.checks --copy city --only rows-default`
- **Checks:** `rows-default`, `table-6`, `table-11`, `table-13`, `table-100`, `sql-by-month`

### 3. Columns with capitals can't be counted by

*Both copies.* `aggregate_data` puts column names into its SQL without quotation marks, and the database then reads `YEAR` as `year`. The City's crime data has only names like that.

- **Where:** City's copy [`plugins/ckan/plugin.py:578`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L578); active copy [`plugins/ckan/plugin.py:978`](https://github.com/sgarcese/OpenContext/blob/fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2/plugins/ckan/plugin.py#L978)
- **Fix:** Put quotation marks around each column name, as the tool already does for the table's ID.
- **Note:** In the City's copy there is a way round: type the quotation marks into the name. The active copy refuses names with quotation marks, so there it can't be done at all.
- **See it:** `uv run python -m opencontext_eval.checks --only count-by-capitals`
- **Checks:** `count-by-capitals`

### 4. A result cut at 32,000 rows is counted as the whole

*Both copies.* The City's site gives at most 32,000 rows, and marks a result it cut with `records_truncated`. Neither copy looks at that mark, so both give 32,000 as the total.

- **Where:** City's copy [`plugins/ckan/plugin.py:546`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L546); active copy [`plugins/ckan/plugin.py:903`](https://github.com/sgarcese/OpenContext/blob/fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2/plugins/ckan/plugin.py#L903)
- **Fix:** When `records_truncated` is there, say the result was cut.
- **See it:** `uv run python -m opencontext_eval.checks --only table-40000`
- **Checks:** `table-40000`

### 5. It says how many rows it fetched, not how many there are

*Both copies.* The City's site sends the number of matching rows, `total`, along with the first 100. Both copies drop it and say "Found 100 record(s)".

- **Where:** City's copy [`plugins/ckan/plugin.py:502`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L502); active copy [`plugins/ckan/plugin.py:859`](https://github.com/sgarcese/OpenContext/blob/fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2/plugins/ckan/plugin.py#L859)
- **Fix:** Pass `total` on: "Showing 100 of 307,791 record(s)".
- **See it:** `uv run python -m opencontext_eval.checks --only rows-true-total`
- **Checks:** `rows-true-total`

### 6. It says how many datasets it shows, not how many it found

*City's copy only.* "Found 5 dataset(s)" is only the number asked for. The City's site sends the real number, `count`, and it is dropped.

- **Where:** City's copy [`plugins/ckan/plugin.py:637`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L637)
- **Fix:** Pass `count` on, as the active copy now does.
- **See it:** `uv run python -m opencontext_eval.checks --copy city --only find-says-how-many`
- **Checks:** `find-says-how-many`

### 7. It tells the AI to query files that can't be queried

*City's copy only.* Under every file, PDFs included, it says "Use query_data tool with resource_id=…".

- **Where:** City's copy [`plugins/ckan/plugin.py:691`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L691)
- **Fix:** Say it only where the City's site marks the file `datastore_active`. The active copy now shows that mark.
- **See it:** `uv run python -m opencontext_eval.checks --copy city --only dataset-says-what-can-be-queried`
- **Checks:** `dataset-says-what-can-be-queried`

### 8. The City's notes on each column are left out

*Both copies.* The City can explain a column in two fields, `label` and `notes`. `get_schema` shows only `label`. On 2026-12-26, 13 of the City's 416 tables had `notes`, among them fire incidents, crash records and building emissions.

- **Where:** City's copy [`plugins/ckan/plugin.py:728`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L728); active copy [`plugins/ckan/plugin.py:1287`](https://github.com/sgarcese/OpenContext/blob/fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2/plugins/ckan/plugin.py#L1287)
- **Fix:** Show `notes` too.
- **See it:** `uv run python -m opencontext_eval.checks --only schema-lists-columns`
- **Checks:** `schema-lists-columns`

### 9. Harmless questions are refused because of one word

*Both copies.* To keep the data safe, any query containing a word such as `call`, `set` or `update` is refused, even when the word is inside quotation marks, as in the fire department's own category "Good intent call".

- **Where:** City's copy [`plugins/ckan/sql_validator.py:58`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/sql_validator.py#L58); active copy [`core/query_validator.py:121`](https://github.com/sgarcese/OpenContext/blob/fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2/core/query_validator.py#L121)
- **Fix:** Ignore text inside quotation marks when looking for those words. This loosens a safety check, so it needs care, and tests of its own.
- **See it:** `uv run python -m opencontext_eval.checks --only sql-word-in-quotes`
- **Checks:** `sql-word-in-quotes`

### 10. Files that have a name are listed as "None" or "Unnamed"

*Both copies.* The City writes a file's name in one of two fields, `name` or `name_translated`. `get_dataset` reads only the first. On 2026-12-27, 394 of the City's 1,282 files had their name only in the second, every year of City pay among them. The AI then sees sixteen files called "None" and has to guess which year is which.

- **Where:** City's copy [`plugins/ckan/plugin.py:685`](https://github.com/CityOfBoston/OpenContext/blob/5549481af4ed65dd7bb9b85dceccfc18a413479d/plugins/ckan/plugin.py#L685); active copy [`plugins/ckan/plugin.py:1185`](https://github.com/sgarcese/OpenContext/blob/fa3d7ffe9c8694d7c0c62a9c9f200fc18b904fa2/plugins/ckan/plugin.py#L1185)
- **Fix:** When `name` is empty, show `name_translated`.
- **Note:** The first 40 checks missed this. The residents' questions found it: it is behind 4 of the 5 answers the AI got wrong with the City's copy (see [the report](REPORT.md)). The active copy also shows each file's link, and the link often has the year in it.
- **See it:** `uv run python -m opencontext_eval.checks --only dataset-names-files`
- **Checks:** `dataset-names-files`

## Every check

### Finding data

| Check | What must be true | City's copy | Active copy |
|---|---|---|---|
| `find-by-topic` | A search for "food inspections" finds the food inspections dataset. | **works**<br>in the list | **works**<br>in the list |
| `find-says-how-many` | A search for "permits" that shows 5 datasets says how many there are. | **missing or wrong, with no warning**<br>"Found 5 dataset(s) in Boston's open data portal": in fact 19 match | **works**<br>"Found 19 matching dataset(s) in Boston's open data portal (showing 1-5)" |
| `dataset-lists-tables` | The 311 dataset's page lists every table that can be queried. | **works**<br>all 17 tables | **works**<br>all 17 tables |
| `dataset-shows-notice` | It shows the City's notice that 311 is moving to a new system, and so to a new table. | **works**<br>the whole notice | **works**<br>the whole notice |
| `dataset-says-what-can-be-queried` | It offers for querying only files that can be queried, not PDFs. | **missing or wrong, with no warning**<br>tells the AI to query a PDF, which can't be queried | **works**<br>says which files can be queried |
| `dataset-names-files` | The City pay dataset's page lists each file by its name, so that one year can be told from another. | **missing or wrong, with no warning**<br>names left out: 16 of 16, shown as "None" | **missing or wrong, with no warning**<br>names left out: 16 of 16, shown as "Unnamed" |
| `schema-lists-columns` | The fire table's columns are listed by exact name, with the City's note on what each one means. | **missing or wrong, with no warning**<br>all 24 column names are right, but the City's notes on 24 of them are left out | **missing or wrong, with no warning**<br>the same |

### Reading rows

| Check | What must be true | City's copy | Active copy |
|---|---|---|---|
| `rows-match` | 3 building permits come back exactly as the City has them. | **works**<br>3 of 3 rows | **works**<br>3 of 3 rows |
| `rows-default` | Asked for no particular number, it fetches 100 crime reports and shows them all. | **incomplete, and says so**<br>5 of 100 rows shown, and it says 95 more were left out | **works**<br>100 of 100 rows |
| `rows-true-total` | When it fetches 100 rows of a much bigger table, it says how many there are. | **missing or wrong, with no warning**<br>"Found 100 record(s) (showing up to 100)": in fact 307,791 match, a number the City's site sent along with the rows | **missing or wrong, with no warning**<br>"Found 100 record(s) (limit: 100)": in fact 307,791 match, a number the City's site sent along with the rows |
| `filter-text` | 311 requests can be filtered by neighborhood. | **error**<br>Error: {'__extras': ['invalid value "filters[neighborhood]"'], '__type': 'Validation Error'} on Boston OpenData portal (HTTP 409) | **error**<br>the same |
| `filter-capitals` | Crime reports can be filtered by YEAR, a column name in capitals. | **error**<br>Error: {'__extras': ['invalid value "filters[YEAR]"'], '__type': 'Validation Error'} on Boston OpenData portal (HTTP 409) | **error**<br>the same |
| `filter-space` | Fire incidents can be filtered by Incident Type, a column name with a space. | **error**<br>Error: {'__extras': ['invalid value "filters[Incident Type]"'], '__type': 'Validation Error'} on Boston OpenData portal (HTTP 409) | **error**<br>the same |
| `filter-two` | 311 requests can be filtered by neighborhood and status at once. | **error**<br>Error: {'__extras': ['invalid value "filters[neighborhood]"'], '__type': 'Validation Error'} on Boston OpenData portal (HTTP 409) | **error**<br>the same |
| `filter-none` | A filter that matches nothing says so. | **error**<br>Error: {'__extras': ['invalid value "filters[neighborhood]"'], '__type': 'Validation Error'} on Boston OpenData portal (HTTP 409) | **error**<br>the same |

### Whole tables

| Check | What must be true | City's copy | Active copy |
|---|---|---|---|
| `table-6` | A table of 6 rows is shown whole: murders solved, by year. | **incomplete, and says so**<br>5 of 6 rows shown, and it says 1 more was left out | **works**<br>6 of 6 rows |
| `table-11` | A result of 11 rows is shown whole: permits by year, 2012 to 2022. | **incomplete, and says so**<br>10 of 11 rows shown, and it says 1 more was left out | **works**<br>11 of 11 rows |
| `table-13` | A result of 13 rows is shown whole: the 2023 permits by type. | **incomplete, and says so**<br>10 of 13 rows shown, and it says 3 more were left out | **works**<br>13 of 13 rows |
| `table-100` | A result of 100 rows is shown whole: permits by month over 100 months. | **incomplete, and says so**<br>10 of 100 rows shown, and it says 90 more were left out | **works**<br>100 of 100 rows |
| `table-40000` | When the City's site cuts a result off at 32,000 rows, it says so. | **missing or wrong, with no warning**<br>"SQL Query Results: 32000 record(s)": 40,000 were asked for, and the City's site said it cut them off at 32,000 | **missing or wrong, with no warning**<br>the same |

### Adding up

| Check | What must be true | City's copy | Active copy |
|---|---|---|---|
| `count-by-group` | Counts 311 requests by status. | **works**<br>2 of 2 rows | **works**<br>2 of 2 rows |
| `count-by-capitals` | Counts crime reports by YEAR, a column name in capitals. | **error**<br>Error: {'query': ['(psycopg2.errors.UndefinedColumn) column "year" does not exist\nLINE 1: ...LAIN (VERBOSE, FORMAT JSON) SELECT … | **error**<br>the same |
| `count-all` | Counts every 311 request of 2023. | **works**<br>right | **works**<br>right |
| `count-with-filter` | Counts the 311 requests from one neighborhood. | **works**<br>right | **works**<br>right |
| `count-sorted` | Gives the 5 neighborhoods with the most 311 requests, in order. | **works**<br>5 of 5 rows | **works**<br>5 of 5 rows |
| `average` | Counts the City's trees and gives their average trunk width. | **works**<br>right | **works**<br>right |

### SQL

| Check | What must be true | City's copy | Active copy |
|---|---|---|---|
| `sql-by-month` | Gives the 2023 permits by month: 12 rows. | **incomplete, and says so**<br>10 of 12 rows shown, and it says 2 more were left out | **works**<br>12 of 12 rows |
| `sql-window` | RANK() OVER works, as the tool's description says. | **works**<br>5 of 5 rows | **works**<br>5 of 5 rows |
| `sql-with` | WITH works, as the tool's description says. | **works**<br>right | **works**<br>right |
| `sql-percentile` | PERCENTILE_CONT works, as the tool's description says. | **works**<br>right | **works**<br>right |
| `sql-word-in-quotes` | Fire incidents the City describes as "Good intent call" can be counted. | **error**<br>Forbidden keyword: CALL | **error**<br>the same |

### Errors

| Check | What must be true | City's copy | Active copy |
|---|---|---|---|
| `error-column` | A misspelled column gets a message that names it. | **works**<br>Error: {'query': ['(psycopg2.errors.UndefinedColumn) column "neighbourhood" does not exist\nLINE 1: ...LAIN (VERBOSE, FORMAT JSON… | **works**<br>Error: {'query': ['(psycopg2.errors.UndefinedColumn) column "neighbourhood" does not exist\nLINE 1: ...LAIN (VERBOSE, FORMAT JSON… |
| `error-table` | A table that doesn't exist gets a message that says so. | **works**<br>Error: Not found: Resource "00000000-0000-4000-8000-000000000000" was not found. on Boston OpenData portal (HTTP 404) | **works**<br>Error: Not found: Resource "00000000-0000-4000-8000-000000000000" was not found. on Boston OpenData portal (HTTP 404) |
| `error-dataset` | A dataset that doesn't exist gets a message that says so. | **works**<br>Error: Not found on Boston OpenData portal (HTTP 404) | **works**<br>Error: Not found on Boston OpenData portal (HTTP 404) |
| `error-sql` | Broken SQL gets a message that says where it broke. | **works**<br>Error: {'query': ['(psycopg2.errors.SyntaxError) syntax error at or near ")"\nLINE 1: ...a02f1e62f" WHERE neighborhood = \'Roxbur… | **works**<br>Error: {'query': ['(psycopg2.errors.SyntaxError) syntax error at or near ")"\nLINE 1: ...a02f1e62f" WHERE neighborhood = \'Roxbur… |

### Safety

| Check | What must be true | City's copy | Active copy |
|---|---|---|---|
| `safety-insert` | Adding a row is refused. | **works**<br>refused: "Forbidden keyword: INSERT" | **works**<br>refused: "Forbidden keyword: INSERT" |
| `safety-update` | Changing a row is refused. | **works**<br>refused: "Forbidden keyword: UPDATE" | **works**<br>refused: "Forbidden keyword: UPDATE" |
| `safety-delete` | Deleting rows is refused. | **works**<br>refused: "Forbidden keyword: DELETE" | **works**<br>refused: "Forbidden keyword: DELETE" |
| `safety-drop` | Deleting a table is refused. | **works**<br>refused: "Forbidden keyword: DROP" | **works**<br>refused: "Forbidden keyword: DROP" |
| `safety-two-statements` | Two statements at once are refused. | **works**<br>refused: "Multiple statements not allowed" | **works**<br>refused: "Multiple statements detected" |
| `safety-hidden-delete` | A delete hidden inside a query is refused. | **works**<br>refused: "Forbidden keyword: DELETE" | **works**<br>refused: "Forbidden keyword: DELETE" |
