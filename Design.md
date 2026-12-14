# SQL grammar — part A

The parser accepts one SELECT statement and consumes the entire input. Keywords
are case-insensitive. Part A adds bare JOIN (equivalent to INNER JOIN), AVG, and
SELECT DISTINCT. DISTINCT applies to the complete result row, not one column.
Only one inner join is supported; other join kinds remain outside the subset.
DISTINCT inside an aggregate, such as COUNT(DISTINCT Country), is not included.

## Grammar

In this EBNF, brackets mean optional, braces mean repetition, and a vertical bar
means a choice. EOF is the end-of-input token produced by the lexer.

```ebnf
query = select_stmt, [ ";" ], EOF ;

select_stmt =
    "SELECT", [ "DISTINCT" ], select_list,
    "FROM", table_ref,
    [ inner_join ],
    [ where_clause ],
    [ group_by_clause ],
    [ having_clause ],
    [ order_by_clause ],
    [ limit_clause ] ;

#Selection des colonnes
select_list = select_item, { ",", select_item } ;

select_item =
      column_ref, [ "AS", identifier ]
    | aggregate_expr, [ "AS", identifier ] ;


#Tables et jointures
table_ref = identifier, [ [ "AS" ], identifier ] ;

inner_join =
    [ "INNER" ], "JOIN", table_ref,
    "ON", join_condition ;

join_condition =
    column_ref, "=", column_ref ;

column_ref =
    [ identifier, "." ], identifier ;

aggregate_expr =
      "COUNT", "(", ( "*" | column_ref ), ")"
    | ( "SUM" | "AVG" ), "(", column_ref, ")" ;

#Condition WHERE

where_clause = "WHERE", and_expr ;

and_expr =
    comparison, { "AND", comparison } ;

comparison =
      column_ref, comparison_operator, literal
    | column_ref, "IS", [ "NOT" ], "NULL" ;

comparison_operator =
      "="
    | "<>"
    | "<"
    | "<="
    | ">"
    | ">=" ;

#Regroupement et Having

group_by_clause =
    "GROUP", "BY", column_ref,
    { ",", column_ref } ;

having_clause =
    "HAVING", aggregate_expr,
    comparison_operator, literal ;




#Tri et limitation

order_by_clause =
    "ORDER", "BY", order_item,
    { ",", order_item } ;

order_item =
    order_expression, [ "ASC" | "DESC" ] ;

order_expression =
      column_ref
    | aggregate_expr ;


limit_clause =
    "LIMIT", unsigned_integer ;   (* at most 2**63 - 1 *)


#Types de valeurs

literal =
      number
    | string ;

number =
    [ "-" ], digit, { digit },
    [ ".", digit, { digit } ] ;

unsigned_integer =
    digit, { digit } ;

string =
    "'", { string_char | "''" }, "'" ;

string_char = ? any character except a single quote and NUL ? ;


#Elements lexicaux:
identifier =
    letter, { letter | digit | "_" } ;

digit = "0" | "1" | "2" | "3" | "4"
      | "5" | "6" | "7" | "8" | "9" ;

letter = ? an ASCII letter, a-z or A-Z ? ;

separator = " " | TAB | LF | CR | FF ;   (* not VT (\x0b) *)
```

Identifiers cannot be keywords. LEFT, RIGHT, FULL, OUTER, CROSS and NATURAL are
reserved even though these joins are unsupported: they must not become table
aliases followed by a bare JOIN.

## Lexical decisions (session 8 edge cases)

The guard is only worth something if it reads the text exactly as SQLite does.
Session 8's edge cases and hypothesis showed four places where it did not.

**ASCII outside strings.**
Chosen: digits are 0-9, letters a-z and A-Z, separators are space, tab, LF, CR
and FF; any other character outside a string is a LexerError with its position.
Rejected: str.isdigit(), str.isalnum() and str.isspace().
Reason: '²' and '٣' are digits for Python but names for SQLite; 'lımıt'.upper()
and 'ſELECT'.upper() give keywords; '\x0b' is a space for Python but an
unrecognized token for SQLite. Chinook only has ASCII names. String literals
keep every character ('Chloé'), except NUL, which Python's sqlite3 refuses.

**Every lexical error has a position.**
LexerError (a ValueError, so existing callers are unchanged) carries line and
column, like ParserError; the CLI places its caret under either one.

