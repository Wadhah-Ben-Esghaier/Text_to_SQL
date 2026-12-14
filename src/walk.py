"""A generic iterator over the AST: every node, whatever the shape of the tree.

Code that looks for nodes of one kind (the checker looks for columns) uses
walk() instead of listing the clauses by hand, so a new clause or node kind
cannot be forgotten.
"""

from collections.abc import Iterator
from dataclasses import fields, is_dataclass


def walk(node: object) -> Iterator[object]:
    """Yield the node, then every node below it, depth first and in field order.

    Lists are walked item by item. Leaves (str, int, None, ...) are yielded too;
    the caller keeps what it needs, for example with isinstance(node, ColumnRef).
    """
    yield node
    if isinstance(node, list):
        for item in node:
            yield from walk(item)
    elif is_dataclass(node) and not isinstance(node, type):
        for field in fields(node):
            yield from walk(getattr(node, field.name))
