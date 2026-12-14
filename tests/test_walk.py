"""walk(): one generic iterator over the AST, used by the checker (Design.md, Design patterns)."""

import sys
import unittest
from dataclasses import dataclass
from pathlib import Path


TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR.parent / 'src'))
sys.path.insert(0, str(TESTS_DIR))

from checker import _columns_after_select, check
from parser import parse_sql
from sql_ast import (Aggregate, ColumnRef, Comparison, HavingCondition, JoinClause, SelectItem,
                     SelectQuery, TableRef)
from test_grammar_extensions import REFERENCE_QUERIES
from walk import walk


def columns_listed_by_hand(query: SelectQuery) -> list[ColumnRef | None]:
    """The clause-by-clause enumeration the checker used before walk() (the oracle)."""
    found = []
    if query.join is not None:
        found += [query.join.left, query.join.right]
    for condition in query.where or []:
        found.append(condition.left if isinstance(condition, Comparison) else condition.column)
    found += query.group_by or []
    if query.having is not None:
        found.append(query.having.aggregate.column)
    return [column for column in found if column is not None]


@dataclass
class Or:
    """A clause the checker has never heard of, as OR will be one day."""
    left: Comparison
    right: Comparison


class WalkTests(unittest.TestCase):
    def test_yields_every_node_depth_first(self):
        query = SelectQuery([SelectItem(ColumnRef('Name'))], TableRef('Artist'))
        kinds = [type(node).__name__ for node in walk(query)]
        self.assertEqual(kinds[:4], ['SelectQuery', 'list', 'SelectItem', 'ColumnRef'])
        self.assertIn('TableRef', kinds)

    def test_goes_through_lists_and_nested_nodes(self):
        having = HavingCondition(Aggregate('SUM', ColumnRef('Total', 'i')), '>', 10)
        join = JoinClause(TableRef('Invoice', 'i'), ColumnRef('CustomerId', 'c'),
                          ColumnRef('CustomerId', 'i'))
        columns = [node for node in walk([join, having]) if isinstance(node, ColumnRef)]
        self.assertEqual(columns, [ColumnRef('CustomerId', 'c'), ColumnRef('CustomerId', 'i'),
                                   ColumnRef('Total', 'i')])

    def test_finds_the_same_columns_as_the_hand_written_enumeration(self):
        for number, sql in enumerate(REFERENCE_QUERIES, 1):
            with self.subTest(reference=number):
                query = parse_sql(sql)
                self.assertEqual(_columns_after_select(query), columns_listed_by_hand(query))

    def test_checker_sees_columns_of_a_clause_it_does_not_know(self):
        query = parse_sql("SELECT Name FROM Artist")
        query.where = [Or(Comparison(ColumnRef('Name'), '=', 'AC/DC'),
                          Comparison(ColumnRef('Nom'), '=', 'Queen'))]
        problems = check(query, {'Artist': ['ArtistId', 'Name']})
        self.assertEqual(len(problems), 1)
        self.assertIn("Unknown column 'Nom'", problems[0])


if __name__ == '__main__':
    unittest.main()