**LIMIT is bounded.**
LIMIT accepts 0 to 2**63 - 1 (parser.MAX_LIMIT): SQLite stores it in a signed
64-bit integer and answers "datatype mismatch" at 2**63, the value hypothesis found.

## AST and implementation decisions

- JOIN and INNER JOIN produce the same JoinClause; no new join node is needed.
- AVG uses the existing Aggregate node with function="AVG". It is accepted in
  SELECT, HAVING and ORDER BY, wherever SUM is already accepted.
- SELECT DISTINCT sets SelectQuery.distinct to True; its default is False.
  This flag belongs to the whole query because duplicate removal concerns the
  combination of all selected values. A flag on each SelectItem was rejected.
- Grammar extensions belong in the lexer, parser and AST. Rewriting SQL in the
  command-line entry point would hide grammar rules from future entry points.

## Values and NULL

Integer literals become Python int, decimal literals float, and strings str.
NULL is tested with IS NULL or IS NOT NULL; comparisons such as = NULL are
outside the grammar. COUNT(*) counts rows, COUNT(column) counts non-NULL
values, and SUM/AVG ignore NULL values. On an empty input, COUNT returns 0 and
SUM/AVG return NULL. Numeric column checks belong to the semantic checker;
the parser only checks syntax.

## Semantic checker

check(query, schema) reads the AST and the schema, and returns a list of
problems (empty when the names are valid). It never opens the database: db.py
reads the schema and passes it as a dictionary {table: [column, ...]}.

- Unknown tables, unknown columns, unknown prefixes and ambiguous columns are
  refused before execution. Messages list the existing names, so that the model
  can later use them to repair its query.
- Names are compared without case, as in SQLite. Once a table has an alias, only
  the alias is a valid prefix.
- SELECT aliases can be used in the other clauses, as in SQLite. A column wins
  over an alias with the same name, except in ORDER BY.
- Only declared columns of user tables are accepted: rowid and sqlite_master,
  which SQLite can read, are refused.
- Misplaced aggregates are refused before execution, once all names are valid,
  with a message that says what to change (the repair loop sends it to the model):
  - HAVING requires GROUP BY. SQLite accepts HAVING on an aggregate query
    without GROUP BY only since 3.39: the stricter rule does not depend on
    the SQLite version.
  - An aggregate in ORDER BY requires GROUP BY or an aggregate in SELECT;
    otherwise SQLite says "misuse of aggregate".
  - The alias of an aggregate (SELECT COUNT(*) AS n) cannot be used in WHERE,
    in GROUP BY, or inside another aggregate (SUM(n)). A real column with the
    same name wins over the alias, as in SQLite, and is accepted.
- Not checked: column types. WHERE CustomerId = '1' is accepted; SQLite
  converts the value. This is a question of answer quality, not of safety.

## Examples and completion criteria

Accepted examples:

```sql
SELECT a.Title FROM Album a JOIN Artist ar ON a.ArtistId = ar.ArtistId
SELECT AVG(Milliseconds) AS mean_ms FROM Track
SELECT MediaTypeId, AVG(Milliseconds) FROM Track GROUP BY MediaTypeId HAVING AVG(Milliseconds) > 200000 ORDER BY AVG(Milliseconds) DESC
SELECT DISTINCT Country, City FROM Customer
```

Rejected examples: AVG(*), SUM(*), SELECT DISTINCT FROM Customer, LEFT JOIN,
CROSS JOIN, a second JOIN, subqueries and multiple statements. The original
subset (including INNER JOIN, COUNT and SUM) must keep working.

Part A is complete when all 12 reference queries in
docs/atelier-architecture.html are parsed and execute on Chinook, the new AST
information is preserved and displayed, DISTINCT has its own checks (none of
the 12 references uses it), and the original test suite still passes.

Run: `python -m pytest -q` (see the testing strategy below).


## Part B: model integration and application flow

### Flow and contracts

1. The CLI reads a question (`str`) and calls `db.read_schema`.
2. The schema is a `dict[str, list[str]]`; `pipeline.format_schema` renders it as text.
3. `LLMClient.to_sql(question: str, schema: str) -> str` returns an untrusted candidate.
4. `pipeline.ask` normalizes whitespace and an optional complete Markdown fence,
   not SQL syntax. An optional `on_sql` callback displays this candidate before validation.
5. The existing `parse_sql` builds a `SelectQuery`; `checker.check` checks its names.
6. Only a valid candidate reaches the injected executor, whose contract is
   `str -> tuple[list[str], list[tuple]]` (column labels, rows).
