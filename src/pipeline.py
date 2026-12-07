"""Question -> SQL -> syntax/name checks -> injected read-only executor.

No database file or HTTP connection is opened here. Both external dependencies
(the model and execution) are supplied by the caller.
"""

from collections.abc import Callable
from dataclasses import dataclass

from checker import CheckError, check
from llm import LLMClient, LLMError
from parser import parse_sql


Schema = dict[str, list[str]]
Executor = Callable[[str], tuple[list[str], list[tuple]]]


@dataclass
class AskResult:
    sql: str
    columns: list[str]
    rows: list[tuple]


def format_schema(schema: Schema) -> str:
    """Use a stable table order and preserve the declared column order."""
    return "\n".join(
        f"{table}({', '.join(schema[table])})" for table in sorted(schema)
    )


def normalize_sql(answer: str) -> str:
    """Remove only whitespace and one complete Markdown code fence.

Never search for SELECT inside prose or truncate after a semicolon: that could
hide a second statement. The entire remaining candidate goes to the parser.
"""
    if not isinstance(answer, str) or not answer.strip():
        raise LLMError("The model returned an empty or non-text response.")
    sql = answer.strip()
    lines = sql.splitlines()
    if (len(lines) >= 3 and lines[0].strip().lower() in {"```", "```sql"}
            and lines[-1].strip() == "```"):
        sql = "\n".join(lines[1:-1]).strip()
    if not sql:
        raise LLMError("The model returned an empty SQL block.")
    return sql


def generate_sql(question: str, llm: LLMClient, schema: Schema) -> str:
    if not question.strip():
        raise ValueError("The question must not be empty.")
    if not schema:
        raise ValueError("The database schema must not be empty.")
    return normalize_sql(llm.to_sql(question, format_schema(schema)))


def ask(
    question: str,
    llm: LLMClient,
    schema: Schema,
    run: Executor,
    *,
    on_sql: Callable[[str], None] | None = None,
) -> AskResult:
    """Generate once, validate, then execute; refusals never call run.

on_sql is an optional presentation callback so the CLI can show the candidate
even when the parser, checker or database subsequently rejects it.
"""
    sql = generate_sql(question, llm, schema)
    if on_sql is not None:
        on_sql(sql)
    query = parse_sql(sql)
    problems = check(query, schema)
    if problems:
        raise CheckError(problems)
    columns, rows = run(sql)
    return AskResult(sql=sql, columns=columns, rows=rows)
