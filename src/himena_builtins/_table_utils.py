"""Utilities for the table widgets shared by the Qt and the web backends."""

from __future__ import annotations

from typing import Any, Callable

import numpy as np
from numpy.typing import NDArray


def _format_float(value, ndigits: int = 4) -> str:
    """convert string to int or float if possible"""
    if value is None:
        return "null"
    if 0.1 <= abs(value) < 10 ** (ndigits + 1) or value == 0:
        text = f"{value:.{ndigits}f}"
    else:
        text = f"{value:.{ndigits - 1}e}"

    return text


def _format_int(value) -> str:
    if value is None:
        return "null"
    return str(value)


def _format_complex(value: complex, ndigits: int = 3) -> str:
    if value != value:  # nan
        text = "nan"
    elif 0.1 <= abs(value) < 10 ** (ndigits + 1) or value == 0:
        text = f"{value.real:.{ndigits}f}{value.imag:+.{ndigits}f}j"
    else:
        text = f"{value.real:.{ndigits - 1}e}{value.imag:+.{ndigits - 1}e}j"

    return text


def _format_datetime(value):
    return str(value)


_DEFAULT_FORMATTERS: dict[int, Callable[[Any], str]] = {
    "i": _format_int,
    "u": _format_int,
    "f": _format_float,
    "c": _format_complex,
    "t": _format_datetime,
}


def format_table_value(value: Any, fmt: str) -> str:
    return _DEFAULT_FORMATTERS.get(fmt, str)(value)


def parse_string(value: str, dtype_kind: str) -> Any:
    if dtype_kind in "iu":
        return int(value)
    if dtype_kind == "f":
        return float(value)
    if dtype_kind == "b":
        return bool(value)
    if dtype_kind == "c":
        return complex(value)
    if dtype_kind == "S":
        return value.encode()
    return value


def dict_to_array(value: dict[str, str]) -> np.ndarray:
    keys = list(value.keys())
    values = list(value.values())
    max_column_length = max(len(k) for k in values)
    arr = np.zeros((max_column_length + 1, len(keys)), dtype=np.dtypes.StringDType())
    arr[0, :] = keys
    for i, column in enumerate(values):
        arr[1:, i] = column
    return arr


def array_like_to_array(value) -> np.ndarray:
    table = np.asarray(value, dtype=np.dtypes.StringDType())
    if table.ndim < 2:
        table = table.reshape(-1, 1)
    return table


def size_to_shrink(proj: NDArray[np.intp]) -> int:
    """Determine the number of rows/columns array should be shrunk to.

    >>> _num_to_shrink(np.array([4, 3, 0, 0]))  # 2
    >>> _num_to_shrink(np.array([4, 3, 6, 0]))  # 3
    >>> _num_to_shrink(np.array([4, 3]))  # 2
    """
    _len = proj.size
    for i in range(_len - 1, -1, -1):
        if proj[i] != 0:
            return i + 1
    return _len
