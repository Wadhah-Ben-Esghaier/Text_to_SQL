"""Part B: the pipeline is tested without network or database access."""

import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

import db
from checker import CheckError
from fake_llm import FakeLLM
from llm import LLMError
from parser import ParserError
from pipeline import ask, format_schema, generate_sql, normalize_sql


SCHEMA = {'Customer': ['CustomerId', 'FirstName', 'Country']}
QUESTION = 'Which customers live in France?'
SQL = "SELECT FirstName FROM Customer WHERE Country = 'France' ORDER BY CustomerId"
FENCE = chr(96) * 3


class PipelineTests(unittest.TestCase):
    def test_sends_question_and_real_schema_and_returns_execution_result(self):
        llm = FakeLLM(SQL)
        run = Mock(return_value=(['FirstName'], [('Ada',)]))
        result = ask(QUESTION, llm, SCHEMA, run)
        self.assertEqual(llm.calls, [(QUESTION, 'Customer(CustomerId, FirstName, Country)')])
        run.assert_called_once_with(SQL)
        self.assertEqual((result.sql, result.columns, result.rows), (SQL, ['FirstName'], [('Ada',)]))

    def test_schema_has_stable_table_order(self):
        self.assertEqual(format_schema({'Z': ['b', 'a'], 'A': ['x']}),
                         'A(x)\nZ(b, a)')

    def test_refused_sql_never_reaches_executor(self):
        cases = [
            ('DELETE FROM Customer', ParserError),
            ('SELECT FROM Customer', ParserError),
            ('SELECT Name FROM Tracks', CheckError),
            ('SELECT Age FROM Customer', CheckError),
            ('SELECT x.FirstName FROM Customer c', CheckError),
            ('SELECT FirstName FROM Customer; DELETE FROM Customer', ParserError),
        ]
        for sql, error in cases:
            with self.subTest(sql=sql):
                run = Mock()
                with self.assertRaises(error):
                    ask(QUESTION, FakeLLM(sql), SCHEMA, run)
                run.assert_not_called()

    def test_ambiguous_column_never_reaches_executor(self):
        schema = {'Album': ['ArtistId'], 'Artist': ['ArtistId']}
        sql = 'SELECT ArtistId FROM Album JOIN Artist ON Album.ArtistId = Artist.ArtistId'
        run = Mock()
        with self.assertRaisesRegex(CheckError, 'Ambiguous'):
            ask(QUESTION, FakeLLM(sql), schema, run)
        run.assert_not_called()

    def test_preview_precedes_refusal_and_uses_generated_sql(self):
        events = []
        sql = 'SELECT FROM Customer'
        with self.assertRaises(ParserError):
            ask(QUESTION, FakeLLM(sql), SCHEMA, Mock(), on_sql=events.append)
        self.assertEqual(events, [sql])

    def test_preview_precedes_execution(self):
        events = []
        def execute(sql):
            events.append('execute')
            return ['FirstName'], []
        ask(QUESTION, FakeLLM(SQL), SCHEMA, execute,
            on_sql=lambda sql: events.append('preview'))
        self.assertEqual(events, ['preview', 'execute'])

    def test_empty_question_or_schema_does_not_call_model(self):
        for question, schema in [(' \n ', SCHEMA), (QUESTION, {})]:
            with self.subTest(question=question, schema=schema):
                llm = FakeLLM(SQL)
                with self.assertRaises(ValueError):
                    generate_sql(question, llm, schema)
                self.assertEqual(llm.calls, [])

    def test_empty_or_non_text_model_output_is_refused(self):
        for answer in ['', '  ', None, 42, FENCE + 'sql\n\n' + FENCE]:
            with self.subTest(answer=answer):
                run = Mock()
                with self.assertRaises(LLMError):
                    ask(QUESTION, FakeLLM(answer), SCHEMA, run)
                run.assert_not_called()

    def test_complete_markdown_fence_is_removed(self):
        for answer in [SQL, ' \n' + SQL + '\n ', FENCE + 'sql\n' + SQL + '\n' + FENCE,
                       FENCE + 'SQL\r\n' + SQL + '\r\n' + FENCE,
                       FENCE + '\n' + SQL + '\n' + FENCE]:
            with self.subTest(answer=answer):
                self.assertEqual(normalize_sql(answer), SQL)

    def test_normalization_does_not_hide_prose_or_multiple_statements(self):
        for answer in [
            'Here is the SQL:\n' + SQL,
            FENCE + 'sql\n' + SQL + '\n' + FENCE + '\nDELETE FROM Customer',
            FENCE + 'sql\n' + SQL + '; DELETE FROM Customer\n' + FENCE,
            FENCE + 'sql\n' + SQL,
        ]:
            with self.subTest(answer=answer):
                run = Mock()
                with self.assertRaises((ParserError, ValueError)):
                    ask(QUESTION, FakeLLM(answer), SCHEMA, run)
                run.assert_not_called()

    def test_model_failure_propagates_without_execution_or_retry(self):
        llm = Mock()
        llm.to_sql.side_effect = LLMError('unavailable')
        run = Mock()
        with self.assertRaisesRegex(LLMError, 'unavailable'):
            ask(QUESTION, llm, SCHEMA, run)
        self.assertEqual(llm.to_sql.call_count, 1)
        run.assert_not_called()

    def test_sqlite_failure_keeps_preview_and_is_not_retried(self):
        preview = []
        run = Mock(side_effect=sqlite3.OperationalError('misuse of aggregate'))
        with self.assertRaises(sqlite3.OperationalError):
            ask(QUESTION, FakeLLM(SQL), SCHEMA, run, on_sql=preview.append)
        self.assertEqual(preview, [SQL])
        run.assert_called_once()


