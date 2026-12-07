"""Deterministic LLM test double; no HTTP calls or installed model."""


class FakeLLM:
    def __init__(self, answer: str):
        self.answer = answer
        self.calls: list[tuple[str, str]] = []

    def to_sql(self, question: str, schema: str) -> str:
        self.calls.append((question, schema))
        return self.answer
