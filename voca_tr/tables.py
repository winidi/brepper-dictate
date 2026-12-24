"""The data files under data/: exceptions, place names, function words."""

from pathlib import Path

from .turkish import lower

DATA = Path(__file__).parent / "data"


def _lines(name_or_text):
    path = DATA / name_or_text if "\n" not in name_or_text and (DATA / name_or_text).exists() else None
    text = path.read_text(encoding="utf-8") if path else name_or_text
    for line in text.splitlines():
        line = line.split("#", 1)[0].rstrip() if not line.lstrip().startswith("#") else ""
        if line.strip():
            yield line


def pronunciations(source="exceptions.txt"):
    """``{word: (respelling or None, stressed syllable or None)}``. ``source`` is a
    file under data/, the text of such a table, or a dict ``{word: "respelling<TAB>stress"}``."""
    if isinstance(source, dict):
        source = "\n".join(f"{k}\t{v}" for k, v in source.items()) + "\n"
    elif isinstance(source, Path):
        source = source.read_text(encoding="utf-8")
    table = {}
    for line in _lines(source):
        parts = [p.strip() for p in line.split("\t")] if "\t" in line else line.split()
        word = lower(parts[0])
        respelling = parts[1] if len(parts) > 1 and parts[1] not in ("", "=") else None
        stress = int(parts[2]) if len(parts) > 2 and parts[2] else None
        table[word] = (respelling, stress)
    return table


def places():
    return {lower(line.strip()) for line in _lines("places.txt")}


def function_words():
    return {lower(line.strip()) for line in _lines("function_words.txt")}
