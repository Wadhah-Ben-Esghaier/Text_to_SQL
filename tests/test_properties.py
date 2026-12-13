# tests/test_properties.py: properties checked by hypothesis (session 8).
#   P1  round trip: parse_sql(render(q)) == q, for any tree of the grammar;
#   P2  differential: what the full guard (parse_sql, then check) accepts, SQLite executes;
#   P3  invariant: any refused text gives an error with a line and a column.
# Every counterexample found by these properties becomes a written test in test_edges.py.
# Run: python -m pytest tests/test_properties.py  (add --hypothesis-seed=0 to replay).

import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from checker import check
from db import DATABASE_PATH, open_read_only, read_schema
from Lexer import KEYWORDS, LexerError
from parser import MAX_LIMIT, ParserError, parse_sql
from render import render
from sql_ast import (Aggregate, ColumnRef, Comparison, HavingCondition, JoinClause, NullCheck,
                     OrderItem, SelectItem, SelectQuery, TableRef)


EXAMPLES = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
OPERATORS = ["=", "<>", "<", "<=", ">", ">="]


# ---------------------------------------------------------------------------
# P1 · round trip on any tree of the grammar (names need not exist)
# ---------------------------------------------------------------------------

names = st.from_regex(r"[A-Za-z][A-Za-z0-9_]{0,7}", fullmatch=True).filter(
    lambda name: name.upper() not in KEYWORDS)
literals = st.one_of(
    st.integers(min_value=-(2**70), max_value=2**70),
    st.floats(allow_nan=False, allow_infinity=False),       # 1e+16 included: render writes no exponent
    st.text(alphabet=st.characters(blacklist_characters="\x00"), max_size=6),
)
column_refs = st.builds(ColumnRef, name=names, table=st.none() | names)
aggregates = st.one_of(
    st.builds(Aggregate, function=st.just("COUNT"), column=st.none() | column_refs),
    st.builds(Aggregate, function=st.sampled_from(["SUM", "AVG"]), column=column_refs),
)
expressions = column_refs | aggregates
conditions = st.one_of(
    st.builds(Comparison, left=column_refs, operator=st.sampled_from(OPERATORS), right=literals),
    st.builds(NullCheck, column=column_refs, is_not=st.booleans()),
)


def optional_list(strategy):
    return st.none() | st.lists(strategy, min_size=1, max_size=3)


trees = st.builds(
    SelectQuery,
    select_items=st.lists(st.builds(SelectItem, expression=expressions, alias=st.none() | names),
                          min_size=1, max_size=3),
    from_table=st.builds(TableRef, name=names, alias=st.none() | names),
    join=st.none() | st.builds(JoinClause, table=st.builds(TableRef, name=names, alias=st.none() | names),
                               left=column_refs, right=column_refs),
    where=optional_list(conditions),
    group_by=optional_list(column_refs),
    having=st.none() | st.builds(HavingCondition, aggregate=aggregates,
                                 operator=st.sampled_from(OPERATORS), value=literals),
    order_by=optional_list(st.builds(OrderItem, expression=expressions,
                                     direction=st.sampled_from(["ASC", "DESC"]))),
    limit=st.none() | st.integers(min_value=0, max_value=MAX_LIMIT),
    distinct=st.booleans(),
)


@EXAMPLES
@given(trees)
def test_p1_tree_to_sql_to_tree_gives_the_same_tree(query):
    assert parse_sql(render(query)) == query


# ---------------------------------------------------------------------------
# P2 · differential: the guard and SQLite read the same text the same way
# ---------------------------------------------------------------------------

SCHEMA = read_schema(DATABASE_PATH)


def _foreign_keys():
    """Real join keys of Chinook: (table, column, referenced table, referenced column)."""
    with open_read_only(DATABASE_PATH) as connection:
        return [(table, row[3], row[2], row[4])
                for table in SCHEMA
                for row in connection.execute("SELECT * FROM pragma_foreign_key_list(?)", (table,))]


FOREIGN_KEYS = _foreign_keys()
# Aliases: free names, and names of real columns (a column wins over an alias in SQLite).
ALIASES = ["n", "total", "Name", "Title", "AlbumId"]


def guard_accepts(sql):
    """The full guard, as in db.query_cursor: the parser, then the checker."""
    try:
        return check(parse_sql(sql), SCHEMA) == []
    except (ParserError, LexerError):
        return False


def sqlite_runs(sql):
    with open_read_only(DATABASE_PATH) as connection:
        connection.execute(sql).fetchall()


