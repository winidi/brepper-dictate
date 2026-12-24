"""How often does "decides itself" (live_sense.py) do the right thing? A script for a person, not run by pytest.

    python tests/always/bench.py tests/always/dev.txt [seed] [name]

Scenes of sentences are spoken by the voices of this computer, put into a room with noise, music or a television, and go
through the real chain in the time of the sound: Silero, the recognition, the rules, the model. Nothing is carried out, no
microphone, no loudspeaker. "name": the same with "Brepper, " before every command and only the name counting.
Set before:  BENCH_VOICES   the folder with "kartoffel" (German) and "voca" (English)
             BENCH_STT_DE, BENCH_STT_EN   the folders of the two recognition models (Parakeet, primeline for German and v3)
             BENCH_LLM      address and name of the local model, "http://…/v1|name"
             BENCH_CACHE    where the sounds are kept (some 100 MB)

dev.txt was used while the rules were written. sealed1.txt and sealed2.txt were each written by somebody who did not know
the rules, and each was used once, when they were done (24 December 2026). They are open now: whoever tunes needs a new one.
"""
import collections, hashlib, json, os, pickle, random, sys, time
from dataclasses import replace
from pathlib import Path
import numpy as np
sys.path[:0] = [str(Path(__file__).parents[2]), str(Path(__file__).parents[1])]
import live_judge, live_sense, live_session as ls, local_model, local_stt, pc_utterances
from live_around import Sounds
MODELS = Path(os.environ['BENCH_VOICES'])
CACHE = Path(os.environ['BENCH_CACHE'])
CACHE.mkdir(parents=True, exist_ok=True)
RATE = 16000


class MP:

    def setattr(self, a, b, c):
        setattr(a, b, c)
pc_utterances.invent(MP())


def scenes(path):
    out = []
    cur = None
    for l in open(path, encoding='utf-8'):
        l = l.strip()
        if l.startswith('@'):
            k = l[1:].split()
            cur = dict(kind=k[0], lang=k[1], front=k[2], sound=k[3], lines=[])
            out.append(cur)
        elif l.startswith('>'):
            h, w = l[1:].split('|', 1)
            cur['lines'].append(('>', h.strip(), w.strip()))
        elif l:
            s, w = l.split('|', 1)
            cur['lines'].append((s.strip(), 'no', w.strip()))
    return out
_db = {}
_asked = {}
_rec = {}


STT = {'de': 'parakeet-primeline-int8', 'en': 'parakeet-tdt-0.6b-v3-int8'}


def rec(lang):
    if lang not in _rec:
        local_stt.model_dir = lambda model='': Path(os.environ['BENCH_STT_' + lang.upper()])
        r = local_stt.LocalRecognizer(4, STT[lang])
        r.wait_ready()
        if r._recognizer is None:
            raise SystemExit(f'The recognition model for {lang} does not load.')
        _rec[lang] = r
    return _rec[lang]


def hear(sound, lang):
    """(words, log probabilities); kept by the sound"""
    key = (lang, hashlib.sha1(sound.tobytes()).hexdigest())
    if key not in _db:
        r = rec(lang)
        with r._decode_lock:
            x = r._result(sound.astype(np.float32) / 32768)
        _db[key] = (x.text.strip(), [round(float(v), 3) for v in x.ys_log_probs or [0.0]])
    return _db[key]


def keep():
    CACHE.joinpath('heard.pkl').write_bytes(pickle.dumps((_db, _asked)))
if CACHE.joinpath('heard.pkl').exists():
    _db, _asked = pickle.loads(CACHE.joinpath('heard.pkl').read_bytes())
_k = _v = None


def engines():
    global _k, _v
    if _k is None:
        import kartoffel_voice, voca_voice
        _k = kartoffel_voice.Kartoffel(MODELS / 'kartoffel')
        _v = voca_voice.Voca(MODELS / 'voca')
    return (_k, _v)


def german():
    return json.loads((MODELS / 'kartoffel' / 'voice.json').read_text(encoding='utf-8'))['voices']


def resample(x, ratio):
    """ratio>1: longer and lower"""
    n = int(len(x) * ratio)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)


def say(text, lang, voice):
    """float32 at 16 kHz, RMS of speech about 0.1; cached. voice: (name, pitch)"""
    key = hashlib.sha1(f'{lang}|{voice}|{text}'.encode()).hexdigest()[:20]
    f = CACHE / (key + '.npy')
    if f.exists():
        return np.load(f).astype(np.float32) / 32768
    k, v = engines()
    name, pitch = voice
    s, r = k.samples(text, 'kartoffel:' + name, 'de') if lang == 'de' else v.samples(text, 'voca:en:' + name, 'en')
    x = np.asarray(s, np.float32) / 32768
    k_ = np.hanning(5)
    k_ /= k_.sum()
    x = np.convolve(x, k_, 'same')
    x = resample(x, RATE / r * pitch).astype(np.float32)
    np.save(f, (np.clip(x, -1, 1) * 32767).astype(np.int16))
    return x


