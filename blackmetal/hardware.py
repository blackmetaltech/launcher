"""What this machine can do: its graphics cards, memory and screens, and the settings that suit it.

`detect()` asks the OS (and never fails: whatever cannot be read is left out). `recommend()` turns
what was found into one set of settings, the same keys on every OS, which `launchopts` hands to a
game. Everything that runs a command takes it from `run`, so a test can supply the output.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field

VENDORS = {"10de": "nvidia", "1002": "amd", "1022": "amd", "8086": "intel", "106b": "apple",
           "1414": "microsoft", "15ad": "vmware", "1af4": "virtio", "1234": "qemu"}
SOFTWARE = ("llvmpipe", "swiftshader", "software", "basic render", "microsoft basic", "softpipe")
QUALITIES = ("low", "medium", "high", "ultra")


@dataclass
class Gpu:
    name: str
    vendor: str = "unknown"  # nvidia | amd | intel | apple | ...
    kind: str = "unknown"  # discrete | integrated | software | unknown
    vram_mb: int = 0
    index: int = 0  # the card's place in the order the graphics API lists them: what `--gpu-index` takes

    @property
    def software(self):
        return self.kind == "software" or any(w in self.name.lower() for w in SOFTWARE)


@dataclass
class Display:
    width: int
    height: int
    refresh: float = 60.0
    scale: float = 1.0  # device pixel ratio; width and height are physical pixels
    primary: bool = False


@dataclass
class Machine:
    system: str = ""  # linux | macos | windows
    arch: str = ""
    cpu_cores: int = 1
    ram_mb: int = 0
    gpus: list = field(default_factory=list)
    displays: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**{**data, "gpus": [Gpu(**g) for g in data.get("gpus", [])],
                      "displays": [Display(**d) for d in data.get("displays", [])]})


def run(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _vendor(text):
    low = text.lower()
    for word, vendor in (("nvidia", "nvidia"), ("geforce", "nvidia"), ("quadro", "nvidia"), ("radeon", "amd"),
                         ("amd", "amd"), ("advanced micro", "amd"), ("intel", "intel"), ("apple", "apple")):
        if word in low:
            return vendor
    return "unknown"


def _kind(name, vendor, vram_mb=0, integrated_hint=None):
    low = name.lower()
    if any(w in low for w in SOFTWARE):
        return "software"
    if integrated_hint is not None:
        return "integrated" if integrated_hint else "discrete"
    if vendor == "apple":
        return "integrated"
    if vendor == "intel":
        return "discrete" if re.search(r"\barc\b.*\b[ab]\d{3}", low) else "integrated"
    if vendor == "amd" and re.search(r"\b(vega|graphics|radeon\s+\d{3}m)\b", low) and vram_mb < 2048:
        return "integrated"
    return "discrete" if vendor in ("nvidia", "amd") else "unknown"


# -- Linux -------------------------------------------------------------------
def parse_vulkaninfo(text):
    """`vulkaninfo --summary`: the cards in the order Vulkan (and so Godot's --gpu-index) counts them."""
    gpus, current = [], None
    for line in text.splitlines():
        m = re.match(r"\s*GPU(\d+):", line)
        if m:
            current = {"index": int(m.group(1))}
            gpus.append(current)
        elif current is not None:
            m = re.match(r"\s*(deviceName|deviceType|vendorID)\s*=\s*(.+)", line)
            if m:
                current[m.group(1)] = m.group(2).strip()
    out = []
    for g in gpus:
        name = g.get("deviceName", "GPU")
        kind = {"PHYSICAL_DEVICE_TYPE_DISCRETE_GPU": "discrete", "PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU": "integrated",
                "PHYSICAL_DEVICE_TYPE_CPU": "software"}.get(g.get("deviceType", ""), "unknown")
        vendor = VENDORS.get(g.get("vendorID", "").lower().replace("0x", ""), _vendor(name))
        out.append(Gpu(name, vendor, kind, 0, g["index"]))
    return out


def parse_lspci(text):
    """`lspci -mm`: display controllers only, in bus order."""
    out = []
    for line in text.splitlines():
        if not re.search(r'"(VGA compatible controller|3D controller|Display controller)', line):
            continue
        parts = re.findall(r'"([^"]*)"', line)
        if len(parts) < 3:
            continue
        vendor_name, device = parts[1], parts[2]
        name = f"{vendor_name} {device}".strip()
        vendor = _vendor(vendor_name)
        m = re.search(r"\[([0-9a-f]{4}):[0-9a-f]{4}\]", line)
        out.append(Gpu(re.sub(r"\s+", " ", name), vendor, _kind(name, vendor), 0, len(out)))
        if m and vendor == "unknown":
            out[-1].vendor = VENDORS.get(m.group(1), "unknown")
    return out


def parse_nvidia_smi(text):
    """`nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits`"""
    out = []
    for line in text.strip().splitlines():
        name, _, mem = line.rpartition(",")
        try:
            out.append((name.strip(), int(float(mem))))
        except ValueError:
            continue
    return out


def _fill_vram(gpus, system):
    """VRAM where a tool says it: nvidia-smi, or the amdgpu driver's counters."""
    if shutil.which("nvidia-smi"):
        cards = parse_nvidia_smi(run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]))
        for gpu in gpus:
            for name, mem in cards:
                if gpu.vendor == "nvidia" and (name.lower() in gpu.name.lower() or gpu.name.lower() in name.lower()):
                    gpu.vram_mb = mem
        if len(cards) == 1:
            for gpu in gpus:
                if gpu.vendor == "nvidia" and not gpu.vram_mb:
                    gpu.vram_mb = cards[0][1]
    if system == "linux":
        amd = []
        for path in sorted(_glob("/sys/class/drm/card[0-9]/device/mem_info_vram_total")):
            try:
                amd.append(int(open(path).read()) // (1 << 20))
            except (OSError, ValueError):
                pass
        amd_gpus = [g for g in gpus if g.vendor == "amd" and not g.vram_mb]
        for gpu, mb in zip(amd_gpus, amd):
            gpu.vram_mb = mb
            gpu.kind = "integrated" if mb <= 1024 and gpu.kind != "software" else "discrete"


def _glob(pattern):
    import glob
    return glob.glob(pattern)


def _linux_gpus():
    vulkan = parse_vulkaninfo(run(["vulkaninfo", "--summary"])) if shutil.which("vulkaninfo") else []
    pci = parse_lspci(run(["lspci", "-mm"])) if shutil.which("lspci") else []
    gpus = vulkan or pci
    if vulkan and pci:  # the PCI list knows the vendor and the true size class; Vulkan knows the order
        for g in vulkan:
            if g.kind == "unknown":
                for p in pci:
                    if p.vendor == g.vendor:
                        g.kind = p.kind
    return gpus


# -- Windows / macOS ---------------------------------------------------------
def parse_windows_video(text):
    """PowerShell: Get-CimInstance Win32_VideoController | Select Name,AdapterRAM,PNPDeviceID | ConvertTo-Json"""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for i, d in enumerate(data):
        name = (d.get("Name") or "GPU").strip()
        vendor = _vendor(name)
        ram = d.get("AdapterRAM") or 0
        mb = int(ram) // (1 << 20) if isinstance(ram, (int, float)) and ram > 0 else 0
        out.append(Gpu(name, vendor, _kind(name, vendor, mb), mb, i))
    return out


def parse_mac_displays(text):
    """`system_profiler SPDisplaysDataType -json`"""
    try:
        data = json.loads(text).get("SPDisplaysDataType", [])
    except (ValueError, AttributeError):
        return [], []
    gpus, displays = [], []
    for i, d in enumerate(data):
        name = d.get("sppci_model") or d.get("_name") or "GPU"
        vendor = _vendor(name) if _vendor(name) != "unknown" else _vendor(str(d.get("spdisplays_vendor", "")))
        vram = str(d.get("spdisplays_vram") or d.get("spdisplays_vram_shared") or "")
        m = re.match(r"(\d+)\s*(GB|MB)", vram)
        mb = int(m.group(1)) * (1024 if m.group(2) == "GB" else 1) if m else 0
        gpus.append(Gpu(name, vendor, "integrated" if vendor == "apple" else _kind(name, vendor, mb), mb, i))
        for screen in d.get("spdisplays_ndrvs", []):
            m = re.search(r"(\d+)\s*x\s*(\d+)", str(screen.get("_spdisplays_pixels") or screen.get("_spdisplays_resolution", "")))
            if m:
                displays.append(Display(int(m.group(1)), int(m.group(2)), 60.0, 1.0, not displays))
    return gpus, displays


def _ram_mb(system):
    try:
        if system == "linux":
            for line in open("/proc/meminfo"):
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) // 1024
        if system == "macos":
            return int(run(["sysctl", "-n", "hw.memsize"]).strip() or 0) // (1 << 20)
        if system == "windows":
            out = run(["powershell", "-NoProfile", "-Command",
                       "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"])
            return int(out.strip() or 0) // (1 << 20)
    except (OSError, ValueError):
        pass
    return 0


