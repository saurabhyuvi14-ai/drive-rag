"""Remembers recent answers. The key includes the version of the stored documents,
so any change made by a sync, even in another process, makes older answers unreachable."""
from collections import OrderedDict
from threading import Lock

MAX_ANSWERS = 500
_answers, _lock = OrderedDict(), Lock()


def make_key(query: str, filters: dict, version: str) -> tuple:
    words = " ".join(query.lower().split()).rstrip("?!. ")  # "Refund policy?" and "refund  policy" are the same
    return words, tuple(sorted((field, tuple(sorted(values))) for field, values in filters.items())), version


def get(key):
    with _lock:
        if key in _answers:
            _answers.move_to_end(key)  # recently used, so it is dropped last
            return _answers[key]


def put(key, answer: dict) -> None:
    with _lock:
        _answers[key] = answer
        if len(_answers) > MAX_ANSWERS:
            _answers.popitem(last=False)


def clear() -> None:
    with _lock:
        _answers.clear()
