# tests/test_edges.py: edge cases of the whole guard (lexer, parser, checker) found in session 8.
# Rule: what the guard accepts, SQLite must read the same way and execute.
# Passing tests pin a behaviour we want; xfail(strict=True) tests are known gaps:
# when the fix lands they pass, pytest reports XPASS(strict) as a failure, and we remove the marker.
# Counterexamples found later by hypothesis (tests/test_properties.py) are added here.

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from checker import check
from db import DATABASE_PATH, read_schema, run_query
from Lexer import tokenize
from parser import ParserError, parse_sql


MAX_LIMIT = 2**63 - 1  # the largest integer SQLite can store
SCHEMA = {"Album": ["AlbumId", "Title", "ArtistId"], "Artist": ["ArtistId", "Name"]}


def refusal_position(sql):
    """Return (line, column) of the refusal; fails if the query is accepted."""
    # A lexical error is a ValueError; it must carry line and column like a ParserError.
    with pytest.raises((ParserError, ValueError)) as caught:
        parse_sql(sql)
    return caught.value.line, caught.value.column


# ---- behaviours we want to keep ----

def test_empty_query_is_refused_at_line_1_column_1():
    assert refusal_position("") == (1, 1)


def test_equals_null_is_refused_design_md_requires_is_null():
    with pytest.raises(ParserError, match="number or a string"):
        parse_sql("SELECT FirstName FROM Customer WHERE Company = NULL")


def test_sql_comment_is_refused_nothing_hides_after_two_dashes():
    with pytest.raises(ValueError, match="column 32"):
        parse_sql("SELECT FirstName FROM Customer -- comment")


@pytest.mark.parametrize("text, kinds", [
    ("CustomerId=1", ["IDENTIFIER", "OPERATOR", "NUMBER", "EOF"]),
    ("x'a'", ["IDENTIFIER", "STRING", "EOF"]),
    ("Name,Title", ["IDENTIFIER", "PUNCTUATION", "IDENTIFIER", "EOF"]),
    ("3.x", ["NUMBER", "PUNCTUATION", "IDENTIFIER", "EOF"]),          # a dot without digit after it
])
def test_glued_tokens_are_split(text, kinds):
    assert [token[0] for token in tokenize(text)] == kinds


@pytest.mark.parametrize("sql", ["SELECT rowid FROM Album", "SELECT name FROM sqlite_master"])
def test_names_sqlite_can_read_but_the_schema_does_not_declare_are_refused(sql):
    assert check(parse_sql(sql), SCHEMA) != []


def test_limit_at_the_sqlite_maximum_still_runs():
    assert run_query(f"SELECT Name FROM Genre LIMIT {MAX_LIMIT}") != []


def test_accents_are_kept_inside_strings():
    assert parse_sql("SELECT Name FROM Artist WHERE Name = 'Chloé ²'").where[0].right == "Chloé ²"


@pytest.mark.parametrize("separator", [" ", "\t", "\n", "\r", "\f"])
def test_sqlite_separators_are_accepted(separator):
    assert parse_sql(f"SELECT{separator}Name FROM Genre").select_items[0].expression.name == "Name"


# ---- known gaps in the lexer: the guard accepts what SQLite reads differently ----

@pytest.mark.xfail(strict=True, reason="int('²') raises a ValueError without position")
def test_unicode_digit_gives_a_positioned_error():
    # '²'.isdigit() is True but int('²') fails: it used to be a ValueError without position.
    assert refusal_position("SELECT Name FROM Genre LIMIT ²") == (1, 30)


@pytest.mark.xfail(strict=True, reason="'٣'.isdigit(): read as LIMIT 3, SQLite reads a column name")
def test_arabic_indic_digit_is_not_a_limit():
    # int('٣') == 3, but SQLite reads ٣ as a column name.
    assert refusal_position("SELECT Name FROM Genre LIMIT ٣") == (1, 30)


@pytest.mark.xfail(strict=True, reason="'ı'.upper() == 'I' and 'ſ'.upper() == 'S': read as keywords")
@pytest.mark.parametrize("sql, column", [
    ("SELECT Name FROM Genre lımıt 3", 25),   # 'ı'.upper() == 'I'
    ("ſELECT Name FROM Genre", 1),            # 'ſ'.upper() == 'S'
])
def test_keywords_are_ascii_only(sql, column):
    assert refusal_position(sql) == (1, column)


@pytest.mark.xfail(strict=True, reason="'\\x0b'.isspace(): SQLite says unrecognized token")
def test_vertical_tab_is_not_a_separator():
    # '\x0b'.isspace() is True, but SQLite says "unrecognized token".
    assert refusal_position("SELECT\x0bName FROM Genre") == (1, 7)


@pytest.mark.xfail(strict=True, reason="no bound on LIMIT: SQLite stops at 2**63 - 1 (found by hypothesis)")
def test_limit_beyond_sqlite_int64_is_refused():
    # Found by hypothesis: 2**63 is the smallest n that SQLite cannot store.
    with pytest.raises(ParserError) as caught:
        parse_sql(f"SELECT Name FROM Genre LIMIT {2**63}")
    assert (caught.value.line, caught.value.column) == (1, 30)


@pytest.mark.xfail(strict=True, reason="Python's sqlite3 refuses a query containing NUL")
def test_nul_character_in_a_string_is_refused():
    # Python's sqlite3 refuses any query that contains this character.
    assert refusal_position("SELECT Name FROM Genre WHERE Name = 'a\x00b'") == (1, 39)


# ---- known gaps in the checker: listed as "not checked yet" in Design.md ----

@pytest.mark.xfail(strict=True, reason="aggregate in ORDER BY without GROUP BY: SQLite says misuse of aggregate")
def test_aggregate_in_order_by_without_group_by_is_refused():
    assert check(parse_sql("SELECT AlbumId FROM Album ORDER BY COUNT(*)"), SCHEMA) != []


@pytest.mark.xfail(strict=True, reason="HAVING without GROUP BY: SQLite says non-aggregate query")
def test_having_without_group_by_is_refused():
    assert check(parse_sql("SELECT AlbumId FROM Album HAVING COUNT(*) = 0"), SCHEMA) != []


# ---- the guard is not an answer checker: a valid query can still be wrong ----

def test_a_valid_but_wrong_join_returns_no_row_instead_of_the_five_french_customers():
    model_sql = ("SELECT DISTINCT T1.FirstName, T1.LastName FROM Customer AS T1 "
                 "JOIN Employee AS T2 ON T1.CustomerId = T2.EmployeeId WHERE T2.Country = 'France'")
    expected = run_query("SELECT FirstName, LastName FROM Customer WHERE Country = 'France'")
    assert check(parse_sql(model_sql), read_schema(DATABASE_PATH)) == []
    assert len(expected) == 5
    assert run_query(model_sql) == []