def parse_xrandr(text):
    out = []
    for line in text.splitlines():
        m = re.match(r"\S+ connected( primary)? (\d+)x(\d+)\+", line)
        if m:
            out.append(Display(int(m.group(2)), int(m.group(3)), 60.0, 1.0, bool(m.group(1))))
    return out


def detect(screens=None, system=None):
    """The machine. `screens` are the displays the caller already knows (the launcher asks Qt):
    a list of Display. Without them the OS is asked."""
    from . import platform as _platform
    system = system or {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    machine = Machine(system, _platform.target().split("-", 1)[1], os.cpu_count() or 1, _ram_mb(system))
    try:
        if system == "linux":
            machine.gpus = _linux_gpus()
            if not screens and shutil.which("xrandr"):
                screens = parse_xrandr(run(["xrandr", "--query"]))
        elif system == "windows":
            machine.gpus = parse_windows_video(run(["powershell", "-NoProfile", "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json"]))
        elif system == "macos":
            machine.gpus, found = parse_mac_displays(run(["system_profiler", "SPDisplaysDataType", "-json"]))
            screens = screens or found
        _fill_vram(machine.gpus, system)
    except Exception:  # detection is a nicety: never the reason a game does not start
        pass
    machine.displays = list(screens or [])
    return machine


# -- what suits it -------------------------------------------------------------
def best_gpu(machine):
    """The card to run on: a real discrete card with the most memory, else an integrated one,
    else whatever there is. Software rendering only when nothing else exists."""
    real = [g for g in machine.gpus if not g.software]
    for kind in ("discrete", "integrated", "unknown"):
        pool = [g for g in real if g.kind == kind]
        if pool:
            return max(pool, key=lambda g: (g.vram_mb, -g.index))
    return machine.gpus[0] if machine.gpus else None


def tier(machine, gpu=None):
    """low | medium | high | ultra, from the chosen card and the memory."""
    gpu = gpu or best_gpu(machine)
    if gpu is None or gpu.software:
        return "low"
    ram = machine.ram_mb or 8192
    if gpu.kind == "integrated":
        score = 0 if gpu.vendor != "apple" or ram < 16000 else 1
    else:
        vram = gpu.vram_mb or 4096
        score = 1 if vram < 3500 else 2 if vram < 7000 else 3
    if ram < 6000:
        score = 0
    if machine.cpu_cores < 4:
        score = 0
    return QUALITIES[min(score, 3)]


def recommend(machine, gpu=None):
    """One set of settings that suits the machine: the same keys everywhere.
    `resolution` is the window's size in pixels (the display's own, less on a weak card),
    `render_scale` the share of it the 3D is drawn at, `renderer` Godot's rendering method."""
    gpu = gpu or best_gpu(machine)
    quality = tier(machine, gpu)
    display = next((d for d in machine.displays if d.primary), machine.displays[0] if machine.displays else None)
    native = (display.width, display.height) if display else (1920, 1080)
    res = native
    if quality == "low" and native[0] * native[1] > 1920 * 1080:
        res = (1920, 1080) if native[0] / native[1] > 1.5 else (1440, 1080)  # keep the screen's shape
    scale = {"low": 0.75 if gpu is None or gpu.software else 1.0, "medium": 1.0, "high": 1.0, "ultra": 1.0}[quality]
    if gpu is not None and gpu.software:
        res, scale = (1280, 720), 0.75
    renderer = "gl_compatibility" if gpu is None or gpu.software else "forward_plus"
    if quality == "low" and gpu is not None and not gpu.software and gpu.kind == "integrated" and machine.system != "macos":
        renderer = "mobile"
    return {
        "gpu_index": gpu.index if gpu else None,
        "gpu_name": gpu.name if gpu else "",
        "quality": quality,
        "resolution": list(res),
        "fullscreen": True,
        "render_scale": scale,
        "msaa": {"low": 0, "medium": 2, "high": 4, "ultra": 8}[quality],
        "shadows": {"low": "off", "medium": "low", "high": "high", "ultra": "ultra"}[quality],
        "vsync": True,
        "fps_cap": int(round(display.refresh)) if display and display.refresh else 60,
        "renderer": renderer,
    }
