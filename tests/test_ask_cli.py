"""Exercise the ask entry point with FakeLLM and the actual Chinook database."""

import io
import sqlite3
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

import t2s
from fake_llm import FakeLLM
from llm import LLMError


SQL = "SELECT FirstName FROM Customer WHERE Country = 'France' ORDER BY CustomerId LIMIT 3"


class AskCLITests(unittest.TestCase):
    def call_cli(self, answer, *options, question='Which customers live in France?'):
        stdout, stderr = io.StringIO(), io.StringIO()
        llm = FakeLLM(answer)
        with patch('t2s.OllamaClient', return_value=llm) as factory:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = t2s.main(['ask', question, *options])
        return code, stdout.getvalue(), stderr.getvalue(), llm, factory

    def test_ask_prints_sql_and_real_rows(self):
        code, stdout, stderr, llm, _ = self.call_cli(SQL)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stdout.splitlines(),
                         ['SQL proposé :', SQL, 'Camille', 'Dominique', 'Marc'])
        self.assertEqual(stderr, '')
        self.assertEqual(len(llm.calls), 1)
        self.assertIn('Customer(CustomerId, FirstName, LastName', llm.calls[0][1])

    def test_ask_pretty_prints_headers(self):
        code, stdout, stderr, _, _ = self.call_cli(SQL, '--pretty')
        self.assertEqual(code, 0, stderr)
        self.assertIn('Résultat Chinook (3 lignes)\nFirstName', stdout)
        self.assertIn('Camille', stdout)

    def test_ask_keeps_headers_when_no_rows_match(self):
        code, stdout, stderr, _, _ = self.call_cli(
            'SELECT FirstName AS name FROM Customer LIMIT 0', '--pretty')
        self.assertEqual(code, 0, stderr)
        self.assertIn('Résultat Chinook (0 ligne)\nname', stdout)

    def test_refusal_shows_sql_and_never_calls_executor(self):
        for sql in ['DELETE FROM Customer', 'SELECT Name FROM Tracks']:
            with self.subTest(sql=sql):
                with patch('t2s.run_query_with_columns') as execute:
                    code, stdout, stderr, _, _ = self.call_cli(sql)
                self.assertEqual(code, 1)
                self.assertIn(sql, stdout)
                self.assertIn('Refused:', stderr)
                execute.assert_not_called()

    def test_pretty_error_points_to_sql_not_the_question(self):
        sql = 'SELECT\nFROM Customer'
        code, stdout, stderr, _, _ = self.call_cli(sql, '--pretty', question='Names?')
        self.assertEqual(code, 1)
        self.assertIn(sql, stdout)
        self.assertEqual(stderr.splitlines()[:3],
                         ['Requête refusée avant exécution', 'FROM Customer', '^'])
        self.assertIn('line 2, column 1', stderr)

    def test_model_and_timeout_options_are_forwarded(self):
        code, _, stderr, _, factory = self.call_cli(
            SQL, '--model', 'chosen-model', '--timeout', '45')
        self.assertEqual(code, 0, stderr)
        factory.assert_called_once_with(model='chosen-model', timeout=45.0)

    def test_unavailable_ollama_has_a_clear_error_without_traceback(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch('t2s.OllamaClient') as factory:
            factory.return_value.to_sql.side_effect = LLMError('Open Ollama')
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = t2s.main(['ask', 'Count customers'])
        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), '')
        self.assertIn('Ollama error: Open Ollama', stderr.getvalue())
        self.assertNotIn('Traceback', stderr.getvalue())

    def test_empty_question_is_refused_before_schema_or_model_access(self):
        with patch('t2s.read_schema') as schema:
            code, _, stderr, llm, factory = self.call_cli(SQL, question=' ')
        self.assertEqual(code, 1)
        self.assertIn('question must not be empty', stderr)
        schema.assert_not_called()
        factory.assert_not_called()
        self.assertEqual(llm.calls, [])

    def test_sqlite_error_preserves_generated_sql(self):
        error = sqlite3.OperationalError('database is locked')
        with patch('t2s.run_query_with_columns', side_effect=error):
            code, stdout, stderr, llm, _ = self.call_cli(SQL)
        self.assertEqual(code, 1)
        self.assertIn(SQL, stdout)
        self.assertIn('SQLite error: database is locked', stderr)
        self.assertEqual(len(llm.calls), 1)  # a database error is not sent back to the model

    def test_refused_query_is_repaired_at_the_second_attempt(self):
        code, stdout, stderr, llm, _ = self.call_cli(['SELECT Name FROM Tracks', SQL])
        self.assertEqual(code, 0, stderr)
        lines = stdout.splitlines()
        self.assertEqual(lines[:2], ['SQL proposé :', 'SELECT Name FROM Tracks'])
        self.assertTrue(lines[2].startswith("Refusé, renvoyé au modèle : Unknown table 'Tracks'"))
        self.assertEqual(lines[3:], ['SQL proposé :', SQL, 'Camille', 'Dominique', 'Marc'])
        self.assertEqual(len(llm.calls), 2)
        self.assertIn("Unknown table 'Tracks'", llm.calls[1][0])

    def test_attempts_option_bounds_the_model_calls(self):
        for options, calls in (([], 2), (['--attempts', '1'], 1), (['--attempts', '3'], 3)):
            with self.subTest(options=options):
                with patch('t2s.run_query_with_columns') as execute:
                    code, _, stderr, llm, _ = self.call_cli('SELECT Name FROM Tracks', *options)
                self.assertEqual(code, 1)
                self.assertIn("Refused: Unknown table 'Tracks'", stderr)
                self.assertEqual(len(llm.calls), calls)
                execute.assert_not_called()

    def test_attempts_below_one_is_refused_before_model_access(self):
        code, _, stderr, llm, factory = self.call_cli(SQL, '--attempts', '0')
        self.assertEqual(code, 1)
        self.assertIn('--attempts must be at least 1', stderr)
        factory.assert_not_called()

    def test_pretty_lexical_error_points_to_the_character(self):
        sql = 'SELECT Name FROM Genre LIMIT ²'
        code, _, stderr, _, _ = self.call_cli(sql, '--pretty', '--attempts', '1')
        self.assertEqual(code, 1)
        self.assertEqual(stderr.splitlines()[:3],
                         ['Requête refusée avant exécution', sql, ' ' * 29 + '^'])


if __name__ == '__main__':
    unittest.main()
