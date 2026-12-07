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
    "LIMIT", unsigned_integer ;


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

string_char = ? any character except a single quote ? ;


#Elements lexicaux:
identifier =
    letter, { letter | digit | "_" } ;

digit = "0" | "1" | "2" | "3" | "4"
      | "5" | "6" | "7" | "8" | "9" ;

letter = ? a Unicode letter, as recognized by str.isalpha(), or underscore ? ;
```

Identifiers cannot be keywords. LEFT, RIGHT, FULL, OUTER, CROSS and NATURAL are
reserved even though these joins are unsupported: they must not become table
aliases followed by a bare JOIN.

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
- Not checked yet: column types and misplaced aggregates, such as ORDER BY
  COUNT(*) without GROUP BY. SQLite reports misplaced aggregates.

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

Run: `python -m unittest discover -s tests -v`.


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
- `tests/t2s.py`: existing entry point, now composing the client, database and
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

### Validation scope and remaining work

Part B tests cover successful results (including empty results with headers),
syntax/name refusals before execution, DELETE and multiple statements,
the generated SQL preview, schema transmission, model failure, timeouts,
HTTP errors and malformed responses. Existing A/C/D tests remain unchanged.

The real-model smoke test must still be run on a machine with Ollama.
Automatic repair, the 12-question model benchmark, a web UI, the session 8 lexer
edge-case fixes and Hypothesis properties remain separate work.
