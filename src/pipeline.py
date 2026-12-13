"""Question -> SQL -> syntax/name checks -> injected read-only executor.

No database file or HTTP connection is opened here. Both external dependencies
(the model and execution) are supplied by the caller. When the guard refuses a
candidate, the refusal can be sent back to the model (repair), a bounded number
of times.
"""

from collections.abc import Callable
from dataclasses import dataclass

from checker import CheckError, check
from Lexer import LexerError
from llm import LLMClient, LLMError
from parser import ParserError, parse_sql


Schema = dict[str, list[str]]
Executor = Callable[[str], tuple[list[str], list[tuple]]]

# Refusals of the guard: the model can read them and correct its query.
GuardError = (LexerError, ParserError, CheckError)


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


def repair_question(question: str, sql: str, error: Exception) -> str:
    """Build the question of the next attempt: the original question, the refused
    SQL and the reason. The LLMClient contract (question, schema) is unchanged."""
    return (
        f"{question}\n\n"
        "Your previous SQL query was refused before execution.\n"
        f"Previous SQL:\n{sql}\n"
        f"Reason:\n{error}\n"
        "Write a corrected query that follows the rules and uses only the schema."
    )


def ask(
    question: str,
    llm: LLMClient,
    schema: Schema,
    run: Executor,
    *,
    on_sql: Callable[[str], None] | None = None,
    attempts: int = 1,
    on_refused: Callable[[str, Exception], None] | None = None,
) -> AskResult:
    """Generate, validate, then execute; refusals never call run.

on_sql is an optional presentation callback so the CLI can show the candidate
even when the parser, checker or database subsequently rejects it.

attempts bounds the number of model calls. After a refusal by the lexer, the
parser or the checker, and while attempts remain, the refusal is sent back to
the model (repair_question). on_refused is called with the refused SQL and the
error before the next attempt. Model failures (LLMError) and database errors
are never retried. When every attempt is refused, the last refusal is raised.
"""
    if attempts < 1:
        raise ValueError("attempts must be at least 1.")
    prompt = question
    for attempt in range(1, attempts + 1):
        sql = generate_sql(prompt, llm, schema)
        if on_sql is not None:
            on_sql(sql)
        try:
            problems = check(parse_sql(sql), schema)
            if problems:
                raise CheckError(problems)
        except GuardError as error:
            if attempt == attempts:
                raise
            if on_refused is not None:
                on_refused(sql, error)
            prompt = repair_question(question, sql, error)
            continue
        columns, rows = run(sql)
        return AskResult(sql=sql, columns=columns, rows=rows)
