"""Follow the desktop's PipeWire output for Gaiascapes' stereo JACK renderer.

SuperCollider connects JACK ports at boot. A small event-driven watcher keeps
those ports connected to the current default sink when the desktop reroutes audio.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import uuid


_RENDERER_ID = "gaiascapes.renderer.id"


def _props(item):
    return item.get("info", {}).get("props", {})


def _snapshots(stream):
    lines = []
    for line in stream:
        lines.append(line)
        if line.rstrip() == "]":
            yield json.loads("".join(lines))
            lines.clear()


def _playback_ports(objects, node_id, direction):
    return sorted(
        (port for port in objects.values()
         if port.get("type") == "PipeWire:Interface:Port"
         and _props(port).get("node.id") == node_id
         and _props(port).get("port.direction") == direction
         and _props(port).get("format.dsp") == "32 bit float mono audio"),
        key=lambda port: _props(port).get("port.id", port["id"]),
    )


def _destination_ports(ports):
    channels = {_props(port).get("audio.channel"): port for port in ports}
    if "FL" in channels and "FR" in channels:
        return channels["FL"], channels["FR"]
    if len(ports) == 1:
        return ports[0], ports[0]
    return ports[:2]


class _DefaultOutput:
    def __init__(self, renderer_id, env, log):
        self.renderer_id = renderer_id
        self.env = env
        self.log = log
        self.objects = {}
        self.sink = None
        self.metadata_id = None
        self.status = None
        self.last_plan = None
        self.stopping = threading.Event()
        self.monitor = subprocess.Popen(
            ["pw-dump", "--monitor"], env=env, stdout=subprocess.PIPE, stderr=log, text=True,
        )
        self.thread = threading.Thread(target=self._watch, name="pipewire-output", daemon=True)
        self.thread.start()

    def _report(self, message):
        if message != self.status:
            print(message, file=self.log, flush=True)
            self.status = message

    def _apply(self, changes):
        changed = False
        for item in changes:
            object_id = item["id"]
            kind = item.get("type")
            if item.get("props", {}).get("metadata.name") == "default":
                self.metadata_id = object_id
                for entry in item.get("metadata", []):
                    if entry["subject"] == 0 and entry["key"] == "default.audio.sink":
                        value = entry.get("value")
                        if isinstance(value, str):
                            value = json.loads(value)
                        self.sink = value.get("name") if isinstance(value, dict) else None
                        changed = True
            elif kind in {"PipeWire:Interface:Node", "PipeWire:Interface:Port", "PipeWire:Interface:Link"}:
                self.objects[object_id] = item
                changed = True
            elif not kind:
                if object_id == self.metadata_id:
                    self.metadata_id = self.sink = None
                    changed = True
                if self.objects.pop(object_id, None) is not None:
                    changed = True
        return changed

    def _link(self, *arguments):
        if self.stopping.is_set():
            return False
        try:
            result = subprocess.run(
                ["pw-link", *map(str, arguments)], env=self.env,
                capture_output=True, text=True, timeout=2,
            )
            # The device can disappear between the graph event and the unlink.
            expected = "No such file or directory" if arguments[0] == "-d" else "File exists"
            if result.returncode == 0 or expected in result.stderr:
                return True
            detail = result.stderr.strip() or f"exit {result.returncode}"
        except (OSError, subprocess.SubprocessError) as exc:
            detail = str(exc)
        self._report(f"SuperCollider PipeWire routing could not complete: {detail}")
        return False

    def _route(self):
        renderer = next((obj["id"] for obj in self.objects.values()
                         if obj["type"] == "PipeWire:Interface:Node"
                         and _props(obj).get(_RENDERER_ID) == self.renderer_id), None)
        if renderer is None:
            return
        sinks = {obj["id"]: _props(obj) for obj in self.objects.values()
                 if _props(obj).get("media.class") == "Audio/Sink"}
        sink_id = next((obj_id for obj_id, props in sinks.items()
                        if props.get("node.name") == self.sink), None)
        outputs = _playback_ports(self.objects, renderer, "out")
        inputs = _playback_ports(self.objects, sink_id, "in") if sink_id is not None else []
        if len(outputs) < 2 or not inputs:
            self.last_plan = None
            self._report("SuperCollider is waiting for PipeWire stereo outputs and a default playback sink.")
            return
        desired = tuple((output["id"], target["id"])
                        for output, target in zip(outputs[:2], _destination_ports(inputs)))
        links = {
            (info["output-port-id"], info["input-port-id"])
            for obj in self.objects.values() if obj["type"] == "PipeWire:Interface:Link"
            and (info := obj["info"]).get("output-node-id") == renderer
            and info.get("input-node-id") in sinks
        }
        plan = desired, frozenset(links)
        if plan == self.last_plan:
            return
        self.last_plan = plan
        if not all(pair in links or self._link(*pair) for pair in desired):
            return
        if not all(self._link("-d", *pair) for pair in sorted(links) if pair not in desired):
            return
        name = sinks[sink_id].get("node.description") or self.sink
        self._report(f"SuperCollider audio follows the PipeWire default output: {name}.")

    def _watch(self):
        try:
            for changes in _snapshots(self.monitor.stdout):
                if self.stopping.is_set():
                    return
                if changes and self._apply(changes):
                    self._route()
        except (KeyError, ValueError, OSError) as exc:
            if not self.stopping.is_set():
                self._report(f"SuperCollider PipeWire routing monitor failed: {exc}")
        finally:
            self.monitor.stdout.close()
        if not self.stopping.is_set():
            self._report("SuperCollider PipeWire routing monitor disconnected.")

    def close(self):
        """Stop observing output changes before the renderer shuts down."""
        self.stopping.set()
        if self.monitor.poll() is None:
            self.monitor.terminate()
            try:
                self.monitor.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.monitor.kill()
                self.monitor.wait()
        self.thread.join(timeout=2)


def follow_default_output(environment, log):
    """Tag a default-route JACK renderer and start an optional PipeWire watcher."""
    device = environment.get("GAIA_SCAPE_AUDIO_DEVICE")
    if device not in (None, "", "system") or "SC_JACK_DEFAULT_OUTPUTS" in environment:
        return None
    if not shutil.which("pw-dump") or not shutil.which("pw-link"):
        print("SuperCollider output following requires pw-dump and pw-link.", file=log, flush=True)
        return None
    renderer_id = uuid.uuid4().hex
    try:
        route = _DefaultOutput(renderer_id, environment.copy(), log)
    except OSError as exc:
        print(f"Could not start SuperCollider's PipeWire routing monitor: {exc}", file=log, flush=True)
        return None
    props = environment.get("PIPEWIRE_PROPS", "").strip()
    if props.startswith("{") and props.endswith("}"):
        props = props[1:-1]
    environment["PIPEWIRE_PROPS"] = f'{{ {props}\n{_RENDERER_ID} = "{renderer_id}"\n}}'
    return route


def main(argv):
    """Run the source install's renderer with an owned PipeWire watcher."""
    env = os.environ.copy()
    route = follow_default_output(env, sys.stderr)
    try:
        renderer = subprocess.Popen(argv, env=env, start_new_session=True)

        def stop(signum, _frame):
            try:
                os.killpg(renderer.pid, signum)
            except ProcessLookupError:
                pass

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        return renderer.wait()
    finally:
        if route:
            route.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
