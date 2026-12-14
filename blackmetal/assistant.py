"""The AI assistant: the player asks, in words, for the launcher to look different, to add a game, or to
install and manage some game it has never heard of. The assistant researches (it may read web pages
and GitHub releases), then *proposes* changes. It never applies one: the player reads each proposal
and approves it (see `mods`).

The model is the player's own: a key they type into the launcher's settings (or an
`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` in the environment). Nothing is sent anywhere until they ask.

Protocol with the model, provider-neutral: every reply is one JSON object, one of
    {"tool": "http_get", "url": "https://..."}
    {"tool": "github_releases", "repo": "owner/name"}
    {"tool": "list_mods"}   {"tool": "read_plugin", "name": "..."}
    {"propose": {"kind": "theme"|"game"|"plugin", ...}, "why": "one sentence"}
    {"final": "what was done, in a few words"}
so it works with any chat model, with or without native tool calling.
"""
import ipaddress
import json
import os
import re
import socket
import stat
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from . import NAME, VERSION
from . import mods as _mods

MAX_STEPS = 12
MAX_FETCH = 400_000  # bytes of a page the model gets to read
PROVIDERS = {
    "anthropic": {"url": "https://api.anthropic.com/v1/messages", "model": "claude-sonnet-5-5", "env": "ANTHROPIC_API_KEY"},
    "openai": {"url": "https://api.openai.com/v1/chat/completions", "model": "gpt-4.1", "env": "OPENAI_API_KEY"},
    "custom": {"url": "", "model": "", "env": "BLACKMETAL_LLM_KEY"},  # any OpenAI-compatible server (a local one too)
}


class AssistantError(RuntimeError):
    pass


# -- the player's key and model -------------------------------------------------------------
class Secrets:
    """`llm.json` in the launcher's folder, readable by its owner only."""

    def __init__(self, home):
        self.path = Path(home) / "llm.json"

    def load(self):
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, provider, model, key, url=""):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name("llm.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(fd, "w") as f:
            json.dump({"provider": provider, "model": model, "key": key, "url": url}, f)
        os.replace(tmp, self.path)

    def config(self):
        data = self.load()
        provider = data.get("provider") if data.get("provider") in PROVIDERS else "anthropic"
        base = PROVIDERS[provider]
        key = data.get("key") or os.environ.get(base["env"], "")
        return {"provider": provider, "model": data.get("model") or base["model"], "key": key,
                "url": data.get("url") or base["url"]}


# -- talking to a model ------------------------------------------------------------------------
def chat(config, system, messages, timeout=120):
    """One reply from the model: text. `messages` is [{"role": "user"|"assistant", "content": str}]."""
    if not config.get("key") and config["provider"] != "custom":
        raise AssistantError("No API key yet: add one in the assistant's settings.")
    if config["provider"] == "anthropic":
        body = {"model": config["model"], "max_tokens": 8000, "system": system, "messages": messages}
        headers = {"x-api-key": config["key"], "anthropic-version": "2023-06-01"}
    else:
        body = {"model": config["model"], "messages": [{"role": "system", "content": system}] + messages}
        headers = {"Authorization": f"Bearer {config['key']}"} if config.get("key") else {}
    request = Request(config["url"], json.dumps(body).encode(),
                      {"Content-Type": "application/json", "User-Agent": f"{NAME}-launcher/{VERSION}", **headers})
    try:
        with urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read())
    except Exception as e:
        detail = ""
        if hasattr(e, "read"):
            try:
                detail = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass
        raise AssistantError(f"The model could not be reached: {e} {detail}".strip()) from None
    try:
        if config["provider"] == "anthropic":
            return "".join(b.get("text", "") for b in data["content"])
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise AssistantError("The model's answer was not in the expected shape.") from None


# -- the assistant's hands: what it may look at -----------------------------------------------------
def safe_url(url):
    """https only, and never this computer or its network: a model reading a page must not be a way in."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise AssistantError("Only https addresses can be read.")
    try:
        for info in socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise AssistantError(f"{parsed.hostname} is not a public address.")
    except socket.gaierror as e:
        raise AssistantError(f"{parsed.hostname} was not found: {e}") from None
    return url


def http_get(url, timeout=20):
    """The start of a page as text (HTML tags stripped), for the model to read."""
    safe_url(url)
    request = Request(url, headers={"User-Agent": f"{NAME}-launcher/{VERSION}", "Accept": "text/html,application/json,*/*"})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_FETCH)
        kind = response.headers.get("Content-Type", "")
    text = raw.decode("utf-8", "replace")
    if "html" in kind:
        text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text)
        text = re.sub(r"(?s)<a\b[^>]*href=\"([^\"]*)\"[^>]*>(.*?)</a>", r"\2 <\1>", text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"[ \t\r\f]+", " ", text)
        text = re.sub(r"\n\s*\n+", "\n", text)
    return text[:60_000]


def github_releases(repo, fetch=None):
    """The latest releases of owner/name with their downloadable files, sizes and (when GitHub says) digests."""
    if not re.match(r"^[\w.-]+/[\w.-]+$", repo):
        raise AssistantError("A repository is owner/name.")
    url = f"https://api.github.com/repos/{repo}/releases?per_page=4"
    data = json.loads((fetch or (lambda u: http_get(u)))(url))
    out = []
    for rel in data if isinstance(data, list) else []:
        out.append({"tag": rel.get("tag_name"), "prerelease": rel.get("prerelease"), "assets": [
            {"name": a.get("name"), "url": a.get("browser_download_url"), "size": a.get("size"),
             "sha256": (a.get("digest") or "").removeprefix("sha256:") or None}
            for a in rel.get("assets", [])]})
    return out


SYSTEM = """You are the assistant inside the BLACKMETAL launcher, a desktop program that installs, updates and starts games.
The player talks to you to change the launcher or to add games. You cannot change anything yourself: you PROPOSE
changes and the player approves each one after reading it.

