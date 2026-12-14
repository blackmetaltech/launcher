"""Hardware detection, the recommended settings and the launch contract. No GPU needed: the
OS's output is supplied as text."""
import json
import tempfile
import unittest
from pathlib import Path

from blackmetal import hardware as hw, launchopts

VULKAN = """
GPU0:
	apiVersion         = 1.3.250
	vendorID           = 0x8086
	deviceType         = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU
	deviceName         = Intel(R) UHD Graphics 770
GPU1:
	vendorID           = 0x10de
	deviceType         = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
	deviceName         = NVIDIA GeForce RTX 4070
"""
LSPCI = '''00:02.0 "VGA compatible controller" "Intel Corporation" "AlderLake-S GT1 [8086:4680]" -r0c
01:00.0 "VGA compatible controller" "NVIDIA Corporation" "AD104 [GeForce RTX 4070] [10de:2786]" -ra1
00:1f.3 "Audio device" "Intel Corporation" "Audio" -r11'''


def machine(gpus, ram=16384, cores=8, display=(2560, 1440, 144.0), system="linux"):
    return hw.Machine(system, "x86_64", cores, ram, gpus, [hw.Display(*display[:2], display[2], 1.0, True)] if display else [])


class Detect(unittest.TestCase):
    def test_vulkan_order_is_the_gpu_index(self):
        gpus = hw.parse_vulkaninfo(VULKAN)
        self.assertEqual([(g.index, g.vendor, g.kind) for g in gpus], [(0, "intel", "integrated"), (1, "nvidia", "discrete")])

    def test_lspci_lists_display_controllers_only(self):
        gpus = hw.parse_lspci(LSPCI)
        self.assertEqual([g.vendor for g in gpus], ["intel", "nvidia"])
        self.assertEqual([g.kind for g in gpus], ["integrated", "discrete"])

    def test_nvidia_smi_memory(self):
        self.assertEqual(hw.parse_nvidia_smi("NVIDIA GeForce RTX 4070, 12282\n"), [("NVIDIA GeForce RTX 4070", 12282)])

    def test_windows_and_mac_listings(self):
        g = hw.parse_windows_video(json.dumps([{"Name": "AMD Radeon RX 6600", "AdapterRAM": 8 << 30}, {"Name": "Microsoft Basic Render Driver"}]))
        self.assertEqual([(x.vendor, x.kind, x.vram_mb) for x in g], [("amd", "discrete", 8192), ("unknown", "software", 0)])
        mac = json.dumps({"SPDisplaysDataType": [{"sppci_model": "Apple M2 Pro", "spdisplays_ndrvs": [{"_spdisplays_pixels": "3024 x 1964"}]}]})
        gpus, displays = hw.parse_mac_displays(mac)
        self.assertEqual((gpus[0].kind, displays[0].width), ("integrated", 3024))

    def test_xrandr(self):
        out = hw.parse_xrandr("eDP-1 connected primary 1920x1080+0+0 (normal) 344mm x 193mm\nHDMI-1 disconnected (normal)\n")
        self.assertEqual([(d.width, d.height, d.primary) for d in out], [(1920, 1080, True)])

    def test_garbage_is_no_gpus_not_an_error(self):
        self.assertEqual(hw.parse_vulkaninfo("nonsense"), [])
        self.assertEqual(hw.parse_windows_video("not json"), [])
        self.assertEqual(hw.parse_mac_displays("{")[0], [])

    def test_detect_never_raises(self):
        m = hw.detect([])
        self.assertGreaterEqual(m.cpu_cores, 1)
        hw.Machine.from_dict(json.loads(json.dumps(m.to_dict())))


