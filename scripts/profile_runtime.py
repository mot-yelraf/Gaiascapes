#!/usr/bin/env python3
"""Compare running Gaiascapes processes on macOS and Linux.

The controller streams this collector over SSH and saves samples locally.
The collector reads process counters and uses the app's read-only HTTP endpoints.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
import shlex
import socket
import statistics
import subprocess
import sys
import time
from typing import NamedTuple
from urllib.request import ProxyHandler, build_opener


class Process(NamedTuple):
    """Process counters and the arguments needed for local attribution."""

    pid: int
    parent: int
    cpu: float
    rss: int
    started: str
    name: str
    args: str


ROLES = ("server", "desktop", "webkit", "audio", "worker", "other")


def processes():
    """Read process identities, cumulative CPU time, and RSS."""
    darwin = platform.system() == "Darwin"
    command_field = "ucomm" if darwin else "comm"
    clock_ticks = None if darwin else os.sysconf("SC_CLK_TCK")
    output = subprocess.check_output(
        ["ps", "-ww", "-axo", f"pid=,ppid=,time=,rss=,lstart=,{command_field}=,args="],
        text=True, errors="replace", env={**os.environ, "LC_ALL": "C"},
    )
    result = {}
    for line in output.splitlines():
        fields = line.split(maxsplit=10)
        if len(fields) < 10:
            continue
        pid, parent, cpu, rss, _, month, day, clock, year, name = fields[:10]
        args = fields[10] if len(fields) == 11 else ""
        if darwin:
            month_number = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split().index(month) + 1
            started = f"{year}-{month_number:02d}-{int(day):02d}T{clock}"
            cumulative = sum(float(part) * 60 ** index for index, part in enumerate(reversed(cpu.split(":"))))
            if name == "com.apple.WebKit" and args.startswith("/System/Library/"):
                name = Path(args.split(maxsplit=1)[0]).name
        else:
            counters = linux_task(f"/proc/{pid}/stat")
            if counters is None:
                continue
            name, started, ticks = counters
            cumulative = ticks / clock_ticks
        process = Process(int(pid), int(parent), cumulative, int(rss), started, name, args)
        result[process.pid] = process
    return result


def mac_coalition_reader():
    """Read Darwin resource coalition IDs when libproc exposes them."""
    try:
        pidinfo = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo
    except (OSError, AttributeError):
        return None
    pidinfo.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
    pidinfo.restype = ctypes.c_int

    def resource_id(pid):
        # XNU proc_info_private.h: PROC_PIDCOALITIONINFO, resource ID first.
        info = (ctypes.c_uint64 * 5)()
        if pidinfo(pid, 20, 0, ctypes.byref(info), ctypes.sizeof(info)) == ctypes.sizeof(info):
            return info[0] or None
        return None

    return resource_id


def app_role(process):
    """Classify a packaged launcher or Python module invocation."""
    name = process.name.lower()
    args = process.args.split()
    modules = {value for flag, value in zip(args, args[1:]) if flag == "-m"}
    if "gaiascapes_host.desktop" in modules:
        return "desktop"
    if "gaiascapes_host.worker" in modules or ("--worker" in args and name.startswith("gaiascapes")):
        return "worker"
    if "gaiascapes_host" in modules or ("--server" in args and name.startswith("gaiascapes")):
        return "server"
    if name in {"gaiascapes", "gaiascapes.exe"}:
        return "desktop"
    return None


def attributed_processes(snapshot, resource_id):
    """Attribute the process tree and detached macOS WebKit helpers."""
    roots = {pid: role for pid, process in snapshot.items() if (role := app_role(process))}
    launchers = {
        parent.pid for pid in roots
        if (parent := snapshot.get(snapshot[pid].parent))
        and any(Path(arg).name == "run_gaiascapes_gui.sh" for arg in parent.args.split())
    }
    coalitions = {}
    if resource_id:
        for pid, role in roots.items():
            if role == "desktop" and (identifier := resource_id(pid)) is not None:
                started = snapshot[pid].started
                coalitions[identifier] = min(started, coalitions.get(identifier, started))
    result = {}
    for pid, process in snapshot.items():
        name = process.name.lower()
        role = roots.get(pid)
        if role is None:
            webkit = "webkit" in name
            audio = name in {"sclang", "scsynth", "supernova"}
            parent = process.parent
            while parent in snapshot and parent not in roots and parent not in launchers:
                parent = snapshot[parent].parent
            if parent in roots or (audio and parent in launchers):
                role = "webkit" if webkit else "audio" if audio else "other"
            elif webkit and coalitions:
                coalition_start = coalitions.get(resource_id(pid))
                if coalition_start is not None and process.started >= coalition_start:
                    role = "webkit"
        if role:
            result[pid] = (role, process)
    return result, bool(coalitions)


def read_file(path):
    """Read optional Linux host counters from sysfs and procfs."""
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def linux_task(path):
    """Read a Linux process or thread's name, start tick, and CPU ticks."""
    data = read_file(path)
    if data is None:
        return None
    name, _, fields = data.partition("(")[2].rpartition(")")
    fields = fields.split()
    if len(fields) < 20:
        return None
    return name, fields[19], int(fields[11]) + int(fields[12])


