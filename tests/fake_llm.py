"""Deterministic LLM test double; no HTTP calls or installed model."""


class FakeLLM:
    """Return a fixed answer, or a list of answers in order (one per call).

    FakeLLM("SELECT ...") always gives the same answer: a model that repeats its
    mistake. FakeLLM(["wrong", "right"]) corrects itself at the second call; a
    call beyond the list fails the test. calls records (question, schema).
    """

    def __init__(self, answer):
        self.answers = list(answer) if isinstance(answer, list) else None
        self.answer = answer
        self.calls: list[tuple[str, str]] = []

    def to_sql(self, question: str, schema: str) -> str:
        self.calls.append((question, schema))
        if self.answers is None:
            return self.answer
        if len(self.calls) > len(self.answers):
            raise AssertionError(f"FakeLLM was called {len(self.calls)} times, "
                                 f"but only {len(self.answers)} answers were given.")
        return self.answers[len(self.calls) - 1]
