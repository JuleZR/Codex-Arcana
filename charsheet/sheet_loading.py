"""Reuse read-only inputs only during an owner's full sheet request."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps


_inputs = ContextVar("sheet_inputs", default=None)


@contextmanager
def loading_sheet(*, enabled=True):
    token = _inputs.set({} if enabled else None)
    try:
        yield
    finally:
        _inputs.reset(token)


def is_loading_sheet():
    return _inputs.get() is not None


def clear_sheet_inputs():
    inputs = _inputs.get()
    if inputs is not None:
        inputs.clear()


def sheet_input(*, key=None):
    """Share a stable lookup across engines, never between requests."""
    def decorate(load):
        @wraps(load)
        def lookup(*args, **kwargs):
            inputs = _inputs.get()
            if inputs is None:
                return load(*args, **kwargs)
            identity = (
                key(*args, **kwargs) if key else (args, tuple(kwargs.items()))
            )
            cache_key = (load, identity)
            try:
                return inputs[cache_key]
            except TypeError:
                # Unsaved Django instances have no stable identity.
                return load(*args, **kwargs)
            except KeyError:
                pass
            result = load(*args, **kwargs)
            inputs[cache_key] = result
            return result

        return lookup
    return decorate