@st.composite
def guarded_queries(draw, join):
    """Queries on the real Chinook names, often accepted by the guard, with the
    constructs that SQLite treats specially: aggregates, aliases, GROUP BY, HAVING."""
    if join:
        table, column, other, other_column = draw(st.sampled_from(FOREIGN_KEYS))
        tables = [TableRef(table, "a"), TableRef(other, "b")]
        join_clause = JoinClause(tables[1], ColumnRef(column, "a"), ColumnRef(other_column, "b"))
        columns = st.sampled_from([ColumnRef(name, ref.alias) for ref, owner in zip(tables, (table, other))
                                   for name in SCHEMA[owner]])
    else:
        table = draw(st.sampled_from(sorted(SCHEMA)))
        tables, join_clause = [TableRef(table)], None
        columns = st.sampled_from([ColumnRef(name) for name in SCHEMA[table]])
    def aggregates_of(arguments):
        return st.one_of(
            st.builds(Aggregate, function=st.just("COUNT"), column=st.none() | arguments),
            st.builds(Aggregate, function=st.sampled_from(["SUM", "AVG"]), column=arguments),
        )

    # The SELECT list first: the other clauses may then use the aliases it declares
    # (an alias used without being declared is only an unknown column for the checker).
    select_items = draw(st.lists(st.builds(SelectItem, expression=columns | aggregates_of(columns),
                                           alias=st.none() | st.sampled_from(ALIASES)),
                                 min_size=1, max_size=3))
    declared = sorted({item.alias for item in select_items if item.alias is not None})
    referable = columns | st.sampled_from(declared).map(ColumnRef) if declared else columns
    query_aggregates = aggregates_of(referable)
    # Boundary strings are listed: hypothesis's text() almost never draws NUL, which
    # Python's sqlite3 refuses in any query (found this way, see test_edges.py).
    boundary_strings = st.sampled_from(["", "'", "''", "a\x00b", "Chloé", "\n", "--", ";"])
    values = st.one_of(st.integers(-5, 5), st.floats(-10, 10), boundary_strings,
                       st.text(alphabet=st.characters(blacklist_categories=["Cs"]), max_size=3))
    return SelectQuery(
        select_items=select_items,
        from_table=tables[0],
        join=join_clause,
        where=draw(optional_list(st.one_of(
            st.builds(Comparison, left=referable, operator=st.sampled_from(OPERATORS), right=values),
            st.builds(NullCheck, column=referable, is_not=st.booleans())))),
        group_by=draw(optional_list(referable)),
        having=draw(st.none() | st.builds(HavingCondition, aggregate=query_aggregates,
                                          operator=st.sampled_from(OPERATORS), value=values)),
        order_by=draw(optional_list(st.builds(OrderItem, expression=referable | query_aggregates,
                                              direction=st.sampled_from(["ASC", "DESC"])))),
        limit=draw(st.none() | st.integers(min_value=0, max_value=2**64)),
        distinct=draw(st.booleans()),
    )


@EXAMPLES
@given(guarded_queries(join=False))
def test_p2_single_table_query_the_guard_accepts_runs_on_sqlite(query):
    sql = render(query)
    if guard_accepts(sql):
        sqlite_runs(sql)


@EXAMPLES
@given(guarded_queries(join=True))
def test_p2_join_query_the_guard_accepts_runs_on_sqlite(query):
    sql = render(query)
    if guard_accepts(sql):
        sqlite_runs(sql)


@EXAMPLES
@given(st.integers(min_value=0))
def test_p2_any_limit_the_parser_accepts_runs_on_sqlite(n):
    sql = f"SELECT Name FROM Genre LIMIT {n}"
    if guard_accepts(sql):
        assert parse_sql(sql).limit == n
        sqlite_runs(sql)


# ---------------------------------------------------------------------------
# P3 · every refusal carries a position
# ---------------------------------------------------------------------------

@EXAMPLES
@given(st.sampled_from(["", "SELECT Name FROM Genre LIMIT ", "SELECT Name FROM Genre WHERE GenreId = ",
                        "SELECT "]),
       st.text(max_size=4))
def test_p3_errors_always_carry_a_position(prefix, tail):
    text = prefix + tail
    try:
        parse_sql(text)
    except (ParserError, LexerError) as error:
        assert error.line >= 1 and error.column >= 1
        assert error.line <= text.count("\n") + 1
        assert f"line {error.line}, column {error.column}" in str(error)


@pytest.mark.parametrize("join", [False, True])
def test_the_generator_produces_queries_the_guard_accepts(join):
    # A differential property is only useful if many queries pass the guard.
    accepted = []

    @settings(max_examples=200, deadline=None, database=None)
    @given(guarded_queries(join=join))
    def collect(query):
        accepted.append(guard_accepts(render(query)))

    collect()
    assert sum(accepted) >= 20, f"only {sum(accepted)} of {len(accepted)} queries accepted"
