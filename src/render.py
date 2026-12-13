"""Render a SelectQuery back to SQL text, in the grammar of Design.md.

The round trip parse_sql(render(query)) == query is a tested property.
"""

from decimal import Decimal

from sql_ast import Aggregate, ColumnRef, Comparison, NullCheck, SelectQuery, TableRef


def render(query: SelectQuery) -> str:
    """Return one SQL statement that parses back to the same tree."""
    parts = ['SELECT DISTINCT' if query.distinct else 'SELECT']
    parts.append(', '.join(
        render_expression(item.expression) + (f' AS {item.alias}' if item.alias else '')
        for item in query.select_items
    ))
    parts.append('FROM ' + render_table(query.from_table))
    if query.join is not None:
        parts.append(f'JOIN {render_table(query.join.table)} '
                     f'ON {render_column(query.join.left)} = {render_column(query.join.right)}')
    if query.where:
        parts.append('WHERE ' + ' AND '.join(render_condition(c) for c in query.where))
    if query.group_by:
        parts.append('GROUP BY ' + ', '.join(render_column(c) for c in query.group_by))
    if query.having is not None:
        having = query.having
        parts.append(f'HAVING {render_expression(having.aggregate)} '
                     f'{having.operator} {render_literal(having.value)}')
    if query.order_by:
        parts.append('ORDER BY ' + ', '.join(
            f'{render_expression(item.expression)} {item.direction}' for item in query.order_by
        ))
    if query.limit is not None:
        parts.append(f'LIMIT {query.limit}')
    return ' '.join(parts)


def render_table(table: TableRef) -> str:
    return table.name if table.alias is None else f'{table.name} AS {table.alias}'


def render_column(column: ColumnRef) -> str:
    return column.name if column.table is None else f'{column.table}.{column.name}'


def render_expression(expression: ColumnRef | Aggregate) -> str:
    if isinstance(expression, Aggregate):
        inside = '*' if expression.column is None else render_column(expression.column)
        return f'{expression.function}({inside})'
    return render_column(expression)


def render_condition(condition: Comparison | NullCheck) -> str:
    if isinstance(condition, NullCheck):
        return f"{render_column(condition.column)} IS {'NOT ' if condition.is_not else ''}NULL"
    return f'{render_column(condition.left)} {condition.operator} {render_literal(condition.right)}'


def render_literal(value: int | float | str) -> str:
    """Strings double their apostrophes; numbers never use an exponent (1e+16)."""
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    if isinstance(value, float):
        # repr gives the shortest text that reads back as the same float;
        # Decimal writes it without exponent, and '.0' keeps it a float.
        text = format(Decimal(repr(value)), 'f')
        return text if '.' in text else text + '.0'
    return str(value)