def voices(lang, rnd, n):
    if lang == 'de':
        return [(v, rnd.choice((0.95, 1.0, 1.0, 1.05))) for v in rnd.sample(german(), n)]
    pool = [(v, p) for v in ('F2', 'M2') for p in (0.88, 0.94, 1.0, 1.06, 1.12)]
    return rnd.sample(pool, n)


def reverb(x, rt, direct, rnd):
    """direct: share of the direct sound; a room of rt seconds."""
    n = int(rt * RATE)
    g = np.random.default_rng(rnd.randrange(1 << 30))
    h = g.standard_normal(n) * np.exp(-6.9 * np.arange(n) / n)
    h[:int(0.004 * RATE)] = 0
    h /= np.sqrt((h ** 2).sum())
    m = len(x) + n
    F = np.fft.rfft(x, m) * np.fft.rfft(h, m)
    wet = np.fft.irfft(F, m)
    out = np.zeros(m)
    out[:len(x)] = x * direct
    return (out + wet * np.sqrt(max(0, 1 - direct ** 2))).astype(np.float32)


def rms(x):
    b = np.abs(x) > 0.01
    return float(np.sqrt((x[b] ** 2).mean())) if b.any() else 1e-06


def to_db(x, db):
    return x * (10 ** (db / 20) / rms(x))


def lowpass(x, hz):
    F = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    return np.fft.irfft(F / (1 + (f / hz) ** 4), len(x)).astype(np.float32)


def highpass(x, hz):
    F = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    return np.fft.irfft(F * (f ** 2 / (f ** 2 + hz ** 2)), len(x)).astype(np.float32)
_noise = None


def noise(n, db, rnd):
    """room noise: a computer's fan and the street, long loop"""
    global _noise
    if _noise is None:
        g = np.random.default_rng(5)
        w = g.standard_normal(RATE * 30)
        F = np.fft.rfft(w)
        f = np.fft.rfftfreq(len(w), 1 / RATE)
        _noise = np.fft.irfft(F / np.maximum(f, 40) ** 0.8, len(w))
        _noise /= np.sqrt((_noise ** 2).mean())
    a = rnd.randrange(len(_noise))
    return (np.take(_noise, np.arange(a, a + n), mode='wrap') * 10 ** (db / 20)).astype(np.float32)
_music = None


def music(n, db, rnd):
    """chords, a bass and a beat: made here, no recording"""
    global _music
    if _music is None:
        L = RATE * 32
        t = np.arange(L) / RATE
        out = np.zeros(L)
        g = np.random.default_rng(3)
        for bar, root in enumerate([220, 174.6, 261.6, 196] * 4):
            a = int(bar * 2 * RATE)
            seg = slice(a, min(L, a + 2 * RATE))
            tt = t[seg] - t[a]
            for m in (1, 1.26, 1.5, 2):
                out[seg] += 0.12 * sum((np.sin(2 * np.pi * root * m * h * tt) / h for h in (1, 2, 3, 4))) * np.exp(-0.8 * tt)
            out[seg] += 0.3 * np.sin(2 * np.pi * root / 2 * tt) * np.exp(-1.5 * (tt % 0.5))
        for b in range(64):
            a = int(b * 0.5 * RATE)
            d = np.exp(-30 * np.arange(int(0.2 * RATE)) / RATE)
            out[a:a + len(d)] += (0.5 * np.sin(2 * np.pi * 60 * np.arange(len(d)) / RATE) if b % 2 == 0 else 0.25 * g.standard_normal(len(d))) * d
        _music = out / np.sqrt((out ** 2).mean())
    a = rnd.randrange(len(_music))
    return (np.take(_music, np.arange(a, a + n), mode='wrap') * 10 ** (db / 20)).astype(np.float32)
GAP = dict(table=(0.3, 3.0), phone=(0.5, 4.0), tv=(0.3, 3.0), radio=(0.3, 1.5), kids=(0.4, 3.0), self=(2.0, 12.0), reading=(0.4, 1.5), call=(0.4, 2.0), video=(0.4, 2.0))


