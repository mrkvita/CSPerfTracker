"""Generic, reusable repository: one implementation for every table.

A `TableSpec` describes a table and how to map its rows to and from a dataclass. The repository
generates the SQL from that spec. Table and column names only ever come from the specs (constants
in this codebase, and checked to be plain identifiers); every value is passed as a parameter.
Every query is scoped by `user_id`.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Generic, TypeVar

from core.db.connection import Connector

T = TypeVar("T")

_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]*")


@dataclass(frozen=True)
class TableSpec(Generic[T]):  # noqa: UP046 (project targets Python 3.11, PEP 695 needs 3.12)
    """Describes one table. `user_id` is implicit and always part of the primary key."""

    table: str
    columns: tuple[str, ...]  # data columns, without user_id
    to_row: Callable[[T], tuple[object, ...]]  # values in `columns` order
    from_row: Callable[[sqlite3.Row], T]
    key: tuple[str, ...] = ()  # columns that, with user_id, identify a row; () = no natural key
    order_by: tuple[str, ...] = ()  # default sort; may include columns not in `columns` (rowid)
    range_column: str | None = None  # column used by `select(value_range=...)`

    def __post_init__(self) -> None:
        names = (self.table, *self.columns, *self.order_by)
        if self.range_column is not None:
            names = (*names, self.range_column)
        for name in names:
            if not _IDENTIFIER.fullmatch(name):
                raise ValueError(f"Invalid SQL identifier: {name!r}")
        if not set(self.key) <= set(self.columns):
            raise ValueError("key columns must be a subset of columns")


class Repository(Generic[T]):  # noqa: UP046
    def __init__(self, connector: Connector, spec: TableSpec[T]) -> None:
        self._connector = connector
        self._spec = spec
        columns = ", ".join(spec.columns)
        placeholders = ", ".join("?" * (len(spec.columns) + 1))  # +1 for user_id
        # S608: identifiers come from the validated TableSpec, never from user input.
        self._insert_sql = f"INSERT INTO {spec.table} (user_id, {columns}) VALUES ({placeholders})"  # noqa: S608
        self._select_sql = f"SELECT {columns} FROM {spec.table} WHERE user_id = ?"  # noqa: S608
        self._upsert_sql: str | None = None
        if spec.key:
            conflict = ", ".join(("user_id", *spec.key))
            updates = ", ".join(f"{c} = excluded.{c}" for c in spec.columns if c not in spec.key)
            self._upsert_sql = (
                f"{self._insert_sql} ON CONFLICT ({conflict}) DO UPDATE SET {updates}"
            )

    def transaction(self) -> AbstractContextManager[sqlite3.Connection]:
        """Group several calls into one atomic operation (nested use joins the outer one)."""
        return self._connector.transaction()

    def insert_many(self, user_id: str, items: Iterable[T]) -> None:
        rows = [(user_id, *self._spec.to_row(item)) for item in items]
        with self._connector.transaction() as conn:
            conn.executemany(self._insert_sql, rows)

    def upsert_many(self, user_id: str, items: Iterable[T]) -> None:
        """Insert, or update the existing row with the same key."""
        if self._upsert_sql is None:
            raise RuntimeError(f"Table {self._spec.table} has no key to upsert on")
        rows = [(user_id, *self._spec.to_row(item)) for item in items]
        with self._connector.transaction() as conn:
            conn.executemany(self._upsert_sql, rows)

    def get(self, user_id: str, *key_values: object) -> T | None:
        """The row whose key columns equal `key_values` (in `spec.key` order), or None."""
        if len(key_values) != len(self._spec.key) or not key_values:
            raise ValueError(f"Expected {len(self._spec.key)} key values")
        conditions = "".join(f" AND {column} = ?" for column in self._spec.key)
        with self._connector.transaction() as conn:
            row = conn.execute(self._select_sql + conditions, (user_id, *key_values)).fetchone()
        return None if row is None else self._spec.from_row(row)

    def select(
        self,
        user_id: str,
        *,
        value_range: tuple[str, str] | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[T]:
        """Rows in the spec's default order, optionally limited to `lo <= range_column < hi`.

        The range is half-open and compares stored text, so build the bounds with
        `date_bounds` (date columns) or `local_day_bounds` (timestamp columns).
        """
        sql = self._select_sql
        params: list[object] = [user_id]
        if value_range is not None:
            if self._spec.range_column is None:
                raise ValueError(f"Table {self._spec.table} has no range column")
            sql += f" AND {self._spec.range_column} >= ? AND {self._spec.range_column} < ?"
            params.extend(value_range)
        if self._spec.order_by:
            direction = " DESC" if descending else ""
            sql += " ORDER BY " + ", ".join(f"{c}{direction}" for c in self._spec.order_by)
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._connector.transaction() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._spec.from_row(row) for row in rows]

    def update_where(
        self, user_id: str, column: str, value: object, where_column: str, where_value: object
    ) -> int:
        """Set `column` to `value` on the user's rows where `where_column` equals `where_value`
        and `column` differs; returns how many rows changed.
        """
        for name in (column, where_column):
            if name not in self._spec.columns:
                raise ValueError(f"Unknown column: {name!r}")
        sql = (  # identifiers come from the validated TableSpec, values are parameters
            f"UPDATE {self._spec.table} SET {column} = ? "  # noqa: S608
            f"WHERE user_id = ? AND {where_column} = ? AND {column} IS NOT ?"
        )
        with self._connector.transaction() as conn:
            return conn.execute(sql, (value, user_id, where_value, value)).rowcount

    def delete_where(self, user_id: str, column: str, value: object) -> int:
        """Delete the user's rows where `column` equals `value`; returns how many."""
        if column not in self._spec.columns:
            raise ValueError(f"Unknown column: {column!r}")
        sql = f"DELETE FROM {self._spec.table} WHERE user_id = ? AND {column} = ?"  # noqa: S608
        with self._connector.transaction() as conn:
            return conn.execute(sql, (user_id, value)).rowcount