def webkit_threads(snapshot):
    """Read Linux display-thread counters to detect single-thread saturation."""
    threads = {}
    for pid, (role, _) in snapshot.items():
        if role != "webkit":
            continue
        try:
            tasks = list(Path(f"/proc/{pid}/task").iterdir())
        except OSError:
            continue
        for task in tasks:
            counters = linux_task(task / "stat")
            if counters is not None:
                name, started, ticks = counters
                threads[f"{pid}/{task.name}/{started}"] = (name, ticks)
    return threads


def linux_host():
    """Report CPU ticks, available memory, temperature, and clock where exposed."""
    if platform.system() != "Linux":
        return {}
    cpu = [int(value) for value in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    memory = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    temperature = read_file("/sys/class/thermal/thermal_zone0/temp")
    frequency = read_file("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
    return {
        "cpu_ticks": sum(cpu), "idle_ticks": cpu[3] + cpu[4], "iowait_ticks": cpu[4],
        "available_mib": int(memory["MemAvailable"].split()[0]) / 1024 if "MemAvailable" in memory else None,
        "temperature_c": int(temperature) / 1000 if temperature else None,
        "cpu0_mhz": int(frequency) / 1000 if frequency else None,
    }


def throttling():
    """Read Raspberry Pi firmware throttling flags when vcgencmd is available."""
    try:
        answer = subprocess.check_output(["vcgencmd", "get_throttled"], text=True,
                                         stderr=subprocess.DEVNULL, timeout=2).strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return answer.partition("=")[2] or None


def get_json(opener, port, endpoint, timeout):
    """Time a loopback HTTP request and retain only its result or error."""
    started = time.monotonic()
    try:
        with opener.open(f"http://127.0.0.1:{port}{endpoint}", timeout=timeout) as response:
            payload = json.load(response)
        if not isinstance(payload, dict):
            return {"error": "Expected a JSON object"}, {}
        return {"ms": round((time.monotonic() - started) * 1000, 2)}, payload
    except (OSError, ValueError) as error:
        return {"error": str(error)}, {}


def workload(opener, port, timeout):
    """Keep playback fields without addresses, paths, or recording titles."""
    probe, payload = get_json(opener, port, "/api/status", timeout)
    live = payload.get("live", {})
    keys = ("mode", "running", "played_count", "interval_seconds", "background_instrument",
            "active_background_instrument")
    config_probe, config = get_json(opener, port, "/api/config", timeout)
    display_keys = ("background_animation", "background_events", "background_paint_shape", "map_projection")
    return {
        "request": probe, **{key: live[key] for key in keys if key in live},
        "display_request": config_probe,
        "display": {key: config[key] for key in display_keys if key in config},
    }


def collect(options):
    """Collect one host's time series and process attribution."""
    os_name = platform.system()
    if os_name not in {"Darwin", "Linux"}:
        raise ValueError(f"Unsupported collector OS: {os_name}")
    model = (subprocess.check_output(["sysctl", "-n", "hw.model"], text=True).strip()
             if os_name == "Darwin" else (read_file("/proc/device-tree/model") or "").strip("\0"))
    resource_id = mac_coalition_reader() if os_name == "Darwin" else None
    opener = build_opener(ProxyHandler({}))
    samples = []
    previous = {}
    previous_threads = {}
    previous_host = {}
    previous_time = None
    firmware_before = throttling() if os_name == "Linux" else None
    observed = {}
    versions = set()
    coalition_seen = False
    started_at = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    intervals = math.ceil(options.seconds / options.interval)
    for index in range(intervals + 1):
        deadline = started + min(index * options.interval, options.seconds)
        time.sleep(max(0, deadline - time.monotonic()))
        now = time.monotonic()
        snapshot, used_coalition = attributed_processes(processes(), resource_id)
        coalition_seen |= used_coalition
        host = linux_host()
        threads = webkit_threads(snapshot) if os_name == "Linux" else {}
        thread_cpu = {}
        if previous_time is not None and threads:
            elapsed_ticks = (now - previous_time) * os.sysconf("SC_CLK_TCK")
            thread_cpu = {
                key: {"name": name, "cpu_pct": round(100 * (ticks - previous_threads[key][1]) / elapsed_ticks, 3)}
                for key, (name, ticks) in threads.items() if key in previous_threads
            }
        rows = {}
        for pid, (role, process) in snapshot.items():
            identity = f"{pid}/{process.started}"
            observed[identity] = {"pid": pid, "role": role, "name": process.name}
            cpu_pct = None
            if identity in previous and process.cpu >= previous[identity]:
                cpu_pct = round(100 * (process.cpu - previous[identity]) / (now - previous_time), 3)
            rows[identity] = {"cpu_pct": cpu_pct, "rss_mib": round(process.rss / 1024, 2)}
        if previous_host and host["cpu_ticks"] > previous_host["cpu_ticks"]:
            total = host["cpu_ticks"] - previous_host["cpu_ticks"]
            host["busy_pct"] = round(100 * (1 - (host["idle_ticks"] - previous_host["idle_ticks"]) / total), 2)
            host["iowait_pct"] = round(100 * (host["iowait_ticks"] - previous_host["iowait_ticks"]) / total, 2)
        probe, payload = get_json(opener, options.port, "/healthz", options.timeout)
        if payload.get("version"):
            versions.add(payload["version"])
        if "ms" in probe and payload.get("status") != "ok":
            probe = {"error": "Unexpected health response"}
        samples.append({"elapsed": round(now - started, 3), "processes": rows,
                        "host": host, "health": probe, "webkit_threads": thread_cpu})
        previous = {f"{pid}/{process.started}": process.cpu for pid, (_, process) in snapshot.items()}
        previous_time, previous_host = now, host
        previous_threads = threads
    return {
        "hostname": socket.gethostname(), "os": os_name, "release": platform.release(),
        "architecture": platform.machine(), "model": model, "logical_cpus": os.cpu_count(),
        "versions": sorted(versions), "started_utc": started_at, "processes": observed,
        "mac_resource_coalition": coalition_seen, "samples": samples,
        "throttled_before": firmware_before, "throttled_after": throttling() if os_name == "Linux" else None,
        "workload": workload(opener, options.port, options.timeout) if options.workload else None,
    }


def stats(values):
    """Summarize a nonempty series with a nearest-rank 95th percentile."""
    values = sorted(values)
    return {"median": statistics.median(values), "p95": values[math.ceil(0.95 * len(values)) - 1],
            "peak": values[-1], "count": len(values)} if values else None


def summarize(record):
    """Summarize per-role load and retain gaps when processes change."""
    groups = {}
    for role in ROLES:
        identities = {key for key, meta in record["processes"].items() if meta["role"] == role}
        cpu = []
        rss = []
        for sample in record["samples"]:
            rows = [row for key, row in sample["processes"].items() if key in identities]
            if rows:
                rss.append(sum(row["rss_mib"] for row in rows))
                if all(row["cpu_pct"] is not None for row in rows):
                    cpu.append(sum(row["cpu_pct"] for row in rows))
        if identities:
            groups[role] = {"cpu_pct": stats(cpu), "rss_mib": stats(rss)}
    health = [sample["health"] for sample in record["samples"]]
    main_threads = {}
    for sample in record["samples"]:
        for identity, thread in sample["webkit_threads"].items():
            pid, tid, _ = identity.split("/")
            if pid == tid:
                main_threads.setdefault((identity, thread["name"]), []).append(thread["cpu_pct"])
    return {
        "roles": groups,
        "health_ms": stats([probe["ms"] for probe in health if "ms" in probe]),
        "health_failures": sum("error" in probe for probe in health),
        "webkit_main_threads": {
            key: {"name": name, "cpu_pct": stats(cpu)} for (key, name), cpu in main_threads.items()
        },
    }


def run_target(target, options):
    """Sample locally or stream the collector over a noninteractive SSH session."""
    if target == "local":
        return collect(options)
    command = ["python3", "-", "--collect", "--seconds", str(options.seconds), "--interval",
               str(options.interval), "--port", str(options.port), "--timeout", str(options.timeout)]
    if options.workload:
        command.append("--workload")
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
         "--", target, shlex.join(command)],
        input=Path(__file__).read_text(), capture_output=True, text=True,
        timeout=options.seconds + options.timeout + 25,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"SSH exit code {result.returncode}")
    return json.loads(result.stdout)


