"""The cloud models a person can choose instead of a local one, for a computer
without a graphics card: who offers them, how they are reached, which model is
good for what, what it costs and what the provider says about the data.

A local model stays the rule. The cloud is used only when it was chosen on the
settings page ("assist_where": "cloud"), with the person's own key and after a
question that says what leaves the computer (what_leaves, cloud_agreed). There
is no way from a local model to one of these but that choice (chosen).

Every number and every statement here comes from the provider's own
documentation as of STAND; docs/cloud.md names the page for each. Prices are
US dollars per million tokens, without tax.

No Qt, no network.
"""
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from i18n import tr

STAND = "2026-12-23"
# The European Central Bank's reference rate of 22 December 2026: 1 € = 1.0690 $. Good enough for a limit.
EUR_PER_USD = 1 / 1.0690
DAY_LIMIT = 1.00                    # € a day, unless the person sets another one
# One usual task, halfway between a task of the PC control ("sort the bicycles by price") and a question to Recall ("where
# did I read that?"), measured over 61 and 71 of them (docs/cloud.md): questions to the model, tokens in and out. What a
# provider's store saves is not taken off.
TASK_CALLS, TASK_IN, TASK_OUT = 6, 8500, 550
THOUGHT = 200                       # tokens a question for a model that thinks even at its lowest; assumed, not measured


@dataclass(frozen=True)
class Model:
    """One model. body: what is sent along so that it answers at once (thinking
    off, or as low as it goes). room: tokens on top of an answer's length for a
    model that thinks all the same."""
    id: str
    name: str
    price_in: float
    price_out: float
    price_cached: float = 0.0       # reading what the provider kept of the question before; 0: no such price
    price_write: float = 0.0        # keeping it; 0: costs what reading does
    sees: bool = True
    body: dict = field(default_factory=dict)
    room: int = 0
    side: int = 1456                # the long side of a picture, in pixels: more costs more and shows no more
    note: str = ""                  # English, for tr()

    def usd(self, fresh, cached=0, written=0, out=0) -> float:
        """What a call costs. fresh: tokens of the question neither read from the store nor put there."""
        return (fresh * self.price_in + cached * (self.price_cached or self.price_in)
                + written * (self.price_write or self.price_in) + out * self.price_out) / 1e6


@dataclass(frozen=True)
class Provider:
    """dialect: "openai" (chat completions), "anthropic" (messages) or
    "gemini" (interactions); cloud_client.py speaks them."""
    key: str
    name: str
    dialect: str
    url: str
    models: tuple
    quick: str = ""                 # the model for the many small decisions
    eyes: str = ""                  # the one for pictures
    url_eu: str = ""                # the same service, worked on in the EU
    eu_first: bool = False          # that one unless the person says otherwise
    eu_factor: float = 1.0          # what it costs there
    eu_note: str = ""
    keys_at: str = ""               # where the person gets a key
    data: str = ""                  # what the provider does with what it gets, in a sentence
    usual: dict = field(default_factory=dict)       # Model.body for a model we do not know

    def model(self, name) -> Model:
        """The model by its id; one we do not know has no price here."""
        return next((m for m in self.models if m.id == name), None) or Model(name, name, 0.0, 0.0, body=dict(self.usual))


