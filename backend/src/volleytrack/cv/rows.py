"""Rows of a Parquet file as columns that still read like a list of dicts.

A two-hour match has millions of box rows; as Python dicts they need many gigabytes.
``Rows`` keeps the columns as arrays. Selecting and grouping only copies row numbers, and
dicts exist just for the rows being looked at.
DE: Zeilen einer Parquet-Datei als Spalten, die sich wie eine Liste von Dicts lesen. Ein
Zwei-Stunden-Spiel hat Millionen Box-Zeilen; als Python-Dicts brauchen sie viele Gigabyte.
Auswählen und Gruppieren kopiert nur Zeilennummern, Dicts gibt es nur für die gerade
betrachteten Zeilen.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from volleytrack.cv.keypoints import KP_LEN

# Small row groups let a reader of a few seconds skip the rest of the file.
# DE: Kleine Row-Groups: wer wenige Sekunden liest, überspringt den Rest der Datei.
ROW_GROUP_SIZE = 50_000
_CHUNK = 4096


class Rows(Sequence):
    """Columns (arrays of equal length) seen through an optional selection of rows.

    ``kp`` is an (n, 51) float array; a row without keypoints is NaN there and None in its
    dict. DE: ``kp`` ist ein (n, 51)-Array; fehlende Punkte sind NaN, im Dict None.
    """

    __slots__ = ("_columns", "_index", "_size")

    def __init__(self, columns: dict[str, np.ndarray], index: np.ndarray | None = None) -> None:
        self._columns = columns
        self._index = index
        self._size = len(next(iter(columns.values()), ())) if index is None else len(index)

    @classmethod
    def of(cls, rows: Rows | Iterable[dict]) -> Rows:
        """``rows`` itself, or a list of dicts turned into columns."""
        if isinstance(rows, Rows):
            return rows
        rows = list(rows)
        names = dict.fromkeys(name for row in rows for name in row)
        columns: dict[str, np.ndarray] = {}
        for name in names:
            values = [row.get(name) for row in rows]
            if name == "kp":
                columns[name] = np.array(
                    [np.full(KP_LEN, np.nan) if v is None else np.ravel(v) for v in values],
                    dtype=np.float32,
                )
            elif any(v is None or isinstance(v, str) for v in values):
                columns[name] = np.array(values, dtype=object)
            else:
                columns[name] = np.asarray(values)
        return cls(columns)

    @classmethod
    def from_table(cls, table: pa.Table) -> Rows:
        columns: dict[str, np.ndarray] = {}
        for name in table.column_names:
            column = table.column(name).combine_chunks()
            if name == "kp":
                columns[name] = _keypoint_array(column)
            elif pa.types.is_string(column.type):
                # One shared string per distinct value (DE: ein String je Wert).
                coded = column.dictionary_encode()
                values = np.array(coded.dictionary.to_pylist() or [None], dtype=object)
                columns[name] = values[coded.indices.to_numpy(zero_copy_only=False)]
            else:
                columns[name] = column.to_numpy(zero_copy_only=False)
        return cls(columns)

    @classmethod
    def read(cls, path: Path, columns: list[str] | None = None) -> Rows:
        return cls.from_table(pq.read_table(path, columns=columns))

    @classmethod
    def concat(cls, parts: list[Rows], names: Iterable[str]) -> Rows:
        return cls(
            {
                name: np.concatenate([part.column(name) for part in parts])
                if parts
                else np.empty(0)
                for name in names
            }
        )

    @property
    def names(self) -> list[str]:
        return list(self._columns)

    def __contains__(self, name: object) -> bool:
        """Whether there is such a column (DE: ob es diese Spalte gibt)."""
        return name in self._columns

    def __len__(self) -> int:
        return self._size

    def column(self, name: str) -> np.ndarray:
        values = self._columns[name]
        return values if self._index is None else values[self._index]

    def take(self, selection: np.ndarray) -> Rows:
        """The rows of a boolean mask or a list of row numbers.

        DE: Die Zeilen einer Bool-Maske oder einer Liste von Zeilennummern.
        """
        selection = np.asarray(selection)
        rows = np.flatnonzero(selection) if selection.dtype == bool else selection.astype(np.int64)
        return Rows(self._columns, rows if self._index is None else self._index[rows])

    def with_columns(self, **columns: np.ndarray) -> Rows:
        """The same rows with columns added or replaced (the original stays as it is)."""
        merged = dict(self._columns)
        for name, values in columns.items():
            if self._index is None:
                merged[name] = values
            else:
                full = np.zeros(len(next(iter(self._columns.values()))), dtype=values.dtype)
                full[self._index] = values
                merged[name] = full
        return Rows(merged, self._index)

    def groups(self, name: str) -> dict:
        """Value of a column → its rows, in order of first appearance.

        DE: Wert einer Spalte → seine Zeilen, in Reihenfolge des ersten Auftretens.
        """
        if not len(self):
            return {}
        coded = pa.array(self.column(name)).dictionary_encode()
        codes = coded.indices.to_numpy()
        order = np.argsort(codes, kind="stable")
        cuts = np.flatnonzero(np.diff(codes[order])) + 1
        keys = coded.dictionary.to_pylist()
        return {key: self.take(part) for key, part in zip(keys, np.split(order, cuts), strict=True)}

    def sorted_by(self, name: str) -> Rows:
        return self.take(np.argsort(self.column(name), kind="stable"))

    def __getitem__(self, item):
        if isinstance(item, slice):
            return self.take(np.arange(len(self))[item])
        position = range(len(self))[item]
        return next(iter(self.take(np.array([position]))))

    def __iter__(self) -> Iterator[dict]:
        names = list(self._columns)
        for start in range(0, len(self), _CHUNK):
            where = (
                slice(start, start + _CHUNK)
                if self._index is None
                else self._index[start : start + _CHUNK]
            )
            values = [
                _keypoint_rows(column[where]) if name == "kp" else column[where].tolist()
                for name, column in self._columns.items()
            ]
            for row in zip(*values, strict=True):
                yield dict(zip(names, row, strict=True))


def write_parquet(table: pa.Table, path: Path) -> None:
    """Write a derived file in one step: a reader sees the old or the new one, never half.

    DE: Abgeleitete Datei in einem Schritt schreiben: Leser sehen die alte oder die neue.
    """
    tmp = path.with_suffix(".tmp")
    pq.write_table(table, tmp, row_group_size=ROW_GROUP_SIZE)
    tmp.replace(path)


def _keypoint_array(column: pa.Array) -> np.ndarray:
    """(n, 51) floats of a keypoint column, NaN where there are none."""
    out = np.full((len(column), KP_LEN), np.nan, dtype=np.float32)
    valid = column.is_valid().to_numpy(zero_copy_only=False)
    if valid.any():
        out[valid] = column.drop_null().flatten().to_numpy().reshape(-1, KP_LEN)
    return out


def _keypoint_rows(values: np.ndarray) -> list[np.ndarray | None]:
    missing = np.isnan(values[:, 0]).tolist()
    return [None if gone else row for gone, row in zip(missing, values, strict=True)]