def print_report(target, record):
    """Display the key findings for one host."""
    summary = record["summary"]
    print(f"\n{target} ({record['hostname']}, {record['model'] or record['architecture']}, "
          f"{', '.join(record['versions']) or 'version unavailable'})")
    print(f"{'Component':<12} {'CPU median %':>12} {'CPU p95 %':>11} {'Peak RSS MiB':>13}")
    for role, measurements in summary["roles"].items():
        cpu = measurements["cpu_pct"]
        values = f"{cpu['median']:12.2f} {cpu['p95']:11.2f}" if cpu else f"{'—':>12} {'—':>11}"
        print(f"{role:<12} {values} {measurements['rss_mib']['peak']:13.2f}")
    health = summary["health_ms"]
    if health:
        print(f"/healthz median {health['median']:.2f} ms, p95 {health['p95']:.2f} ms")
    print(f"Failed health probes: {summary['health_failures']}/{len(record['samples'])}")
    for identity, thread in summary["webkit_main_threads"].items():
        cpu = thread["cpu_pct"]
        print(f"{thread['name']} main thread (PID {identity.split('/')[0]}), "
              f"CPU median {cpu['median']:.2f}%, p95 {cpu['p95']:.2f}%")
    if record["os"] == "Darwin" and not record["mac_resource_coalition"]:
        print("Detached macOS WebKit helpers could not be attributed through a resource coalition.")
    if "server" not in summary["roles"]:
        print("No Gaiascapes server process was identified.")