def scene_sound(s, seed):
    """[(gap before in s, sound int16, line)] ; level in dBFS of the speech, of the room"""
    rnd = random.Random(seed)
    lang = s['lang']
    kind = s['kind']
    who = sorted({l[0] for l in s['lines']})
    vs = dict(zip(who, voices(lang, rnd, max(len(who), 1))))
    out = []
    noise_db = rnd.choice((-62, -56, -50))
    one_sided = len([w for w in who if w != '>']) == 1
    if kind == 'self' and '>' in vs and ('A' in vs):
        vs['A'] = vs['>']
    if kind == 'phone' and '>' in vs and ('A' in vs):
        vs['A'] = vs['>']
    dist = {w: rnd.choice((-4, -8, -12)) for w in who}
    for i, (w, want, text) in enumerate(s['lines']):
        x = say(text, lang, vs[w])
        if w == '>' or (kind in ('self', 'phone', 'reading', 'call') and w == 'A'):
            x = reverb(to_db(x, -24 + rnd.uniform(-4, 4)), 0.3, 0.9, rnd)
        elif kind in ('tv', 'radio'):
            x = reverb(to_db(lowpass(highpass(x, 150), 5000), -34 + rnd.uniform(-5, 5)), 0.5, 0.5, rnd)
        elif kind == 'video' or kind == 'call':
            x = reverb(to_db(lowpass(highpass(x, 200), 6000), -28 + rnd.uniform(-4, 4)), 0.3, 0.7, rnd)
        elif kind == 'phone':
            x = reverb(to_db(highpass(lowpass(x, 3400), 300), -34 + rnd.uniform(-4, 4)), 0.3, 0.7, rnd)
        else:
            x = reverb(to_db(x, -24 + dist[w] + rnd.uniform(-3, 3)), 0.5, 0.6, rnd)
        lo, hi = GAP.get(kind, (1, 2))
        gap = rnd.uniform(lo, hi)
        if kind == 'phone' and one_sided:
            gap = rnd.uniform(1.5, 12)
        if kind in ('table', 'kids') and rnd.random() < 0.08:
            gap = rnd.uniform(15, 60)
        n = len(x)
        y = x + noise(n, noise_db, rnd)
        if s['sound'] == 'music':
            y = y + music(n, -42 + rnd.uniform(-4, 6), rnd)
        out.append((60.0 if i == 0 else gap, y, (w, want, text), noise_db))
    return out


def as_int16(x):
    return (np.clip(x, -1, 1) * 32767).astype(np.int16)
B = ls.BLOCK
R = ls.RATE


class AskJudge(live_judge.Judge):

    def __init__(self):
        super().__init__({}, local_model.LocalModel(*os.environ['BENCH_LLM'].split('|')))
        self.n = 0

    def ask(self, messages, form):
        self.n += 1
        key = (messages[0]['content'], messages[1]['content'])
        if key not in _asked:
            said = super().ask(messages, form)
            if said is None:
                raise SystemExit('The model does not answer.')
            _asked[key] = said
        return _asked[key]


class Host(ls.Host):

    def __init__(self):
        self.did = []

    def do(self, heard, where):
        self.did.append((CUR[0], heard.kind, heard.words, heard.guessed))
        return ls.Deed(True, 'ok', undo=lambda: True)

    def where(self, front=None):
        return ls.Where()
CUR = [0.0]


class NoMic:

    def open(self):
        pass

    def close(self):
        pass


class Around:
    s = Sounds()

    def now(self):
        return self.s


