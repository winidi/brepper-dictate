"""Chinese (Mandarin) characters to initials and finals with their tone, as tiny-voca-zh-warm wants them. No jieba, no pypinyin, no eSpeak.

numbers.py  ValueMoonLab, https://github.com/ValueMoonLab/qora-voca-zh, Apache 2.0 (there: zh_tn.py): numbers, prices, dates,
            units in characters. One change: a number is read digit by digit only right after words like 密码 or 电话.
words.py    written for Brepper. How a syllable is taken apart and how 一, 不 and two third tones change follows zh_text.py of
            https://github.com/xiaoliukuailiu/tiny-voca-zh (Apache 2.0) with the correction that comes with the voice.
The lexicon in the voice pack was made from the word list of jieba and the readings of pypinyin (both MIT)."""
