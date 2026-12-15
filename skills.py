"""Skills of the agents Brepper can ask, to put on the circle as entries.

A skill is a folder with a SKILL.md: a short front matter (name, description)
and the instructions the agent loads when it uses the skill. Claude Code keeps
the user's skills in ~/.claude/skills, Pi in ~/.pi/agent/skills, Hermes in
~/.hermes/skills/<category>/ and lists them on its API server too
(GET /v1/skills). Nothing here runs a skill: an entry made from one is an own
entry for that agent whose instructions ask it to use the skill (entry_for),
so the agent itself loads it.

Only this computer is read (and the bot service set up, for Hermes' list).
No Qt; sources() may take a second, so it runs in a thread.
"""
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import requests

from i18n import tr

HOME = Path.home()
MAX_DEPTH = 4                     # ~/.claude/skills/synced/<id>/<skill>/SKILL.md


def front_matter(text: str) -> dict:
    """The front matter of a SKILL.md as a dict of strings: "key: value"
    lines, quotes taken off, "key: >" or "key: |" blocks joined. Enough for
    name and description, without a YAML package in the build."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out, key, block = {}, None, []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if key and (line.startswith((" ", "\t")) or not line.strip()):
            block.append(line.strip())
            continue
        if key:
            out[key] = " ".join(b for b in block if b)
            key, block = None, []
        if ":" not in line or line.startswith((" ", "\t", "#")):
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if v in (">", "|", ">-", "|-", ">+", "|+"):
            key = k
            continue
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[k] = v
    if key:
        out[key] = " ".join(b for b in block if b)
    return out


def _skill_files(root: Path) -> list:
    """The SKILL.md files under root, sorted, at most MAX_DEPTH deep, through
    linked folders too (a skill linked in from elsewhere), not through ones
    put away (a name with a dot: Hermes' .archive)."""
    out = []
    for folder, dirs, files in os.walk(root, followlinks=True):
        depth = len(Path(folder).relative_to(root).parts)
        dirs[:] = [] if depth >= MAX_DEPTH - 1 else sorted(d for d in dirs if not d.startswith("."))
        if "SKILL.md" in files:
            out.append(Path(folder) / "SKILL.md")
    return sorted(out)


def folder_skills(root: Path, category_from_parent: bool = False) -> list:
    """The skills under root, each {"name", "description", "category"},
    sorted by name; a name once (the first found)."""
    root = Path(root)
    if not root.is_dir():
        return []
    found = {}
    for path in _skill_files(root):
        try:
            meta = front_matter(path.read_text(encoding="utf-8", errors="replace")[:8000])
        except OSError:
            continue
        name = (meta.get("name") or path.parent.name).strip()
        if not name or name in found:
            continue
        category = path.parent.parent.name if category_from_parent and path.parent.parent != root else ""
        found[name] = {"name": name, "description": (meta.get("description") or "").strip(), "category": category}
    return sorted(found.values(), key=lambda s: s["name"].lower())


def claude_skills(home: Path = HOME) -> list:
    return folder_skills(Path(home) / ".claude" / "skills")


def pi_skills(home: Path = HOME) -> list:
    return folder_skills(Path(home) / ".pi" / "agent" / "skills")


def hermes_api_skills(url: str, key: str = "", timeout: float = 3.0):
    """Hermes' own list (GET <bot address>/skills: the skills its agent
    loads, enabled only), or None when it gives none: Hermes from 2026-09-11
    to 0.23.5 answers it with an error (fixed in 0.23.6)."""
    try:
        r = requests.get(url.rstrip("/") + "/skills", timeout=timeout,
                         headers={"Authorization": f"Bearer {key}"} if key else {})
        data = r.json().get("data") if r.ok else None
    except (requests.RequestException, ValueError, AttributeError):
        return None
    if not isinstance(data, list):
        return None
    out = [{"name": str(s.get("name") or ""), "description": str(s.get("description") or ""),
            "category": str(s.get("category") or "")} for s in data if isinstance(s, dict) and s.get("name")]
    return sorted(out, key=lambda s: s["name"].lower())


def is_hermes(url: str, key: str = "", timeout: float = 1.5) -> bool:
    """Is the bot service (its …/v1 address) Hermes' API server?"""
    try:
        r = requests.get(url.rstrip("/") + "/capabilities", timeout=timeout,
                         headers={"Authorization": f"Bearer {key}"} if key else {})
        return r.ok and r.json().get("platform") == "hermes-agent"
    except (requests.RequestException, ValueError, AttributeError):
        return False


def hermes_profile(url: str) -> str:
    """The Hermes profile a bot address reaches: …/p/<profile>/v1, else "default"."""
    parts = urlparse(url).path.strip("/").split("/")
    return parts[parts.index("p") + 1] if "p" in parts[:-1] else "default"


def parse_skill_table(text: str) -> list:
    """Name and category of each row of `hermes skills list` (a table drawn
    with │ or |), the header left out."""
    out = []
    for line in text.splitlines():
        cells = [c.strip() for c in re.split(r"[│┃|]", line)]
        cells = [c for c in cells[1:-1]] if len(cells) > 2 else []
        if len(cells) < 2 or not cells[0] or cells[0] == "Name" or cells[0].endswith("…"):
            continue
        out.append({"name": cells[0], "description": "", "category": cells[1]})
    return out


def hermes_cli_skills(profile: str = "default", home: Path = None, timeout: float = 30):
    """The skills the profile loads, from Hermes itself (`hermes skills list
    --enabled-only`, on this computer), their descriptions from their
    SKILL.md; None when that does not work."""
    import agent_finder
    prog = agent_finder.hermes_program()
    if not prog:
        return None
    root = Path(home) if home else agent_finder.hermes_home()
    args = [prog] + ([] if profile == "default" else ["-p", profile]) + ["skills", "list", "--enabled-only"]
    env = dict(os.environ, COLUMNS="400", NO_COLOR="1", TERM="dumb")
    try:
        done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    listed = parse_skill_table(done.stdout)
    if not listed:
        return None
    home_skills = root / "skills" if profile == "default" else root / "profiles" / profile / "skills"
    about = {s["name"]: s["description"] for s in folder_skills(home_skills)}
    for s in listed:
        s["description"] = about.get(s["name"], "")
    return sorted(listed, key=lambda s: s["name"].lower())


def hermes_skills(cfg, home: Path = None):
    """(skills, note) when the bot service set up is Hermes, else None.
    Its own list from the API; where that fails (older Hermes) and Hermes
    runs here, from the hermes program; else none, and the note says why."""
    import hermes_profiles
    url = (cfg.get("bot_url") or "").strip()
    key = cfg.get("bot_key") or ""
    if not url or not is_hermes(url, key):
        return None
    listed = hermes_api_skills(url, key)
    if listed is None and hermes_profiles.is_local(url):
        listed = hermes_cli_skills(hermes_profile(url), home)
    if listed is None:
        return [], tr("This Hermes does not list its skills. Hermes 0.23.6 or newer does: update it there "
                      "with \"hermes update\".")
    return listed, ""


def sources(cfg, home: Path = HOME) -> list:
    """Each agent with its skills: {"target", "label", "skills", "note"}.
    target is the entry's target (pie.TARGETS); note says why there are none."""
    import claude_code
    import pi_agent
    out = []
    hermes = hermes_skills(cfg)
    if hermes is not None:
        out.append({"target": "bot", "label": "Hermes", "skills": hermes[0], "note": hermes[1]})
    elif (Path(home) / ".hermes" / "skills").is_dir():
        out.append({"target": "bot", "label": "Hermes", "skills": [], "note": tr(
            "Hermes is on this computer, but \"Ask your bot\" goes to another server. Choose Hermes in "
            "Settings > Bot to use its skills.")})
    if claude_code.enabled(cfg) or (Path(home) / ".claude" / "skills").is_dir():
        note = "" if claude_code.enabled(cfg) else tr("Switch on Claude Code in Settings > Bot to use these.")
        out.append({"target": "claude", "label": "Claude Code", "skills": claude_skills(home), "note": note})
    if pi_agent.enabled(cfg) or (Path(home) / ".pi" / "agent" / "skills").is_dir():
        note = "" if pi_agent.enabled(cfg) else tr("Switch on Pi in Settings > Bot to use these.")
        out.append({"target": "pi", "label": "Pi", "skills": pi_skills(home), "note": note})
    return out


def entry_for(target: str, skill: dict, name: str = "", output: str = "") -> dict:
    """An own entry that asks the agent to use the skill with the words.
    output: how the answer comes back (pie.OUT_*), "" for the answer window."""
    entry = {"name": name or skill["name"], "target": target, "skill": skill["name"],
             "instructions": tr("Use your skill \"{skill}\" for what follows.", skill=skill["name"])}
    if output and output != "window":
        entry["output"] = output
    return entry