class RepairTests(unittest.TestCase):
    """Repair loop: the refusal is sent back to the model, at most `attempts` calls."""

    def test_model_that_corrects_itself_at_the_second_attempt_gives_the_rows(self):
        llm = FakeLLM(['SELECT Name FROM Tracks', SQL])
        run = Mock(return_value=(['FirstName'], [('Ada',)]))
        refused = []
        result = ask(QUESTION, llm, SCHEMA, run, attempts=2,
                     on_refused=lambda sql, error: refused.append((sql, str(error))))
        self.assertEqual((result.sql, result.rows), (SQL, [('Ada',)]))
        run.assert_called_once_with(SQL)
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(llm.calls[0][0], QUESTION)
        second_question = llm.calls[1][0]
        self.assertTrue(second_question.startswith(QUESTION))
        self.assertIn('SELECT Name FROM Tracks', second_question)
        self.assertIn("Unknown table 'Tracks'. Existing tables: Customer.", second_question)
        self.assertEqual(llm.calls[1][1], llm.calls[0][1])  # same schema
        self.assertEqual(refused, [('SELECT Name FROM Tracks',
                                    "Unknown table 'Tracks'. Existing tables: Customer.")])

    def test_model_that_repeats_the_same_error_stops_after_two_calls(self):
        llm = FakeLLM('SELECT Name FROM Tracks')          # always the same refused query
        run = Mock()
        with self.assertRaisesRegex(CheckError, "Unknown table 'Tracks'"):
            ask(QUESTION, llm, SCHEMA, run, attempts=2)
        self.assertEqual(len(llm.calls), 2)
        self.assertIn("Unknown table 'Tracks'", llm.calls[1][0])
        run.assert_not_called()

    def test_every_kind_of_refusal_is_sent_back(self):
        cases = [
            ('DELETE FROM Customer', 'The keyword SELECT was expected'),           # parser
            ('SELECT FirstName FROM Customer LIMIT ²', "Unexpected character '²'"),  # lexer
            ('SELECT FirstName FROM Customer ORDER BY COUNT(*)', 'needs a GROUP BY'),  # checker
        ]
        for wrong, reason in cases:
            with self.subTest(sql=wrong):
                llm = FakeLLM([wrong, SQL])
                run = Mock(return_value=(['FirstName'], []))
                ask(QUESTION, llm, SCHEMA, run, attempts=2)
                self.assertIn(reason, llm.calls[1][0])
                run.assert_called_once_with(SQL)

    def test_the_last_refusal_is_raised_and_each_candidate_is_shown(self):
        llm = FakeLLM(['SELECT Name FROM Tracks', 'SELECT FROM Customer', 'SELECT Age FROM Customer'])
        shown = []
        with self.assertRaisesRegex(CheckError, "Unknown column 'Age'"):
            ask(QUESTION, llm, SCHEMA, Mock(), attempts=3, on_sql=shown.append)
        self.assertEqual(shown, ['SELECT Name FROM Tracks', 'SELECT FROM Customer', 'SELECT Age FROM Customer'])
        # Each repair starts from the original question, not from the previous repair.
        self.assertEqual(llm.calls[2][0].count(QUESTION), 1)
        self.assertNotIn('Tracks', llm.calls[2][0])

    def test_one_attempt_by_default_no_repair(self):
        llm = FakeLLM(['SELECT Name FROM Tracks'])
        with self.assertRaises(CheckError):
            ask(QUESTION, llm, SCHEMA, Mock())
        self.assertEqual(len(llm.calls), 1)

    def test_model_failure_and_database_error_are_not_repaired(self):
        llm = Mock()
        llm.to_sql.side_effect = LLMError('unavailable')
        with self.assertRaises(LLMError):
            ask(QUESTION, llm, SCHEMA, Mock(), attempts=3)
        self.assertEqual(llm.to_sql.call_count, 1)

        llm = FakeLLM([SQL])
        run = Mock(side_effect=sqlite3.OperationalError('database is locked'))
        with self.assertRaises(sqlite3.OperationalError):
            ask(QUESTION, llm, SCHEMA, run, attempts=3)
        self.assertEqual(len(llm.calls), 1)

    def test_attempts_below_one_is_refused_before_calling_the_model(self):
        llm = FakeLLM(SQL)
        with self.assertRaises(ValueError):
            ask(QUESTION, llm, SCHEMA, Mock(), attempts=0)
        self.assertEqual(llm.calls, [])

    def test_fake_llm_fails_when_called_more_than_its_answers(self):
        llm = FakeLLM([SQL])
        llm.to_sql(QUESTION, 'schema')
        with self.assertRaises(AssertionError):
            llm.to_sql(QUESTION, 'schema')


