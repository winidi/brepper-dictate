# Third-party licenses

Brepper itself is under the GNU Affero General Public License 3.0 or later
(see LICENSE). It builds on the work of others, named here.

## Speech recognition model: Parakeet (primeLine)

Brepper downloads the speech recognition model
[flozen1981/parakeet-primeline-onnx](https://huggingface.co/flozen1981/parakeet-primeline-onnx),
an ONNX conversion of [primeline/parakeet-primeline](https://huggingface.co/primeline/parakeet-primeline)
by primeLine AI, a German fine-tune of NVIDIA's Parakeet TDT. All three are
licensed under [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).
The model is used as published; Brepper does not change it.

For other languages, and for English on slower computers, it downloads NVIDIA's own models in the ONNX form made for
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx):
[Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) and
[v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), both CC BY 4.0, and
[Parakeet 110M](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet_tdt_transducer_110m-en-36000), whose page
names no licence of its own; NVIDIA's [Parakeet 110M](https://huggingface.co/nvidia/parakeet-tdt_ctc-110m) is under CC BY 4.0.

## Word lists: Mozilla Common Voice

`words/de.txt` and `words/en.txt` were counted in the sentences of
[Mozilla Common Voice](https://github.com/common-voice/common-voice), which are in the public domain
([CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)). See `words/README.md`.

## Written-text model: Gemma 4 (optional)

The optional local model for written text is Google's Gemma 4
([google/gemma-4-E2B-it-qat-q4_0-gguf](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf)
and the sizes next to it, or the GGUF builds of [ggml-org](https://huggingface.co/ggml-org)),
downloaded only when the user asks for it, under the
[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).

The live session can speak with [Supertonic 3](https://huggingface.co/Supertone/supertonic-3)
(the int8 files made by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models)),
downloaded only when the user asks for it, under the BigScience Open RAIL-M license
(`voice/LICENSE-supertonic-3.txt`, copied next to the model). Its use restrictions apply to
whoever uses the voice; one of them asks to say that the speech is machine-made. Two short
sentences it spoke are part of the program (`voice/before_de.wav`, `voice/before_en.wav`): the
speech model gets them ahead of a single word, nobody ever hears them.

German answers can be read aloud by
[Kartoffel-TinyVoca-Small](https://huggingface.co/SebastianBodza/Kartoffel-TinyVoca-Small)
by Sebastian Bodza, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). It is not part
of the installers. Its weights were converted to ONNX files for Brepper.
The dictionary beside them was built from Wiktionary by way of
[WikiPron](https://github.com/CUNY-CL/wikipron), under CC BY-SA. German text is turned into sounds
by `dizione_de/`, the German edition of [dizione](https://github.com/n4ze3m/dizione) by n4ze3m that
comes with the voice, under the Apache License 2.0 (`dizione_de/LICENSE`).

English answers can be read aloud by [tiny-voca](https://huggingface.co/n4ze3m/tiny-voca) by n4ze3m,
under the Apache License 2.0. Its voices were designed from a description, not recorded. It is not
part of the installers either. English text is turned into sounds by `dizione_en/`, from
[dizione](https://github.com/n4ze3m/dizione) by n4ze3m, under the Apache License 2.0
(`dizione_en/LICENSE`), with the [CMU Pronouncing Dictionary](http://www.speech.cs.cmu.edu/cgi-bin/cmudict)
(its licence lies in the voice's folder).

The same small model speaks more languages, each in a pack of its own that is not part of the
installers. As their makers state it, the voices were designed from descriptions and learned from
machine-made speech; those for Dutch and Polish are volunteers who gave their recordings away, those for
Hindi two speakers of a public speech corpus. The licences lie in each voice's folder.

| Language | Voice by | License | Reading code |
|---|---|---|---|
| Spanish | [Marcos Maceo](https://huggingface.co/marcosmaceo/tiny-voca-es) | Apache 2.0 | `voca_es/`, written for Brepper |
| French | Daniel Suncost | Apache 2.0 | `voca_fr/`, written for Brepper; the dictionary in the pack is from Lexique, CC BY-SA 4.0 |
| Italian | [OfficinePixel](https://github.com/OfficinePixel/vocina) | Apache 2.0 | `voca_it/`, Apache 2.0; the word list in the pack is from Wiktionary, CC BY-SA 4.0 |
| Portuguese (Brazil) | [SemFence (Gustavo Toledo)](https://huggingface.co/semfence/tiny-voca-ptbr) | CC BY 4.0 | `voca_pt/`, Apache 2.0; the dictionary in the pack is the MFA's, CC BY 4.0 |
| Russian | [egnch](https://huggingface.co/egnch/tiny-voca-ru) | Apache 2.0 | `voca_ru/`, Apache 2.0, the parts that download were taken out; stress models from ruaccent, MIT |
| Dutch | [tetsuo](https://huggingface.co/xxy998/tiny-voca-nl) (man), [Piper voice nathalie](https://huggingface.co/rhasspy/piper-voices) (woman, Flemish) | Apache 2.0; recordings CC0 | `voca_nl/`, written for Brepper; the dictionary in the pack is from Wiktionary, CC BY-SA 4.0 |
| Polish | [Piper voices gosia and darkman](https://huggingface.co/rhasspy/piper-voices) | recordings CC0 | `voca_pl/`, written for Brepper |
| Japanese | [gachimoto](https://huggingface.co/gachimoto/tiny-voca-ja) | Apache 2.0 | `voca_ja/`, written for Brepper; the dictionary in the pack is from pyopenjtalk-plus (naist-jdic, UniDic), BSD |
| Chinese | [Eddylin03](https://huggingface.co/Eddylin03/tiny-voca-zh-warm) | Apache 2.0 | `voca_zh/`, written for Brepper with the number rules of [qora-voca-zh](https://github.com/ValueMoonLab/qora-voca-zh), Apache 2.0; words from jieba, readings from pypinyin, both MIT |
| Hindi | [Indic Tiny TTS](https://huggingface.co/sulabhkatiyar/indic-tiny-tts-hindi) by Sulabh Katiyar, trained on [Rasa](https://huggingface.co/datasets/ai4bharat/Rasa) by AI4Bharat | CC BY 4.0; vocoder Vocos MIT | `voca_hi/` from the same project, MIT; number words from AI4Bharat indic-numtowords, MIT; CMU Pronouncing Dictionary, BSD |
| Arabic (held back: its maker does not say with which system the voices were made) | [oddadmix](https://huggingface.co/oddadmix/tiny-voca-arabic-v2.1) | Apache 2.0 | `voca_ar/`, written for Brepper with the sound rules of the same project; vowel marks by [libtashkeel](https://github.com/mush42/libtashkeel), MIT |
| Turkish | [Wite Tech](https://huggingface.co/wite-tech/clarvia-tts-tiny) | Apache 2.0 | `voca_tr/`, Apache 2.0 |

## Programs and libraries in the installers

| Part | License |
|---|---|
| [PyQt6](https://www.riverbankcomputing.com/software/pyqt/) (windows and the circle) | GPL v3 |
| [Qt 6](https://www.qt.io/) | LGPL v3 |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (runs the speech model) | Apache 2.0 |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | MIT |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) (llama-server, downloaded for the optional local model) | MIT |
| [Tailscale](https://github.com/tailscale/tailscale) (`dictate-net`, the built-in private network) | BSD 3-Clause |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) / PDFium | Apache 2.0 / BSD 3-Clause |
| [Silero VAD](https://github.com/snakers4/silero-vad) v6.3 (`voice/silero_vad.onnx`: is somebody speaking) | MIT (voice/LICENSE-silero-vad.txt) |
| [PyWinRT](https://github.com/pywinrt/pywinrt) (Windows' own voices, Windows only) | MIT |
| [NumPy](https://numpy.org/) | BSD 3-Clause |
| [pynput](https://github.com/moses-palmer/pynput) | LGPL v3 |
| [Space Grotesk](https://github.com/floriankarsten/space-grotesk) (heading font) | SIL Open Font License 1.1 (fonts/OFL.txt) |

Each keeps its own license. The full texts of these and of the smaller packages they need lie in the
`licenses` folder of the installed program (`_internal/licenses`), those of the Go modules inside
`dictate-net` also in `dictatenet/THIRD_PARTY_LICENSES.txt`.

## Opensky

"Do it" takes ideas from [Opensky](https://github.com/AgentMrX/opensky): the order of the rules that ask first
(`pc_guard.py`, after `controls/cost.js`), telling a question from a task and never repeating a step that changed nothing
(`pc_agent.py`, after `local-vision.js`), common commands without a model (`pc_commands.py`, after `commands.js`) and knowing
a Store app by its id (`pc_open.py`, after `windows-apps.js`). It was written anew in Python; Opensky's licence:

```
MIT License

Copyright (c) 2026 Saad Kamal and Opensky contributors
Copyright (c) 2026 AgentMrX (changes in this edition)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Kando

Parts of `wm.py` are adapted from [Kando](https://github.com/kando-menu/kando),
the cross-platform pie menu: the choice of the desktop backend from the
platform and the session (`src/main/backends/index.ts`). Only source code is
adapted; none of Kando's icons, themes, fonts or sounds are used.

```
MIT License

Copyright (c) Simon Schneegans <code@simonschneegans.de>

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```