Reply with exactly one JSON object per turn, no prose around it, in one of these forms:
 {"tool":"http_get","url":"https://..."}           read a web page (text)
 {"tool":"github_releases","repo":"owner/name"}    a GitHub project's latest releases and their files
 {"tool":"list_mods"}                              what has been changed already
 {"tool":"read_plugin","name":"..."}               the source of an installed plugin
 {"propose":{...},"why":"one sentence"}            a change for the player to approve (you may propose several, one per turn)
 {"final":"a short plain summary for the player"}  you are done

Proposals:
 theme:  {"kind":"theme","colours":{"night":"#000000","bone":"#ece6da","ash":"#a39e94","raised":"#14120f","fault":"#ff6b5e"}}
         (any subset; night = background, bone = text, ash = quiet text, raised = panels, fault = errors; text must stay readable)
 game:   {"kind":"game","entry":{"slug":"lower-case-dashes","title":"Name","accent":"#rrggbb","note":"one line",
          "teaches":"Kicker: what it is","builds":{"linux-x86_64":{"version":"1.2.3","url":"https://...","sha256":"64 hex or omit","exec":["relative/path/to/start"]},
          "windows-x86_64":{...},"macos-arm64":{...},"macos-x86_64":{...},"linux-arm64":{...}}}}
         Targets are <linux|macos|windows>-<x86_64|arm64>. url must be a direct https download of a .zip, .tar.*, or a single
         executable/AppImage; exec is the start command relative to the unpacked folder (a single downloaded file keeps its name).
         Use real asset URLs from github_releases or the project's page, never guess one. Give sha256 only when the source states it.
         Include every platform the project actually ships. Leave out what it does not ship.
 plugin: {"kind":"plugin","name":"snake_case","source":"def register(controller): ..."}  Python run at start-up; use only when a theme or
         game entry cannot do the job. `controller` is blackmetal.app.Controller (see its methods: install, start, stop, settings, mods, ...).
Be brief. Prefer the smallest change. If you cannot find a real download, say so in final instead of inventing one."""


class Assistant:
    """One conversation. `ask` is a function (system, messages) -> text (the model; replaceable in tests),
    `tools` maps a tool name to a function of its arguments."""

    def __init__(self, ask, mods, context="", tools=None):
        self.ask, self.mods, self.context = ask, mods, context
        self.tools = {"http_get": lambda a: http_get(a["url"]),
                      "github_releases": lambda a: github_releases(a["repo"]),
                      "list_mods": lambda a: self.mods.listing(),
                      "read_plugin": lambda a: self.mods.source(str(a.get("name", "")))}
        self.tools.update(tools or {})
        self.messages = []
        self.proposals = []  # checked changes, waiting for the player

    def run(self, request, on_event=lambda kind, text: None):
        """Work on the request until the model is done. Returns its final words; `self.proposals` holds what to approve."""
        first = f"{self.context}\n\nThe player asks: {request}" if not self.messages else request
        self.messages.append({"role": "user", "content": first})
        for _ in range(MAX_STEPS):
            reply = self.ask(SYSTEM, self.messages)
            self.messages.append({"role": "assistant", "content": reply})
            action = parse_action(reply)
            if action is None:
                self.messages.append({"role": "user", "content": "Reply with exactly one JSON object, nothing else."})
                continue
            if "final" in action:
                on_event("final", str(action["final"]))
                return str(action["final"])
            if "propose" in action:
                try:
                    change = self.mods.check(action["propose"])
                    self.proposals.append({"change": change, "why": str(action.get("why", ""))})
                    on_event("proposal", str(action.get("why", "")))
                    result = "Proposal recorded; the player will decide. Continue or finish."
                except _mods.ModError as e:
                    on_event("note", f"A proposal was refused: {e}")
                    result = f"That proposal was refused: {e}. Fix it and propose again, or finish."
                self.messages.append({"role": "user", "content": result})
                continue
            name = action.get("tool")
            if name not in self.tools:
                self.messages.append({"role": "user", "content": f"Unknown tool {name!r}."})
                continue
            on_event("tool", f"{name} {action.get('url') or action.get('repo') or action.get('name') or ''}".strip())
            try:
                out = self.tools[name](action)
                out = out if isinstance(out, str) else json.dumps(out, indent=1)
            except Exception as e:
                out = f"Error: {e}"
            self.messages.append({"role": "user", "content": f"Result of {name}:\n{out[:60_000]}"})
        return "I ran out of steps before finishing; what I found is in the proposals."


def parse_action(text):
    """The first JSON object in a model's reply, which may wear a code fence or a sentence."""
    text = text.strip()
    for candidate in (text, *re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)):
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text[start:])
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
        start = text.find("{", start + 1)
    return None


def context_for(controller):
    """What the model is told about this launcher before the first question."""
    games = [f"{i.slug} ({'installed' if i.playable() else 'not installed'})" for i in controller.items()]
    machine = controller.machine()
    return (f"Launcher {VERSION}. This computer: target {controller.target}, {machine.ram_mb // 1024} GB RAM, "
            f"GPUs: {', '.join(g.name for g in machine.gpus) or 'unknown'}.\n"
            f"Games listed: {', '.join(games)}.\nMods: {json.dumps(controller.mods.listing())}")
