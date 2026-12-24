"""clarvia-phonemizer: Turkish text to phonemes for tiny-voca.

Text rules for everything Clarvia says on the phone (numbers, dates, money,
phone and tesisat numbers, addresses, codes), Turkish letter-to-phone rules,
and stress rules. Same interface as dizione (``pieces``, ``phonemize``,
``identity``), so tiny-voca's "own" front end can use it unchanged.

    import clarvia_phonemizer
    print(clarvia_phonemizer.phonemize("Tesisat numaranız 04815162, borcunuz 1.250,50 TL."))
"""

import hashlib
import json
from pathlib import Path

from .symbols import Phonemized, SYMBOLS, tokenize

__version__ = "0.1.0"
VERSION = 1          # token-convention version recorded by models trained on the output
_default = None


def get():
    """The phonemizer, loaded once."""
    global _default
    if _default is None:
        from .engine import Phonemizer
        _default = Phonemizer()
    return _default


def reset():
    global _default
    _default = None


def normalize(text):
    """Text -> the Turkish words it is read as (spellings in [ ], root boundaries as +)."""
    return get().said(text)


def pieces(text):
    """``(True, mark)`` for punctuation and ``(False, words)`` for text, in order."""
    return get().pieces(text)


def phonemize(text):
    """Text -> ``Phonemized`` (symbols, ids, stress)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must not be empty")
    return tokenize(pieces(text))


def identity():
    """Version, data tables and code, hashed: record the fingerprint next to anything
    derived from the output so tokens from two builds are never mixed."""
    from .tables import DATA
    tables = hashlib.sha256()
    for path in sorted(DATA.glob("*.txt")):
        tables.update(path.name.encode())
        tables.update(path.read_bytes())
    code = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        code.update(path.name.encode())
        code.update(path.read_bytes())
    parts = {"version": VERSION, "tables": tables.hexdigest(), "code": code.hexdigest(), "symbols": list(SYMBOLS)}
    fingerprint = hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {**parts, "fingerprint": fingerprint}


__all__ = ["Phonemized", "phonemize", "pieces", "normalize", "identity", "get", "reset", "tokenize", "VERSION", "SYMBOLS"]
