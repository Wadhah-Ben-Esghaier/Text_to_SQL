"""Access to the SQLite database: read-only connection, guarded queries, schema."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from checker import CheckError, check
from parser import parse_sql


DATABASE_PATH = Path(__file__).resolve().parents[1] / 'data' / 'Chinook_Sqlite.sqlite'


@contextmanager
def open_read_only(database_path: Path):
    uri = database_path.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.execute('PRAGMA query_only = ON')
        yield connection


@contextmanager
def query_cursor(sql: str):
    # Parse first: a refused query must never open the database.
    query = parse_sql(sql)
    # Then check the names: a query with an unknown table or column is never executed.
    problems = check(query, read_schema(DATABASE_PATH))
    if problems:
        raise CheckError(problems)
    with open_read_only(DATABASE_PATH) as connection:
        with closing(connection.execute(sql)) as cursor:
            yield cursor


def run_query(sql: str):
    with query_cursor(sql) as cursor:
        return cursor.fetchall()


def read_schema(database_path: Path) -> dict[str, list[str]]:
    """Return the columns of each table, in declaration order: {table: [column, ...]}."""
    with open_read_only(database_path) as connection:
        tables = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall()
        schema = {}
        for (table,) in tables:
            if table.startswith('sqlite_'):  # internal tables, such as sqlite_sequence
                continue
            columns = connection.execute('SELECT name FROM pragma_table_info(?) ORDER BY cid', (table,))
            schema[table] = [name for (name,) in columns]
        return schema


def run_query_with_columns(sql: str) -> tuple[list[str], list[tuple]]:
    """Return column labels and rows through the same guarded read-only path."""
    with query_cursor(sql) as cursor:
        columns = [column[0] for column in cursor.description]
        return columns, cursor.fetchall()
