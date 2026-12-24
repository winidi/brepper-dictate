"""Hindi text to the letters that indic-tiny-tts reads: numbers, prices, dates, times, units and English words in Devanagari.

These files are the part of `textnorm` of indic-tiny-tts by Sulabh Katiyar that Hindi needs,
https://huggingface.co/sulabhkatiyar/indic-tiny-tts-hindi (revision 0ec9447), MIT License. Number words from AI4Bharat
indic-numtowords (MIT), day parts, units and months in part from Unicode CLDR (Unicode License v3); the word lists in the voice
pack from AI4Bharat IndicXlit (MIT) and the CMU Pronouncing Dictionary (BSD). All licences: LICENSE.text in the voice pack.
Changed for Brepper: the word lists are read from the folder of the voice pack (FOLDER) instead of from next to the code. The tables
for words of Indian languages typed in Latin letters (CC BY-SA 4.0) and the code for them are not here; the option is off.
"""
import re

FOLDER = ""         # of the voice pack; to be set before read() is used for the first time
_PHONE = re.compile(r"(?<![\w.,/-])(\+?)(\d{2,5}(?:[ -]\d{2,5}){1,4})(?![\w/]|[.,]\d)")


def _phone(m):
    """98765 43210 digit by digit, not as two numbers."""
    groups = re.findall(r"\d+", m[2])
    if not 9 <= sum(map(len, groups)) <= 13:
        return m[0]
    return ("प्लस " if m[1] else "") + ", ".join(" ".join(g) for g in groups)


def read(text):
    from .inference import normalize_for_inference
    return normalize_for_inference(_PHONE.sub(_phone, text), "hi", latin="read", reading="translit").text