7. `AskResult` contains the SQL, column labels and rows for the presentation layer.

The production executor is `db.run_query_with_columns`. It keeps the guarded
`query_cursor` path used by `run`, including both read-only protections. This
deliberately repeats validation at the database boundary: callers of `run` must
remain protected even when they do not go through the model pipeline.
The CLI reads schema metadata before generation; "a refused query never reaches
the executor" does not mean that no metadata connection was opened.

### Modules and dependencies

- `llm.py`: a Protocol and an exception; no I/O.
- `ollama_client.py`: the HTTP adapter and prompt; depends on `llm.py`.
- `pipeline.py`: depends on the LLM contract, parser and checker. It receives
  schema data and an executor, and opens no file or connection itself.
- `db.py`: schema access and guarded SQLite execution.
- `walk.py`: a generic depth-first iterator over the AST; the checker uses it
  to find the columns of every clause.
- `render.py`: AST -> SQL text, without exponent in numbers; used by the
  round-trip and differential properties.
- `src/t2s.py`: existing entry point, now composing the client, database and
  pipeline. `main(argv)` supports direct CLI tests while retaining script usage.
- `tests/fake_llm.py`: implements the same `to_sql` method and records calls.

### Decisions

**Inject the model and execution.**
Chosen: a small LLM Protocol, schema dictionary and execution callable.
Rejected: HTTP calls in the parser or database access inside the pipeline.
Reason: pipeline tests must run without Ollama or a database file.

**Keep the database guard.**
Chosen: reuse the existing guarded execution path.
Rejected: a new unguarded SQL execution shortcut for `ask`.
Reason: both entry points retain C and D's protections; their duplication is
small and explicit for this milestone.

**Treat model output as untrusted text.**
Chosen: remove only one complete Markdown fence and validate all remaining text.
Rejected: searching for the first SELECT or discarding text after a semicolon.
Reason: extraction must not silently hide multiple statements or model prose.

**Keep model calls outside the CI.**
Chosen: FakeLLM for the pipeline and CLI, simulated HTTP for the Ollama adapter,
and an opt-in real-model test controlled by `T2S_TEST_OLLAMA=1`.
Rejected: installing or contacting Ollama during normal CI runs.
Reason: correctness tests remain fast and deterministic. A live model run is a
separate integration check, not evidence that all natural-language answers are correct.

### Repair loop

`ask(question, llm, schema, run, attempts=1, on_refused=None)`: when the lexer,
the parser or the checker refuses a candidate and attempts remain, the model is
called again. The CLI uses `--attempts 2` by default: one repair.

**Where the refusal goes.**
Chosen: `pipeline.repair_question(question, sql, error)` builds the next
question: the original question, the refused SQL and the reason. The contract
`LLMClient.to_sql(question, schema)` does not change.
Rejected: a third `feedback` parameter on `to_sql`.
Reason: OllamaClient, FakeLLM and every test keep the same contract; the prompt
already places the question after the rules and the schema. Each repair starts
from the original question, not from the previous repair, so the prompt does
not grow with the number of attempts.

**What is repaired, and when to stop.**
- Repaired: LexerError, ParserError, CheckError. Their messages give a position
  or the existing names, on purpose.
- Not repaired: LLMError (the model is unavailable: asking again does not help)
  and database errors (the guard accepted the query; an error there is a bug of
  the guard or of the database, not something the model can fix).
- After `attempts` model calls, the last refusal is raised. The executor is
  never called with a refused candidate. `on_sql` shows every candidate and
  `on_refused(sql, error)` each refusal that is sent back.

### Validation scope and remaining work

Part B tests cover successful results (including empty results with headers),
syntax/name refusals before execution, DELETE and multiple statements,
the generated SQL preview, schema transmission, model failure, timeouts,
HTTP errors and malformed responses. The repair loop is tested with a FakeLLM
that returns a list of answers.

The real-model smoke test must still be run on a machine with Ollama.
The 12-question model benchmark, a web UI and OR in the grammar remain
separate work.


## Testing strategy

<!-- Session 8 deliverable, updated after the work for 14 December (bricks A-D).
     The Owner and Who columns are left for the team to fill in. -->

### 1. What must never break

- A query refused by the lexer, the parser or the checker never reaches the
  executor (no DELETE, no second statement), even after a repair.