class PipelineDatabaseTests(unittest.TestCase):
    def test_fake_model_with_a_real_tiny_read_only_database(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'tiny.sqlite'
            with closing(sqlite3.connect(path)) as connection:
                connection.execute('CREATE TABLE Customer(CustomerId INTEGER, FirstName TEXT, Country TEXT)')
                connection.executemany('INSERT INTO Customer VALUES (?, ?, ?)', [
                    (1, 'Ada', 'France'), (2, 'Bob', 'Canada'), (3, 'Chloé', 'France'),
                ])
                connection.commit()
            schema = db.read_schema(path)
            with patch('db.DATABASE_PATH', path):
                result = ask(QUESTION, FakeLLM(SQL), schema, db.run_query_with_columns)
                self.assertEqual(result.columns, ['FirstName'])
                self.assertEqual(result.rows, [('Ada',), ('Chloé',)])
                empty = ask(QUESTION, FakeLLM('SELECT FirstName AS name FROM Customer LIMIT 0'),
                            schema, db.run_query_with_columns)
                self.assertEqual((empty.columns, empty.rows), (['name'], []))

    def test_fake_delete_does_not_open_execution_connection(self):
        # The schema has already been read; neither executor nor SQLite is touched.
        with patch('db.open_read_only') as connect:
            with self.assertRaises(ParserError):
                ask(QUESTION, FakeLLM('DELETE FROM Customer'), SCHEMA, db.run_query_with_columns)
            connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
