"""Check a parsed query against the database schema, without opening the database.

Two kinds of rules: the names (tables, columns, aliases) and the place of the
aggregates (COUNT, SUM, AVG), so that what the guard accepts SQLite executes.
"""

from dataclasses import fields

from sql_ast import Aggregate, ColumnRef, Comparison, SelectQuery, TableRef
from walk import walk


class CheckError(ValueError):
    """Raised when a well-formed query uses names or aggregates that SQLite would refuse."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__('\n'.join(problems))


def check(query: SelectQuery, schema: dict[str, list[str]]) -> list[str]:
    """Return the problems found in the query; an empty list means that its names are valid."""
    tables = [query.from_table]
    if query.join is not None:
        tables.append(query.join.table)

    # SQLite ignores case in names, so every comparison is done in lower case.
    real_names = {name.lower(): name for name in schema}
    problems = [
        f"Unknown table '{table.name}'. Existing tables: {', '.join(schema)}."
        for table in tables
        if table.name.lower() not in real_names
    ]
    if problems:
        # Without the right tables, messages about columns would be misleading.
        return list(dict.fromkeys(problems))

    columns = [(table, schema[real_names[table.name.lower()]]) for table in tables]
    aliases = {item.alias.lower() for item in query.select_items if item.alias is not None}

    for item in query.select_items:
        problems += _check_column(_column_of(item.expression), columns)

    # Outside the SELECT list, a name can also be an alias: SELECT COUNT(*) AS n ... ORDER BY n.
    for column in _columns_after_select(query):
        problems += _check_column(column, columns, aliases)

    for order_item in query.order_by or []:
        expression = order_item.expression
        # ORDER BY looks at the aliases first, even if a column has the same name.
        if isinstance(expression, ColumnRef) and expression.table is None and expression.name.lower() in aliases:
            continue
        problems += _check_column(_column_of(expression), columns, aliases)

    if not problems:
        # Aggregate messages only make sense once every name is known.
        problems += _check_aggregates(query, columns)

    # The same wrong name is often used in several clauses: report it once.
    return list(dict.fromkeys(problems))


def _check_aggregates(query: SelectQuery, tables: list[tuple[TableRef, list[str]]]) -> list[str]:
    """Return the problems with misplaced aggregates (SQLite would refuse them)."""
    problems = []
    select_has_aggregate = any(isinstance(item.expression, Aggregate) for item in query.select_items)

    # HAVING filters groups. SQLite accepts it without GROUP BY only on an aggregate
    # query, and only since 3.39: requiring GROUP BY keeps the rule simple and portable.
    if query.having is not None and not query.group_by:
        problems.append(
            f"HAVING {_aggregate_text(query.having.aggregate)} needs a GROUP BY clause. "
            "Add GROUP BY with the column that forms the groups, or use WHERE to filter rows."
        )

    # Without GROUP BY and without an aggregate in SELECT, the query returns one row
    # per table row: an aggregate in ORDER BY has nothing to aggregate.
    if not query.group_by and not select_has_aggregate:
        for order_item in query.order_by or []:
            if isinstance(order_item.expression, Aggregate):
                problems.append(
                    f"ORDER BY {_aggregate_text(order_item.expression)} needs a GROUP BY clause "
                    "or an aggregate in SELECT. Add GROUP BY, or sort by a column."
                )

    # An alias of an aggregate holds an aggregated value: SQLite refuses it before
    # grouping (WHERE, GROUP BY) and inside another aggregate. A real column with
    # the same name wins over the alias, so it is not concerned.
    aggregate_aliases = {item.alias.lower(): _aggregate_text(item.expression)
                         for item in query.select_items
                         if item.alias is not None and isinstance(item.expression, Aggregate)}
    column_names = {name.lower() for _, names in tables for name in names}

    def uses_aggregate_alias(column: ColumnRef | None) -> str | None:
        if (column is not None and column.table is None and column.name.lower() not in column_names
                and column.name.lower() in aggregate_aliases):
            return aggregate_aliases[column.name.lower()]
        return None

    for clause, column in (
        [('WHERE', condition.left if isinstance(condition, Comparison) else condition.column)
         for condition in query.where or []]
        + [('GROUP BY', column) for column in query.group_by or []]
    ):
        aggregate = uses_aggregate_alias(column)
        if aggregate is not None:
            problems.append(
                f"'{column.name}' is the alias of {aggregate}, an aggregate: it cannot be used in {clause}. "
                + ("Use HAVING with the aggregate to filter groups." if clause == 'WHERE'
                   else "Group by a column of the table.")
            )

    aggregates = [item.expression for item in query.select_items if isinstance(item.expression, Aggregate)]
    aggregates += [item.expression for item in query.order_by or [] if isinstance(item.expression, Aggregate)]
    if query.having is not None:
        aggregates.append(query.having.aggregate)
    for aggregate in aggregates:
        inner = uses_aggregate_alias(aggregate.column)
        if inner is not None:
            problems.append(
                f"'{aggregate.column.name}' is the alias of {inner}: an aggregate cannot contain "
                f"another one, as in {_aggregate_text(aggregate)}. Use a column of the table."
            )
    return problems


def _aggregate_text(aggregate: Aggregate) -> str:
    """Return an aggregate as written in SQL, for messages: COUNT(*), SUM(a.Total)."""
    if aggregate.column is None:
        return f"{aggregate.function}(*)"
    column = aggregate.column
    name = column.name if column.table is None else f"{column.table}.{column.name}"
    return f"{aggregate.function}({name})"


def _column_of(expression: ColumnRef | Aggregate) -> ColumnRef | None:
    """Return the column inside an expression (None for COUNT(*))."""
    return expression.column if isinstance(expression, Aggregate) else expression


def _columns_after_select(query: SelectQuery) -> list[ColumnRef]:
    """Return the columns used in every clause except SELECT and ORDER BY.

    Today: JOIN, WHERE, GROUP BY and HAVING. SELECT and ORDER BY have their own
    rules in check(); every other clause, including one added later, is walked.
    """
    clauses = [getattr(query, field.name) for field in fields(query)
               if field.name not in _CLAUSES_CHECKED_APART]
    return [node for node in walk(clauses) if isinstance(node, ColumnRef)]


# The clauses that check() handles itself, with their own rules about aliases.
_CLAUSES_CHECKED_APART = frozenset({'select_items', 'order_by'})


def _check_column(
    column: ColumnRef | None,
    tables: list[tuple[TableRef, list[str]]],
    aliases: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    """Return the problem found for one column, in a list (empty if the column is valid)."""
    if column is None:
        return []

    if column.table is not None:
        # Once a table has an alias, only the alias can be used as a prefix.
        visible = [table.alias or table.name for table, _ in tables]
        tables = [(table, names) for table, names in tables
                  if (table.alias or table.name).lower() == column.table.lower()]
        if not tables:
            return [f"Unknown table or alias '{column.table}' in '{column.table}.{column.name}'. "
                    f"Available here: {', '.join(visible)}."]

    matches = [table for table, names in tables if column.name.lower() in [name.lower() for name in names]]
    if len(matches) == 1:
        return []
    if len(matches) > 1:
        owners = ' and '.join(table.name for table in matches)
        return [f"Ambiguous column '{column.name}': it exists in {owners}. Add a table name or alias before it."]
    if column.table is None and column.name.lower() in aliases:
        return []
    existing = '; '.join(f"{table.name} has {', '.join(names)}" for table, names in tables)
    return [f"Unknown column '{column.name}'. {existing}."]