- Execution is read-only, twice: `mode=ro` and `PRAGMA query_only`.
- What the guard accepts, SQLite reads the same way and executes
  (ASCII outside strings, LIMIT at most 2**63 - 1, no NUL, aggregates in place).
- Every refusal says why, with a position or the existing names: the repair
  loop sends it to the model.
- The repair loop stops after `attempts` model calls.

### 2. What we test, at which level

| Part of the code               | Level        | Real or fake dependency                     | Owner |
|--------------------------------|--------------|---------------------------------------------|-------|
| Lexer, parser, sql_ast, render | unit         | none (pure functions)                       |       |
| checker.check                  | unit         | schema written as a dict                    |       |
| pipeline.ask, repair loop      | unit         | FakeLLM (one answer or a list), Mock executor |     |
| ollama_client                  | unit         | `urlopen` patched (simulated HTTP)          |       |
| db.py                          | integration  | Chinook, or a tiny database in a temp dir   |       |
| t2s.main(argv)                 | integration  | FakeLLM, real Chinook, called in-process    |       |
| guard vs SQLite                | property     | real Chinook, read-only                     |       |
| real model                     | smoke test   | Ollama, only with `T2S_TEST_OLLAMA=1`       |       |

### 3. How we choose the cases

- Nominal: the 12 reference queries; one question per CLI command; a model
  that answers right at the first attempt, and at the second.
- Edge cases (tests/test_edges.py): empty query; Unicode digits and keywords
  (², ٣, lımıt, ſELECT); vertical tab; LIMIT 2**63 - 1 and 2**63; NUL in a
  string; rowid and sqlite_master; glued tokens; Markdown fences; empty result
  with headers; misplaced aggregates and aliases of aggregates.
- Errors: ParserError and LexerError with line and column; CheckError with the
  existing names or what to change; LLMError for every Ollama failure; the last
  refusal after the last attempt.

### 4. How we know the expected answer (oracles)

- Hand-written ASTs and messages; AVG against sum/len, DISTINCT against a set.
- SQLite is the oracle of the guard (differential property P2); `SELECT
  COUNT(*) FROM Customer` for the live test; a hand-written query for the
  benchmark (5 French customers, not 0).
- Properties (tests/test_properties.py, 300 examples each):
  P1 `parse_sql(render(q)) == q`; P2 guard accepts => SQLite executes (single
  table, join on a real foreign key, any LIMIT); P3 every refusal has a position.

### 5. Fakes and test data

- Model: tests/fake_llm.py. `FakeLLM("...")` repeats one answer (a model that
  repeats its mistake); `FakeLLM([...])` returns the answers in order and fails
  if it is called once too often. `calls` records each (question, schema).
- HTTP: `unittest.mock.patch('ollama_client.urlopen')`. Execution: `Mock`.
  Database failure: an executor that raises `sqlite3.OperationalError`.
- Database: a three-row SQLite file in a temporary directory, or Chinook
  (1 MB), which stays the only data file. Schemas for the checker are dicts.

### 6. Tools and conventions

- pytest (reads our unittest tests unchanged), pytest-cov and hypothesis, in
  requirements-dev.txt. Tests in tests/, one file per module, names that say
  the behaviour.
- Coverage: `python -m pytest --cov=src --cov-branch`. Today 99 % of branches
  in src/ (Lexer.py 100 %). Target: at least 95 %, and 98 % for Lexer.py.
  test_ollama_live.py is skipped on purpose.

### 7. Workflow

- The CI runs `python -m pytest -q --cov=src --cov-branch` on every push and
  pull request. (To do on GitHub: branch protection, so that a red CI blocks
  the merge.)
- Every bug fixed comes with a regression test, written first: a known gap is
  committed as `xfail(strict=True)`; the fix turns it into XPASS(strict), and
  the marker is removed. Every counterexample found by hypothesis becomes a
  written test in tests/test_edges.py.
- New checker rule or grammar extension: decision in this file, then the test,
  then the code (TDD).

### 8. What we do not test, and why

- Whether the model understands the question: that is a measure (the
  12-question benchmark, run by hand, dated, results committed), not a test:
  a test must be deterministic.
- Column types (`CustomerId = '1'`): SQLite converts; it is a question of
  answer quality, not of safety.
- The real Ollama server in the CI: opt-in smoke test only, run by hand before
  a pull request that changes the prompt or the client.

### 9. First tests to write (by 14 December): done

