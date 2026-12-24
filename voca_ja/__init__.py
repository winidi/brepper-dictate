"""Japanese writing to sounds and accent phrases for tiny-voca-ja. Written for Brepper; no Open JTalk, no MeCab, no eSpeak.

words.py    finds the words of a sentence (the cheapest way through the dictionary, as MeCab does it) and joins them into accent phrases.
            The rules for the phrases follow njd_set_accent_phrase.c of Open JTalk (Nagoya Institute of Technology, Modified BSD) and
            openjtalk.pyx of pyopenjtalk-plus (MIT).
numbers.py  figures, counters, prices, times, dates.
sounds.py   kana to the sounds of the model, as described on the page of the voice.
The dictionary in the voice pack was made from that of pyopenjtalk-plus (naist-jdic, UniDic; BSD, see LICENSE.dictionary there)."""
