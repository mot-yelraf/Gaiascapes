"""Check process attribution and counters used by the runtime profiler.

Use synthetic process tables so the tests need neither live apps nor SSH.
"""

from pathlib import Path
import runpy


PROFILE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/profile_runtime.py"))
Process = PROFILE["Process"]


def test_mac_roles_include_matching_detached_webkit_and_launcher_audio():
    snapshot = {
        1: Process(1, 0, 0, 0, "start", "launchd", "launchd"),
        2: Process(2, 1, 0, 0, "start", "bash", "bash ./scripts/run_gaiascapes_gui.sh"),
        3: Process(3, 2, 0, 0, "start", "python3.13", "Gaia Scape/Gaiascapes -m gaiascapes_host.desktop"),
        4: Process(4, 3, 0, 0, "start", "python3.13", "Gaia Scape/Gaiascapes -m gaiascapes_host"),
        5: Process(5, 2, 0, 0, "start", "sclang", "sclang"),
        6: Process(6, 5, 0, 0, "start", "scsynth", "scsynth"),
        7: Process(7, 1, 0, 0, "start", "com.apple.WebKit.WebContent", ""),
        8: Process(8, 1, 0, 0, "start", "com.apple.WebKit.WebContent", ""),
        9: Process(9, 1, 0, 0, "earlier", "com.apple.WebKit.WebContent", ""),
        10: Process(10, 4, 0, 0, "start", "gaiascapes-runt", "gaiascapes-runtime --worker"),
    }
    coalition = {3: 40, 7: 40, 8: 41, 9: 40}
    attributed, used_coalition = PROFILE["attributed_processes"](snapshot, coalition.get)
    assert used_coalition
    assert {pid: role for pid, (role, _) in attributed.items()} == {
        3: "desktop", 4: "server", 5: "audio", 6: "audio", 7: "webkit", 10: "worker",
    }


def test_linux_task_uses_start_ticks_and_total_cpu_time(tmp_path):
    stat = tmp_path / "stat"
    fields = ["S"] + ["0"] * 19
    fields[11:13] = ["23", "11"]
    fields[19] = "300"
    stat.write_text("123 (a task ) name) " + " ".join(fields))
    assert PROFILE["linux_task"](stat) == ("a task ) name", "300", 34)
