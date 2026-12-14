"""What the launcher tells a game when it starts it: the launch contract.

Every game gets, in three redundant forms (use whichever is handiest):

1. **Environment**
   - `BLACKMETAL_LAUNCHER=1`, `BLACKMETAL_LAUNCHER_VERSION`
   - `BLACKMETAL_PROFILE`: path of a JSON file holding the machine and the settings chosen for
     this game (see `profile()`). The shared game library reads this.
   - `BLACKMETAL_SAVE_DIR`: a folder that outlives updates and reinstalls, for the game's saves.
2. **Command line for Godot games** (every game whose catalogue entry says `engine: "godot"`,
   which is the default): `--gpu-index N --rendering-method M --resolution WxH --fullscreen|--windowed`,
   and after `--` the game's own: `--bm-quality=Q --bm-scale=S --bm-msaa=N --bm-shadows=S --bm-vsync=0|1 --bm-fps=N`.
3. **GPU selection for the driver**, for machines with two cards: `DRI_PRIME` (Linux, Mesa) and
   the NVIDIA offload variables, set when the chosen card is not the one the OS would pick.

The player's own choices (per game, in the launcher) win over the recommendation; `"auto"` means
"whatever suits this machine".
"""
import json
import os
from pathlib import Path

from . import VERSION
from . import hardware

DEFAULTS = {"gpu": "auto", "resolution": "auto", "fullscreen": "auto", "quality": "auto", "vsync": "auto"}
RENDERERS = ("forward_plus", "mobile", "gl_compatibility")


def resolve(machine, choice=None):
    """The settings a game starts with: the machine's recommendation with the player's choices on top.
    `choice` is a dict with the keys of DEFAULTS (missing ones are "auto")."""
    choice = {**DEFAULTS, **(choice or {})}
    gpu = None
    wanted = choice["gpu"]
    if wanted not in ("auto", None, ""):
        gpu = next((g for g in machine.gpus if str(g.index) == str(wanted) or g.name == wanted), None)
    rec = hardware.recommend(machine, gpu)
    out = dict(rec)
    if choice["quality"] in hardware.QUALITIES:
        out["quality"] = choice["quality"]
        out["msaa"] = {"low": 0, "medium": 2, "high": 4, "ultra": 8}[choice["quality"]]
        out["shadows"] = {"low": "off", "medium": "low", "high": "high", "ultra": "ultra"}[choice["quality"]]
    res = choice["resolution"]
    if isinstance(res, str) and "x" in res:
        try:
            w, h = (int(n) for n in res.lower().split("x"))
            if w >= 640 and h >= 360:
                out["resolution"] = [w, h]
        except ValueError:
            pass
    elif isinstance(res, (list, tuple)) and len(res) == 2:
        out["resolution"] = [int(res[0]), int(res[1])]
    if choice["fullscreen"] in (True, False):
        out["fullscreen"] = choice["fullscreen"]
    if choice["vsync"] in (True, False):
        out["vsync"] = choice["vsync"]
    out["chosen"] = {k: v for k, v in choice.items() if v not in ("auto", None, "")}
    return out


def default_gpu(machine):
    """The card the OS would use with no instruction: what a game gets if we say nothing."""
    boot = next((g for g in machine.gpus if g.kind == "integrated"), None) if len(machine.gpus) > 1 else None
    return boot or (machine.gpus[0] if machine.gpus else None)


def environment(machine, settings):
    """Environment variables that send a game to the chosen card on a machine with two."""
    env = {}
    if len(machine.gpus) < 2 or settings.get("gpu_index") is None:
        return env
    gpu = next((g for g in machine.gpus if g.index == settings["gpu_index"]), None)
    if gpu is None or gpu is default_gpu(machine) or machine.system != "linux":
        return env  # Windows and macOS choose through --gpu-index alone
    if gpu.vendor == "nvidia":
        env.update(__NV_PRIME_RENDER_OFFLOAD="1", __GLX_VENDOR_LIBRARY_NAME="nvidia", __VK_LAYER_NV_optimus="NVIDIA_only")
    else:
        env["DRI_PRIME"] = str(settings["gpu_index"])
    return env


def engine_args(settings):
    """Godot's own command-line options, then `--` and the game's."""
    args = []
    if settings.get("gpu_index") is not None:
        args += ["--gpu-index", str(settings["gpu_index"])]
    if settings.get("renderer") in RENDERERS:
        args += ["--rendering-method", settings["renderer"]]
    w, h = settings["resolution"]
    args += ["--resolution", f"{w}x{h}", "--fullscreen" if settings["fullscreen"] else "--windowed"]
    args += ["--", f"--bm-quality={settings['quality']}", f"--bm-scale={settings['render_scale']}",
             f"--bm-msaa={settings['msaa']}", f"--bm-shadows={settings['shadows']}",
             f"--bm-vsync={int(bool(settings['vsync']))}", f"--bm-fps={settings['fps_cap']}"]
    return args


def profile(machine, settings, slug, save_dir):
    return {"schema": 1, "launcher": VERSION, "game": slug, "machine": machine.to_dict(),
            "settings": {k: v for k, v in settings.items()}, "save_dir": str(save_dir)}


def save_dir(home, slug):
    """Where a game keeps saves that survive its own updates, uninstall and reinstall."""
    return Path(home) / "saves" / slug


def prepare(cmd, machine, home, slug, choice=None, engine="godot", base_env=None):
    """(command, environment) for a game: `cmd` with the engine's options added and the contract in
    the environment. Writes the profile file the shared library reads."""
    settings = resolve(machine, choice)
    folder = save_dir(home, slug)
    profile_path = Path(home) / "profiles" / f"{slug}.json"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = profile_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(profile(machine, settings, slug, folder), indent=2))
        os.replace(tmp, profile_path)
    except OSError:
        pass  # a game that cannot read a profile starts with its own defaults
    env = dict(base_env if base_env is not None else os.environ)
    env.update(BLACKMETAL_LAUNCHER="1", BLACKMETAL_LAUNCHER_VERSION=VERSION,
               BLACKMETAL_PROFILE=str(profile_path), BLACKMETAL_SAVE_DIR=str(folder))
    env.update(environment(machine, settings))
    cmd = list(cmd)
    if engine == "godot":
        user_args = []
        if "--" in cmd:  # keep the arguments the catalogue already gave the game
            i = cmd.index("--")
            cmd, user_args = cmd[:i], cmd[i + 1:]
        extra = engine_args(settings)
        j = extra.index("--")
        cmd += extra[:j] + ["--"] + extra[j + 1:] + user_args
    return cmd, env, settings