def main():
    """Parse arguments, collect hosts concurrently, and save successful captures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", action="append", metavar="local|SSH_DESTINATION")
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--interval", type=float, default=2)
    parser.add_argument("--port", type=int, default=8769, help="Gaiascapes loopback port on every target")
    parser.add_argument("--timeout", type=float, default=1, help="HTTP probe timeout in seconds")
    parser.add_argument("--workload", action="store_true", help="Read playback and display status after sampling")
    parser.add_argument("--output", type=Path, help="Write raw samples and summaries to a local JSON file")
    parser.add_argument("--collect", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if not (0 < options.timeout < options.interval <= options.seconds < math.inf and 0 < options.port <= 65535):
        parser.error("Require 0 < timeout < interval <= seconds and a valid TCP port")
    if options.collect:
        print(json.dumps(collect(options)))
        return 0

    targets = list(dict.fromkeys(options.target or ["local"]))
    report = {"format_version": 1, "seconds": options.seconds, "interval": options.interval,
              "port": options.port, "targets": {}, "errors": {}}
    with ThreadPoolExecutor(max_workers=min(len(targets), 16)) as pool:
        pending = {target: pool.submit(run_target, target, options) for target in targets}
        for target, future in pending.items():
            try:
                record = future.result()
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                report["errors"][target] = str(error)
                print(f"{target}: {error}", file=sys.stderr)
                continue
            record["summary"] = summarize(record)
            report["targets"][target] = record
            print_report(target, record)
    if options.output:
        with options.output.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2)
            file.write("\n")
        print(f"\nSaved {options.output}")
    return int(bool(report["errors"]) or any(
        not record["summary"]["health_ms"] or "server" not in record["summary"]["roles"]
        for record in report["targets"].values()
    ))


if __name__ == "__main__":
    sys.exit(main())
