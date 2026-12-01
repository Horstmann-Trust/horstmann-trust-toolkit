"""Generic dataclass <-> JSON helpers for the programme domain model.

Kept dependency-free: Enum -> its value, date/datetime -> ISO text,
dataclasses -> dicts, containers recurse. `from_jsonable` uses the
field type hints to rebuild typed objects; unknown keys are ignored so
newer documents degrade gracefully instead of failing to open.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import typing
from enum import Enum


def to_jsonable(v):
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return {f.name: to_jsonable(getattr(v, f.name))
                for f in dataclasses.fields(v)}
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [to_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {str(k): to_jsonable(x) for k, x in v.items()}
    return v


def from_jsonable(cls, d):
    if d is None:
        return None
    origin = typing.get_origin(cls)
    if origin in (list,):
        (item_t,) = typing.get_args(cls) or (typing.Any,)
        return [from_jsonable(item_t, x) for x in d]
    if origin in (dict,):
        args = typing.get_args(cls)
        val_t = args[1] if len(args) > 1 else typing.Any
        return {k: from_jsonable(val_t, x) for k, x in d.items()}
    if origin is typing.Union:
        if d is None:
            return None
        last_exc = None
        for arg in typing.get_args(cls):
            if arg is type(None):
                continue
            try:
                return from_jsonable(arg, d)
            except (ValueError, TypeError, KeyError) as ex:
                last_exc = ex
        if last_exc:
            raise last_exc
        return d
    if isinstance(cls, type) and issubclass(cls, Enum):
        return cls(d)
    if cls is dt.date:
        return dt.date.fromisoformat(d) if isinstance(d, str) else d
    if cls is dt.datetime:
        return dt.datetime.fromisoformat(d) if isinstance(d, str) else d
    if dataclasses.is_dataclass(cls) and isinstance(d, dict):
        try:
            hints = typing.get_type_hints(cls)
        except Exception:
            hints = {f.name: f.type for f in dataclasses.fields(cls)}
        kwargs = {}
        for f in dataclasses.fields(cls):
            if f.name in d:
                kwargs[f.name] = from_jsonable(hints.get(f.name),
                                               d[f.name])
        return cls(**kwargs)
    return d
