"""Local Ollama adapter, using only Python's standard library."""

import json
import math
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from llm import LLMError


SQL_RULES = """Translate the question into one SQLite SELECT query.
Return only SQL, without Markdown, comments or explanations.
Use only the tables and columns in the schema. Qualify ambiguous columns.
Allowed clauses, in order: SELECT [DISTINCT], FROM, at most one INNER JOIN
(or JOIN) with ON column = column, WHERE, GROUP BY, HAVING, ORDER BY, LIMIT.
SELECT items must be columns, COUNT(*), COUNT(column), SUM(column) or AVG(column).
Column and aggregate aliases use AS. Table aliases may use AS.
WHERE supports comparisons between a column and a number or single-quoted string,
joined by AND, and IS NULL / IS NOT NULL. Escape apostrophes by doubling them.
HAVING supports one aggregate compared to a literal.
ORDER BY supports columns, SELECT aliases and aggregates, with ASC or DESC.
LIMIT must be an integer between 0 and 9223372036854775807.
Do not use SELECT *, OR, IN, LIKE, MIN, MAX, COUNT(DISTINCT ...),
subqueries, arithmetic expressions, multiple joins or multiple statements.
Never produce INSERT, UPDATE, DELETE, DROP, ALTER or PRAGMA.
"""


def build_prompt(question: str, schema: str) -> str:
    """Keep instructions, schema and the user's question explicit."""
    return f"{SQL_RULES}\nSchema:\n{schema}\n\nQuestion:\n{question}\n\nSQL:"


class OllamaClient:
    def __init__(
        self,
        model: str = "qwen2.5:0.5b",
        base_url: str = "http://localhost:11434",
        timeout: float = 120.0,
    ):
        if not model.strip():
            raise ValueError("The model name must not be empty.")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("The timeout must be a positive finite number.")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def to_sql(self, question: str, schema: str) -> str:
        payload = {
            "model": self.model,
            "prompt": build_prompt(question, schema),
            "stream": False,
            "options": {"temperature": 0},
        }
        request = Request(
            self.base_url + "/api/generate",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except HTTPError as error:
            status = error.code
            error.close()
            if status == 404:
                raise LLMError(
                    f"Ollama returned HTTP 404. Check the server address and download "
                    f"the model with: ollama pull {self.model}"
                ) from error
            raise LLMError(f"Ollama returned HTTP {status}. Check the Ollama application.") from error
        except (URLError, OSError) as error:
            raise LLMError(
                f"Cannot reach Ollama at {self.base_url}, or the request timed out. "
                "Open Ollama, check the model, or increase --timeout."
            ) from error

        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError) as error:
            raise LLMError("Ollama returned invalid JSON.") from error
        if not isinstance(data, dict):
            raise LLMError("Ollama returned a JSON value instead of an object.")
        if data.get("error"):
            raise LLMError(f"Ollama error: {data['error']}")
        if data.get("done") is not True:
            raise LLMError("Ollama returned an incomplete response.")
        answer = data.get("response")
        if not isinstance(answer, str) or not answer.strip():
            raise LLMError("Ollama returned an empty or non-text response.")
        return answer