def run(path, itself=True, name=False, seed=0, only=None, change=None, part=None, back=None, plays=None, idle=5.0):
    """-> rows: (kind, lang, want, words, heard, outcome, why, seconds)"""
    clock = [1000.0]
    host = Host()
    judge = AskJudge()
    around = Around()
    entries = []
    guesses = []
    sense = live_sense.Sense(judge, around, clock=lambda: clock[0])
    w0 = sense.weigh

    def weigh(words, signs, shown=None):
        g = w0(words, signs, shown)
        guesses.append((CUR[0], words, g, signs))
        return g
    sense.weigh = weigh
    lang = ['de']
    decoded = collections.Counter()

    def recognise(x):
        decoded['n'] += 1
        decoded['s'] += len(x) / R
        t, p = hear(x, lang[0])
        return ls.Spoken(t, float(np.exp(np.mean(p))) if p else 1.0)
    short = {l: ls.ShortWords(lambda x, l=l: recognise(x), l) for l in ('de', 'en')}
    s = ls.LiveSession({}, host, on_entry=entries.append, source=NoMic(), voice=ls.Voice(), recognise=lambda x: (lambda t: ls.Spoken(t, getattr(t, 'sure', 1.0)))(short[lang[0]](x)), clock=lambda: clock[0], threads=False, sense=sense)
    s.on_entry = lambda e: entries.append((CUR[0], e))
    o = s._sentence

    def sent(piece, *a):
        CUR[0] = piece.start
        o(piece, *a)
        CUR[0] = 1000000000000.0
    s._sentence = sent
    assert s.start(True, itself=itself)
    rows = []
    talk = 0.0
    for i, sc in enumerate(scenes(path)):
        if only and sc['kind'] not in only:
            continue
        if part and i % part[1] != part[0]:
            continue
        if name:
            sc = dict(sc, lines=[(w, h, 'Brepper, ' + t if w == '>' else t) for w, h, t in sc['lines']])
        lang[0] = sc['lang']
        rnd = random.Random(i + seed)
        around.s = Sounds(call='zoom' if sc['kind'] == 'call' else '', plays='player' if sc['sound'] != 'quiet' else '', idle=idle)
        if plays is not None:
            around.s = replace(around.s, plays=plays)
        for gap, y, (who, want, text), ndb in (change or (lambda x, sc, seed: x))(scene_sound(sc, i + seed * 1000), sc, i + seed * 1000):

            def feed(x):
                x = as_int16(x)
                n = len(x) // B
                for k in range(n):
                    clock[0] += B / R
                    s.feed(x[k * B:(k + 1) * B])
            lead = min(gap, 2.0)
            if gap > 2.0:
                clock[0] += gap - 2.0
            bg = lambda n: noise(n, ndb, rnd) + (music(n, -42, rnd) if sc['sound'] == 'music' else 0) + (back(n) if back else 0)
            feed(bg(int(lead * R)))
            a0 = s.ear.now - 0.45
            feed(y + (back(len(y)) if back else 0))
            a1 = s.ear.now - 0.25
            feed(bg(int(0.75 * R)))
            rows.append([sc['kind'], sc['lang'], who, want, text, a0, a1])
            talk += len(y) / R + min(gap, 3.0)
        clock[0] += 1.0
        feed(bg(int(1.5 * R)))
    out = []
    for k, a in enumerate(rows):
        lo = a[5]
        hi = rows[k + 1][5] if k + 1 < len(rows) else 100000000000.0
        inn = lambda t: lo <= t < hi
        did = [d[1:] for d in host.did if inn(d[0])]
        off = [e for t, e in entries if inn(t) and e.deed is not None and e.deed.offer]
        gs = [g[1:] for g in guesses if inn(g[0])]
        out.append(dict(kind=a[0], lang=a[1], who=a[2], want=a[3], text=a[4], did=did, offer=len(off) > 0, why=[(g.level, g.why, g.asked) for _, g, _ in gs], heard=[w for w, _, _ in gs], quiet=[round(min(x.quiet, 999)) for _, _, x in gs]))
    s.stop()
    keep()
    return (out, dict(judge=judge.n, decoded=dict(decoded), talk=talk))


def report(out, info, show=True):
    c = collections.Counter()
    for r in out:
        r['res'] = 'did' if r['did'] else 'maybe' if r['offer'] else 'no'
        amid = 'alone' if r['kind'] == 'alone' else 'amid'
        c['cmd ' + r['want'] + ' ' + amid if r['who'] == '>' else 'other', r['res']] += 1
        if show and (r['who'] == '>' and (r['res'] == 'no' or (r['res'] == 'maybe' and amid == 'alone' and (r['want'] == 'mild'))) or (r['who'] != '>' and r['res'] != 'no')):
            print(f"{('CMD ' if r['who'] == '>' else 'OTHER')} {r['res']:5} {r['kind']:6} | {r['text']} | {r['heard']} {r['why']} q{r['quiet']}")
    ks = sorted({k for k, _ in c})
    print(f"{'':18}{'did':>6}{'maybe':>7}{'no':>6}")
    for k in ks:
        print(f"{k:18}{c[k, 'did']:6}{c[k, 'maybe']:7}{c[k, 'no']:6}")
    n = c['other', 'did']
    h = info['talk'] / 3600
    print('hours of sound', round(h, 2), '| wrong deeds per hour', round(n / h, 1), '| maybes per hour', round(c['other', 'maybe'] / h, 1), '| pieces heard by the recognition', info['decoded'], '| model asked', info['judge'])
if __name__ == '__main__':
    a = sys.argv
    name = 'name' in a
    nums = [x for x in a[2:] if x.isdigit()]
    out, info = run(a[1], seed=int(nums[0]) if nums else 0, itself=not name, name=name)
    report(out, info)
