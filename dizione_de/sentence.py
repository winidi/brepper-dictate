"""Clause-level German phrasing and weak function-word stress."""

from dataclasses import dataclass


@dataclass
class Unit:
    words: tuple
    phones: tuple
    stress_class: str = "content"
    final_phones: tuple = None
    keep_stress: bool = False
    attach: bool = False


def apply(units):
    """Apply German clause-level function-word stress rules."""
    if not units:
        return []
    out = list(units)
    last_index = len(out) - 1
    for i, unit in enumerate(out):
        if unit.keep_stress:
            continue
        if i == last_index and unit.stress_class == "uf" and unit.final_phones is not None:
            unit.phones = unit.final_phones
    return out


def groups(units):
    """Return spoken words as lists of (phone, stress)."""
    out = []
    for unit in units:
        if unit.attach and out:
            out[-1] = out[-1] + list(unit.phones)
        else:
            out.append(list(unit.phones))
    return [group for group in out if group]
