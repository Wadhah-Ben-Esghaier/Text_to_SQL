import sys
import unittest
from pathlib import Path
from unittest.mock import patch


TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR.parent / 'src'))

from checker import CheckError, check
from db import run_query
from parser import parse_sql


# A schema written by hand: the checker needs no database.
SCHEMA = {
    'Album': ['AlbumId', 'Title', 'ArtistId'],
    'Artist': ['ArtistId', 'Name'],
}
JOIN = 'FROM Album a JOIN Artist b ON a.ArtistId = b.ArtistId'


class CheckerTests(unittest.TestCase):
    def test_accepts_valid_names(self):
        queries = [
            'SELECT Title FROM Album',
            'SELECT title FROM ALBUM',
            'SELECT Album.Title FROM Album',
            'SELECT COUNT(*) FROM Album',
            f'SELECT a.Title, Name {JOIN}',
            'SELECT ArtistId, COUNT(*) AS n FROM Album GROUP BY ArtistId ORDER BY n DESC',
            f'SELECT a.ArtistId AS ArtistId {JOIN} ORDER BY ArtistId',
            "SELECT Title AS t FROM Album WHERE t = 'x'",
        ]
        for sql in queries:
            with self.subTest(sql=sql):
                self.assertEqual(check(parse_sql(sql), SCHEMA), [])

    def test_unknown_table_lists_existing_tables(self):
        expected = ["Unknown table 'Albums'. Existing tables: Album, Artist."]
        self.assertEqual(check(parse_sql('SELECT Wrong FROM Albums'), SCHEMA), expected)

        sql = 'SELECT Name FROM Artist JOIN Albums ON Artist.ArtistId = Albums.ArtistId'
        self.assertEqual(check(parse_sql(sql), SCHEMA), expected)

    def test_unknown_column_is_found_in_every_clause(self):
        queries = [
            'SELECT Wrong FROM Album',
            'SELECT SUM(Wrong) FROM Album',
            'SELECT a.Title FROM Album a JOIN Artist b ON a.Wrong = b.ArtistId',
            'SELECT a.Title FROM Album a JOIN Artist b ON b.ArtistId = a.Wrong',
            'SELECT Title FROM Album WHERE Title IS NULL AND Wrong = 1',
            'SELECT Title FROM Album WHERE Wrong IS NULL',
            'SELECT Title FROM Album GROUP BY Wrong',
            'SELECT Title FROM Album GROUP BY Title HAVING SUM(Wrong) > 1',
            'SELECT Title FROM Album ORDER BY Wrong',
            'SELECT Title FROM Album GROUP BY Title ORDER BY SUM(Wrong)',
        ]
        for sql in queries:
            with self.subTest(sql=sql):
                self.assertEqual(
                    check(parse_sql(sql), SCHEMA),
                    ["Unknown column 'Wrong'. Album has AlbumId, Title, ArtistId."],
                )

    def test_unknown_prefix(self):
        self.assertEqual(
            check(parse_sql('SELECT x.Title FROM Album a'), SCHEMA),
            ["Unknown table or alias 'x' in 'x.Title'. Available here: a."],
        )
        # Like SQLite: once Album is called a, the prefix Album no longer exists.
        self.assertEqual(
            check(parse_sql('SELECT Album.Title FROM Album a'), SCHEMA),
            ["Unknown table or alias 'Album' in 'Album.Title'. Available here: a."],
        )

    def test_ambiguous_column(self):
        self.assertEqual(
            check(parse_sql(f'SELECT ArtistId {JOIN}'), SCHEMA),
            ["Ambiguous column 'ArtistId': it exists in Album and Artist. Add a table name or alias before it."],
        )

    def test_an_alias_cannot_be_used_in_the_select_list(self):
        problems = check(parse_sql('SELECT AlbumId AS n, SUM(n) FROM Album'), SCHEMA)
        self.assertEqual(problems, ["Unknown column 'n'. Album has AlbumId, Title, ArtistId."])

    def test_reports_each_problem_once(self):
        problems = check(parse_sql('SELECT Foo, Bar FROM Album ORDER BY Foo'), SCHEMA)
        self.assertEqual(len(problems), 2)

    def test_refused_query_is_never_executed(self):
        with patch('db.read_schema', return_value=SCHEMA), patch('db.open_read_only') as connect:
            with self.assertRaises(CheckError) as caught:
                run_query('SELECT Name FROM Tracks')
            connect.assert_not_called()
        self.assertEqual(caught.exception.problems, ["Unknown table 'Tracks'. Existing tables: Album, Artist."])


if __name__ == '__main__':
    unittest.main()