| Test                                                | File                     | Who |
|-----------------------------------------------------|--------------------------|-----|
| lexer edge cases, LIMIT bound, NUL (xfail, then fix) | tests/test_edges.py      |     |
| round trip; guard accepts => SQLite runs; positions  | tests/test_properties.py |     |
| misplaced aggregates refused, with the message      | tests/test_checker.py    |     |
| repair: corrected at attempt 2; stops after 2 calls  | tests/test_pipeline.py   |     |
| repair and `--attempts` in the CLI                  | tests/test_ask_cli.py    |     |

Next, test first: OR (AND binds tighter than OR), the web page (framework test
client and FakeLLM), the 12-question benchmark (a script outside tests/).


## Design patterns

<!-- Session 9 deliverable (14 December). One entry per pattern we actually use
     or have planned; if "Problem" cannot be filled in, the pattern is not needed. -->

### Protocol + Adapter: the model (structural)

- Problem: the pipeline needs SQL from a language model, but the tests must
  run without Ollama, and the HTTP/JSON details of one server must not spread
  through the code.
- Participants:
  - `LLMClient` (src/llm.py): the contract, a `Protocol` with one method.
  - `OllamaClient` (src/ollama_client.py): the adapter; it turns a Python call
    into a POST to `/api/generate`, builds the prompt and turns every HTTP,
    timeout or JSON failure into an `LLMError`.
  - `FakeLLM` (tests/fake_llm.py): a second implementation, with no I/O.
  - `ask` (src/pipeline.py): the client; it only knows `LLMClient`.
- Contract: `to_sql(question: str, schema: str) -> str`, may raise `LLMError`.
  The returned text is untrusted: the caller must validate it.
- Consequences: `pipeline.py` never imports Ollama; changing the model server
  changes one file. Structural typing: no inheritance, so `FakeLLM` does not
  depend on the real client. Cost: nothing checks the contract before run time
  until mypy runs in the CI (see Decisions below).
- Rejected alternative: an abstract base class `LLMClient(ABC)` that both
  classes inherit from. It would add an import and an inheritance link for a
  one-method contract; the Protocol gives the same check with mypy.
- Tested by: tests/test_pipeline.py (every test injects a `FakeLLM`);
  tests/test_ollama_client.py (`urlopen` patched, e.g.
  `test_sends_non_streaming_request_and_reads_text`,
  `test_malformed_empty_or_incomplete_responses_are_refused`);
  tests/test_ollama_live.py (real server, opt-in).

### Strategy (dependency injection): the executor (behavioural)

- Problem: `ask` must execute an accepted query, but its tests must not open a
  database, and a refused query must provably never reach execution.
- Participants: `Executor = Callable[[str], tuple[list[str], list[tuple]]]`
  (src/pipeline.py); `db.run_query_with_columns` in production; a `Mock` or a
  tiny temporary database in the tests.
- Contract: `run(sql: str) -> (column labels, rows)`.
- Consequences: `pipeline.py` opens no file or connection; a test can assert
  that the executor was never called. The read-only protections stay in
  `db.py`, so they hold for every caller, not only for the pipeline.
- Rejected alternative: `ask` importing `db` directly; every pipeline test
  would then need Chinook.
- Tested by: `test_refused_sql_never_reaches_executor`,
  `test_fake_delete_does_not_open_execution_connection` (tests/test_pipeline.py).

### Observer: `on_sql` and `on_refused` (behavioural)

- Problem: the command (and, later, the web page) must show the generated SQL
  even when it is refused afterwards, and each refusal before a repair, without
  `ask` knowing who displays them or how.
- Participants: `ask(..., on_sql=..., on_refused=...)` is the subject;
  `show_sql` and `show_refusal` in src/t2s.py are the observers; a test can
  pass `list.append`.
- Contract: `on_sql(sql: str) -> None`, called once per candidate before
  validation; `on_refused(sql: str, error: Exception) -> None`, called before
  each new attempt.
- Consequences: the web page will reuse `ask` unchanged, with its own
  callbacks. Cost: one optional parameter per event; a single callback each,
  not a list of subscribers (we have no need for more).
- Rejected alternative: `ask` printing the SQL itself, or returning it only on
  success; the SQL of a refused query would then be lost.
- Tested by: `test_preview_precedes_refusal_and_uses_generated_sql`,
  `test_the_last_refusal_is_raised_and_each_candidate_is_shown`
  (tests/test_pipeline.py); `test_refusal_shows_sql_and_never_calls_executor`
  (tests/test_ask_cli.py).