class Recommend(unittest.TestCase):
    def test_the_discrete_card_is_chosen_over_the_integrated_one(self):
        m = machine([hw.Gpu("Intel UHD", "intel", "integrated", 0, 0), hw.Gpu("RTX 4070", "nvidia", "discrete", 12288, 1)])
        r = hw.recommend(m)
        self.assertEqual((r["gpu_index"], r["quality"], r["resolution"], r["fps_cap"]), (1, "ultra", [2560, 1440], 144))

    def test_software_rendering_gets_the_smallest_safe_settings(self):
        r = hw.recommend(machine([hw.Gpu("llvmpipe (LLVM 15)", "unknown", "unknown", 0, 0)]))
        self.assertEqual((r["quality"], r["renderer"], r["resolution"]), ("low", "gl_compatibility", [1280, 720]))

    def test_a_weak_laptop_is_capped_at_1080p_in_its_own_shape(self):
        r = hw.recommend(machine([hw.Gpu("Intel UHD", "intel", "integrated", 0, 0)], ram=8192, display=(3840, 2160, 60.0)))
        self.assertEqual((r["quality"], r["resolution"]), ("low", [1920, 1080]))

    def test_little_ram_or_few_cores_hold_the_tier_down(self):
        big = hw.Gpu("RTX 4090", "nvidia", "discrete", 24576, 0)
        self.assertEqual(hw.tier(machine([big], ram=4096)), "low")
        self.assertEqual(hw.tier(machine([big], cores=2)), "low")
        self.assertEqual(hw.tier(machine([big])), "ultra")

    def test_no_gpu_found_still_gives_settings(self):
        r = hw.recommend(machine([], display=None))
        self.assertEqual((r["gpu_index"], r["resolution"], r["quality"]), (None, [1920, 1080], "low"))


class Contract(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.two = machine([hw.Gpu("Intel UHD", "intel", "integrated", 0, 0), hw.Gpu("RTX 4070", "nvidia", "discrete", 12288, 1)])

    def test_choices_beat_the_recommendation(self):
        s = launchopts.resolve(self.two, {"gpu": "0", "resolution": "1600x900", "fullscreen": False, "quality": "medium", "vsync": False})
        self.assertEqual((s["gpu_index"], s["resolution"], s["fullscreen"], s["quality"], s["vsync"]), (0, [1600, 900], False, "medium", False))
        self.assertEqual(launchopts.resolve(self.two, {"resolution": "nonsense"})["resolution"], [2560, 1440])

    def test_godot_games_get_engine_options_before_dashes_and_their_own_after(self):
        cmd, env, s = launchopts.prepare(["game", "--x"], self.two, self.dir, "grid", {}, "godot", base_env={})
        i = cmd.index("--")
        self.assertEqual(cmd[:2], ["game", "--x"])
        self.assertIn("--gpu-index", cmd[:i])
        self.assertIn("--fullscreen", cmd[:i])
        self.assertIn("--bm-quality=ultra", cmd[i:])
        self.assertEqual(env["BLACKMETAL_LAUNCHER"], "1")
        self.assertEqual(Path(env["BLACKMETAL_SAVE_DIR"]), self.dir / "saves" / "grid")
        data = json.loads(Path(env["BLACKMETAL_PROFILE"]).read_text())
        self.assertEqual(data["game"], "grid")
        self.assertEqual(data["settings"]["gpu_index"], 1)

    def test_the_game_args_after_dashes_survive(self):
        cmd, _, _ = launchopts.prepare(["game", "--", "--mine"], self.two, self.dir, "g", {}, "godot", base_env={})
        self.assertEqual(cmd.count("--"), 1)
        self.assertEqual(cmd[-1], "--mine")

    def test_other_engines_get_the_environment_only(self):
        cmd, env, _ = launchopts.prepare(["game"], self.two, self.dir, "x", {}, "", base_env={})
        self.assertEqual(cmd, ["game"])
        self.assertIn("BLACKMETAL_PROFILE", env)

    def test_the_second_card_is_selected_for_the_driver_on_linux_only(self):
        s = launchopts.resolve(self.two, {})
        self.assertEqual(launchopts.environment(self.two, s)["__NV_PRIME_RENDER_OFFLOAD"], "1")
        s = launchopts.resolve(self.two, {"gpu": "0"})
        self.assertEqual(launchopts.environment(self.two, s), {})  # the default card needs no help
        win = machine(self.two.gpus, system="windows")
        self.assertEqual(launchopts.environment(win, launchopts.resolve(win, {})), {})
        amd = machine([hw.Gpu("Intel", "intel", "integrated", 0, 0), hw.Gpu("RX 6800", "amd", "discrete", 16384, 1)])
        self.assertEqual(launchopts.environment(amd, launchopts.resolve(amd, {})), {"DRI_PRIME": "1"})


if __name__ == "__main__":
    unittest.main()
