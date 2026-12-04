"""Exercise desktop output changes with isolated PipeWire graph fixtures."""

from gaiascapes_host.pipewire import _DefaultOutput, follow_default_output


def node(identifier, **props):
    return {"id": identifier, "type": "PipeWire:Interface:Node", "info": {"props": props}}


def port(identifier, owner, index, direction, channel):
    return {"id": identifier, "type": "PipeWire:Interface:Port", "info": {"props": {
        "node.id": owner, "port.id": index, "port.direction": direction,
        "audio.channel": channel, "format.dsp": "32 bit float mono audio",
    }}}


def link(identifier, source, destination, source_node, destination_node):
    return {"id": identifier, "type": "PipeWire:Interface:Link", "info": {
        "output-port-id": source, "input-port-id": destination,
        "output-node-id": source_node, "input-node-id": destination_node,
    }}


def default_sink(name):
    return {"id": 1, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
            "metadata": [{"subject": 0, "key": "default.audio.sink", "value": {"name": name}}]}


def test_renderer_links_to_late_default_and_preserves_non_sink_links():
    route = _DefaultOutput.__new__(_DefaultOutput)
    route.objects = {}
    route.renderer_id = "owned"
    route.sink = route.metadata_id = route.last_plan = None
    commands, messages = [], []
    route._link = lambda *args: not commands.append(args)
    route._report = messages.append
    route._apply([node(10, **{"gaiascapes.renderer.id": "owned"}),
                  node(20, **{"gaiascapes.renderer.id": "another"}),
                  port(11, 10, 0, "out", None), port(12, 10, 1, "out", None)])
    route._route()
    assert "waiting" in messages[-1]
    assert not commands
    route._apply([default_sink("headphones"),
                  node(30, **{"node.name": "headphones", "media.class": "Audio/Sink"}),
                  port(31, 30, 1, "in", "AUX1"), port(32, 30, 0, "in", "AUX0"),
                  node(40, **{"node.name": "capture", "media.class": "Stream/Input/Audio"}),
                  link(41, 11, 42, 10, 40)])
    route._route()
    assert commands == [(11, 32), (12, 31)]
    route._apply([link(51, 11, 32, 10, 30), link(52, 12, 31, 10, 30),
                  link(53, 21, 32, 20, 30), default_sink("hdmi"),
                  node(60, **{"node.name": "hdmi", "media.class": "Audio/Sink"}),
                  port(61, 60, 0, "in", "FR"), port(62, 60, 1, "in", "FL")])
    commands.clear()
    route._route()
    assert commands == [(11, 62), (12, 61), ("-d", 11, 32), ("-d", 12, 31)]
    commands.clear()
    route._route()
    assert not commands


def test_explicit_renderer_output_does_not_start_a_default_router():
    assert follow_default_output({"GAIA_SCAPE_AUDIO_DEVICE": "Custom"}, None) is None
    assert follow_default_output({"SC_JACK_DEFAULT_OUTPUTS": ""}, None) is None
