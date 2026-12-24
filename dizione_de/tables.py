"""Hand-written German tables that ship with the source (data/*.txt)."""

from pathlib import Path
import re

from .convert import from_text

DATA = Path(__file__).parent / "data"
_COLUMNS = re.compile(r"\t+| {2,}")
STRESS_CLASSES = frozenset(("u", "uf", "ur", "s", "ss", "si", "pf", "p"))


def rows(source):
    """Rows of a table given as a file name in data/, a path, or a text."""
    if isinstance(source, Path):
        text = source.read_text(encoding="utf-8")
    elif "\n" in source or "  " in source or "\t" in source:
        text = source
    else:
        text = (DATA / source).read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line and not line.startswith("#"):
            yield number, [column.strip() for column in _COLUMNS.split(line)]


def function_words():
    table = {}
    for number, columns in rows("function_words.txt"):
        if len(columns) not in (3, 4) or columns[1] not in STRESS_CLASSES:
            raise ValueError(f"function_words.txt line {number}: expected word, class, form[, final form]")
        table[columns[0]] = (columns[1], from_text(columns[2]), from_text(columns[3]) if len(columns) == 4 else None)
    return table


def phrases():
    table = {}
    p = DATA / "phrases.txt"
    if not p.exists():
        return table
    for number, columns in rows("phrases.txt"):
        if len(columns) not in (3, 4) or columns[1] not in STRESS_CLASSES:
            raise ValueError(f"phrases.txt line {number}: expected words, class, form[, final form]")
        forms = tuple(from_text(part) for part in columns[2].split("|"))
        table[tuple(columns[0].split())] = (columns[1], forms, from_text(columns[3]) if len(columns) == 4 else None)
    return table


def _entries(source):
    if isinstance(source, dict):
        return [(word, [word, pronunciation]) for word, pronunciation in source.items()]
    return list(rows(source))


def pronunciations(source):
    table = {}
    for where, columns in _entries(source):
        if len(columns) != 2:
            raise ValueError(f"{where}: expected word and pronunciation separated by tab or two spaces")
        if len(columns[0].split()) == 1:
            table[columns[0].lower()] = ("phones", from_text(columns[1]))
    return table


def names(source):
    table = {}
    for where, columns in _entries(source):
        words = columns[0].lower().split()
        if len(columns) != 2 or len(words) < 2:
            continue
        parts = [part.strip() for part in columns[1].split("|")]
        if len(parts) != len(words):
            raise ValueError(f"{where}: {columns[0]!r} has {len(words)} words and {len(parts)} pronunciations")
        table[tuple(words)] = tuple(("phones", from_text(part)) for part in parts)
    return table


def mapping(name):
    return {columns[0]: (columns[1] if len(columns) > 1 else "") for _, columns in rows(name)}