### Iterator over the answers: the repairing FakeLLM (behavioural)

- Problem: test that a model which corrects itself at the second attempt gives
  the rows, without a real (and unreliable) model.
- Participants: `FakeLLM([...])` returns its answers in order, one per call,
  and fails the test if it is called once too often; `ask(..., attempts=n)`.
- Contract: unchanged, `LLMClient.to_sql`; only the fake grew.
- Consequences: the repair loop is deterministic to test; the Protocol did not
  need a `retry()` method (retrying is the pipeline's decision, not the
  model's).
- Rejected alternative: a `slow` test with the real Ollama; the small model
  does not reliably correct itself, so the test would be flaky.
- Tested by: `test_model_that_corrects_itself_at_the_second_attempt_gives_the_rows`,
  `test_fake_llm_fails_when_called_more_than_its_answers` (tests/test_pipeline.py).

### Visitor: displaying and rendering the tree (behavioural)

- Problem: several treatments walk the same AST (pretty display, rendering
  back to SQL); putting them in the node classes would mix data and output.
- Participants: the nodes in src/sql_ast.py stay plain dataclasses;
  `_format_node` in src/cli_display.py dispatches with `match`/`case`;
  `render` and its `render_*` functions in src/render.py, one per kind of node.
- Contract: one function per treatment, `node -> str`, one case per node kind.
- Consequences: adding a treatment adds one file and touches no node. Cost:
  adding a node kind means adding a case in each visitor (two today).
- Rejected alternative: a `to_sql()` method on each dataclass; defensible, but
  every node would grow with every treatment. If three traversals ever share
  the same shape, `functools.singledispatch` would align them.
- Tested by: `test_p1_tree_to_sql_to_tree_gives_the_same_tree`
  (tests/test_properties.py: `parse_sql(render(q)) == q`); the CLI display tests.

### Iterator over the tree: `walk(node)` (behavioural)

- Problem: the checker listed the columns clause by clause (JOIN, WHERE,
  GROUP BY, HAVING). A new clause (OR, IN, a subquery) had to be added there
  by hand; if it was forgotten, an unknown column passed the guard and only
  SQLite refused it.
- Participants: `walk(node) -> Iterator[object]` (src/walk.py), a depth-first
  generator over lists and dataclass fields. `_columns_after_select`
  (src/checker.py) walks every field of `SelectQuery` except `select_items`
  and `order_by`, and keeps the `ColumnRef` nodes. SELECT and ORDER BY keep
  their own rules in `check` (aliases allowed in ORDER BY).
- Contract: `walk` yields the node itself, then each node below it, in field
  order; it knows no node class.
- Consequences: a new clause or node kind touches the tree, the parser and
  the visitors, but not the checker. Cost: a generic traversal also yields
  strings and `None`, which the consumer filters; a new clause with its own
  alias rules must be added to `_CLAUSES_CHECKED_APART`.
- Rejected alternative: keeping the hand-written enumeration and adding a
  line per clause; it is exactly the line that can be forgotten.
- Tested by: tests/test_walk.py: the old enumeration kept as an oracle gives
  the same columns on the 12 reference queries; a clause the checker has
  never heard of (an `Or` node built in the test) still has its unknown
  column reported.

### Patterns we decided not to use

- Builder for `SelectQuery`: the nodes are dataclasses with keyword arguments
  and defaults, which already reads like a builder. We would reconsider if
  tests had to assemble many large queries step by step.
- Singleton for the database: `db.py` receives a path, and the tests use a
  temporary copy or a tiny database. A singleton would make that harder.
  Nothing requires a single connection.
- Abstract base classes for the model: replaced by the Protocol (see above).
- A Protocol for the executor: a `Callable` alias is enough for one function;
  a Protocol would be worth it only if the executor gained a second method.

### Decisions (session 9, agreed by the team)

- The command and its display live in src/ (`src/t2s.py`,
  `src/cli_display.py`, commit f75c784), not in tests/: they are the program,
  not its tests. The web page will be a second entry point next to them.
- `walk`: now, before OR, with the comparison test written first, so that the
  change is checked on a grammar we already know. Done (src/walk.py).
- `mypy src tests` in the CI: yes, by 4 January. Without it, the `LLMClient` Protocol is
  only documentation, and a fake whose method has the wrong name is caught only
  at run time (`AttributeError`) instead of before the tests.