PROVIDERS = {p.key: p for p in (
    Provider(
        "openai", "OpenAI", "openai", "https://api.openai.com/v1",
        (Model("gpt-6-luna", "GPT-6 luna", 0.10, 0.50, 0.01, 0.125, body={"reasoning_effort": "none"}),
         Model("gpt-6.1-terra", "GPT-6.1 terra", 1.00, 5.00, 0.05, 1.25, body={"reasoning_effort": "none"})),
        quick="gpt-6-luna", eyes="gpt-6.1-terra",
        url_eu="https://eu.api.openai.com/v1", eu_factor=1.1,
        eu_note="Only for accounts OpenAI has approved for storage in the EU.",
        keys_at="https://platform.openai.com/api-keys",
        data="Not used for training. Kept up to 30 days against misuse, in a country OpenAI chooses."),
    Provider(
        "anthropic", "Anthropic", "anthropic", "https://api.anthropic.com/v1",
        (Model("claude-haiku-5-5", "Claude Haiku 5.5", 0.10, 0.50, 0.01, 0.125,
               body={"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}}),
         Model("claude-sonnet-5-6", "Claude Sonnet 5.6", 2.00, 10.00, 0.10, 2.50,
               body={"output_config": {"effort": "low"}}, room=1500)),
        quick="claude-haiku-5-5", eyes="claude-haiku-5-5",
        keys_at="https://platform.claude.com/settings/keys",
        data="Not used for training without your permission. Deleted after 30 days, kept in the USA until then."),
    Provider(
        "gemini", "Google Gemini", "gemini", "https://generativelanguage.googleapis.com/v1beta",
        (Model("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", 0.30, 2.50, 0.03, body={"thinking_level": "minimal"}),
         Model("gemini-helium", "Gemini Helium", 1.50, 7.50, 0.075, body={"thinking_level": "minimal"}, room=600)),
        quick="gemini-3.5-flash-lite", eyes="gemini-3.5-flash-lite",
        keys_at="https://aistudio.google.com/apikey",
        data="Not used for training in the EU, Switzerland and the UK, or with a paid account. May be stored in any "
             "country. Google allows this service for work, not for private use, and in Europe only with a paid account."),
    Provider(
        "mistral", "Mistral", "openai", "https://api.mistral.ai/v1",
        (Model("mistral-small-2603", "Mistral Small 4", 0.15, 0.60, body={"reasoning_effort": "none"}, side=1540),
         Model("mistral-large-4-0", "Mistral Large 4", 0.70, 2.10, 0.07, body={"reasoning_effort": "low"}, room=1500, side=1540)),
        quick="mistral-small-2603", eyes="mistral-small-2603",
        url_eu="https://api.eu.mistral.ai/v1", eu_first=True, eu_factor=1.1,
        keys_at="https://console.mistral.ai/api-keys",
        data="From France. Kept 30 days against misuse. Used for training unless you switch that off: at Mistral under "
             "Admin, Privacy."),
    Provider(
        "openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1",
        (Model("qwen/qwen4-35b-a3b", "Qwen4 35B", 0.06, 0.36, body={"reasoning": {"effort": "none"}},
               note="the model Brepper is tested with on its own computer"),
         Model("openai/gpt-6-luna", "GPT-6 luna", 0.10, 0.50, 0.01, 0.125, body={"reasoning": {"effort": "none"}}),
         Model("anthropic/claude-haiku-5.5", "Claude Haiku 5.5", 0.10, 0.50, 0.01, 0.125, body={"reasoning": {"effort": "none"}})),
        quick="qwen/qwen4-35b-a3b", eyes="qwen/qwen4-35b-a3b",
        url_eu="https://eu.openrouter.ai/api/v1", eu_note="Only with OpenRouter's Business plan.",
        keys_at="https://openrouter.ai/settings/keys",
        data="Passes the question on to one of many companies. Brepper asks only for those that store nothing and "
             "train on nothing."),
    Provider(
        "groq", "Groq", "openai", "https://api.groq.com/openai/v1",
        (Model("openai/gpt-oss-120b", "GPT-OSS 120B", 0.33, 0.71, 0.165, sees=False,
               body={"reasoning_effort": "low", "include_reasoning": False}, room=1000),
         Model("openai/gpt-oss-20b", "GPT-OSS 20B", 0.17, 0.36, 0.085, sees=False,
               body={"reasoning_effort": "low", "include_reasoning": False}, room=1000),
         Model("qwen/qwen3.8-27b", "Qwen 3.8 27B", 0.80, 4.00, body={"reasoning_effort": "none"},
               note="a preview, Groq may withdraw it")),
        quick="openai/gpt-oss-120b", eyes="qwen/qwen3.8-27b",
        keys_at="https://console.groq.com/keys",
        data="Not stored as a rule; up to 30 days, in the USA, when a fault or misuse is looked into."),
    Provider(
        "own", "", "openai", "", (), data="What happens to it there is up to whoever runs that server.",
        usual={"chat_template_kwargs": {"enable_thinking": False}}),
)}
ORDER = ("mistral", "anthropic", "openai", "gemini", "openrouter", "groq", "own")


def provider_name(p) -> str:
    return p.name or tr("Another address")


@dataclass
class Choice:
    """What the person chose, ready to be asked."""
    provider: Provider
    url: str
    model: Model
    eyes: Model                     # None: no pictures
    eu: bool = False
    limit: float = DAY_LIMIT

    @property
    def factor(self) -> float:
        return self.provider.eu_factor if self.eu else 1.0


def where(cfg) -> str:
    """Where the thinking happens: "here" (this computer, or what is set up in
    Brepper already), "server" (an address of the person's own) or "cloud".
    A config from before the choice existed has an address or none."""
    w = cfg.get("assist_where")
    return w if w in ("here", "server", "cloud") else "server" if (cfg.get("assist_url") or "").strip() else "here"


def in_eu(cfg, p) -> bool:
    return bool(p.url_eu) and bool((cfg.get("cloud_eu") or {}).get(p.key, p.eu_first))


def chosen(cfg) -> "Choice | None":
    """The cloud model the settings name; None: the cloud was not chosen.
    ValueError with a sentence for the person when something is missing."""
    if where(cfg) != "cloud":
        return None
    p = PROVIDERS.get(cfg.get("cloud_provider") or "")
    if p is None:
        raise ValueError(tr("No cloud provider is chosen yet. Choose one in the settings, or a model on this computer."))
    eu = in_eu(cfg, p)
    url = (p.url_eu if eu else p.url) or (cfg.get("cloud_url") or "").strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise ValueError(tr("The address of the cloud model is missing or incomplete. It begins with https://"))
    names = cfg.get("cloud_model") or {}
    names = names.get(p.key) or {} if isinstance(names, dict) else {}
    quick = (names.get("quick") or "").strip() or p.quick
    if not quick:
        raise ValueError(tr("Enter the name of the model for this address."))
    eyes = None
    if cfg.get("cloud_pictures"):
        eyes = p.model((names.get("eyes") or "").strip() or p.eyes or quick)
        eyes = eyes if eyes.sees else None
    return Choice(p, url, p.model(quick), eyes, eu, limit_of(cfg))


def limit_of(cfg) -> float:
    """€ a day. Nothing sensible there: the usual one, not none."""
    try:
        value = float(cfg.get("cloud_limit", DAY_LIMIT))
    except (TypeError, ValueError):
        return DAY_LIMIT
    return value if 0 <= value < 10000 else DAY_LIMIT


# ---------------------------------------------------------------- said to the person

def what_leaves(p, pictures=False, host="") -> str:
    """What goes to the provider, before it does so for the first time."""
    name = p.name or host or tr("this server")
    text = [tr("Your question then goes to {name}, and with it what is needed to answer: the text of the window or web "
               "page in front of you, and for Recall the few passages of pages you read that fit the question.", name=name)]
    text.append(tr("Pictures of your window go there as well.") if pictures else tr("Pictures of your window do not."))
    text.append(tr("Never sent: pages and programs for banking, payment, health, passwords, signing in and private "
                   "messages. Card numbers, codes and passwords in a text are covered up."))
    if p.data:
        text.append(tr(p.data))
    return "\n\n".join(text)


def agreed(cfg, p) -> bool:
    """Did the person say yes to this provider, and to pictures if those are on?"""
    said = cfg.get("cloud_agreed")
    said = said if isinstance(said, dict) else {}
    at = (cfg.get("cloud_url") or "").strip().rstrip("/") if p.key == "own" else ""
    return (said.get("provider") == p.key and (said.get("url") or "") == at
            and (not cfg.get("cloud_pictures") or bool(said.get("pictures"))))


def agreement(cfg, p, when) -> dict:
    """What to keep in "cloud_agreed" after a yes. when: the day, as text."""
    return {"provider": p.key, "pictures": bool(cfg.get("cloud_pictures")), "at": when,
            "url": (cfg.get("cloud_url") or "").strip().rstrip("/") if p.key == "own" else ""}


def euros(value) -> str:
    """0.004 -> "0.4 cents"; 1.5 -> "€1.50", in the person's language."""
    if value < 0.0005:
        return tr("less than 0.1 cents")
    if value < 0.995:
        return tr("{n} cents", n=_number(value * 100, 1 if value < 0.0995 else 0))
    return tr("€{n}", n=_number(value, 2))


def task_cost(model, factor=1.0) -> float:
    """€ for one usual task; 0.0 for a model whose price we do not know."""
    out = TASK_OUT + (TASK_CALLS * THOUGHT if model.room else 0)
    return model.usd(TASK_IN, out=out) * factor * EUR_PER_USD


def seconds(value) -> str:
    return _number(value, 1)


def _number(value, digits) -> str:
    import i18n
    text = f"{value:.{digits}f}"
    return text.replace(".", ",") if i18n.language() == "de" else text
