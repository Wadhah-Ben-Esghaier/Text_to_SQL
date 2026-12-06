"""Check the names of a parsed query against the database schema, without opening the database."""

from sql_ast import Aggregate, ColumnRef, Comparison, SelectQuery, TableRef


class CheckError(ValueError):
    """Raised when a well-formed query uses tables or columns that do not fit the schema."""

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

    # The same wrong name is often used in several clauses: report it once.
    return list(dict.fromkeys(problems))


def _column_of(expression: ColumnRef | Aggregate) -> ColumnRef | None:
    """Return the column inside an expression (None for COUNT(*))."""
    return expression.column if isinstance(expression, Aggregate) else expression


def _columns_after_select(query: SelectQuery) -> list[ColumnRef | None]:
    """Return the columns used in JOIN, WHERE, GROUP BY and HAVING."""
    found = []
    if query.join is not None:
        found += [query.join.left, query.join.right]
    for condition in query.where or []:
        found.append(condition.left if isinstance(condition, Comparison) else condition.column)
    found += query.group_by or []
    if query.having is not None:
        found.append(query.having.aggregate.column)
    return found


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
