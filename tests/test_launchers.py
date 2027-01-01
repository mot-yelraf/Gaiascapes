"""Tests for command-line and native desktop launch behavior.

The suite verifies quiet server startup, packaged icons, process ownership,
health probing, and platform-specific desktop integration.
"""

import importlib.util
import json
import logging
import os
import plistlib
import subprocess
import sys
import struct
import threading
import time
import zlib
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from gaiascapes_host import __main__ as cli
from gaiascapes_host import desktop


def test_cli_disables_uvicorn_access_log(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv("GAIA_SCAPE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: calls.append(kwargs))

    cli.main(["--no-capture"])

    assert calls[0]["access_log"] is False
    assert calls[0]["log_level"] == "info"
    assert calls[0]["timeout_graceful_shutdown"] == 4
    config = calls[0]["log_config"]
    formatter_config = config["formatters"]["default"]
    formatter = cli.uvicorn.logging.DefaultFormatter(
        fmt=formatter_config["fmt"], datefmt=formatter_config["datefmt"], use_colors=False,
    )
    record = logging.LogRecord("uvicorn.error", logging.INFO, __file__, 1,
                               "NOAA GLM playback dispatched", (), None)
    record.created = 1789056000.0
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.created))
    assert formatter.format(record) == f"{timestamp} INFO:     NOAA GLM playback dispatched"
    assert config["loggers"]["gaiascapes_host"]["handlers"] == ["default"]
    assert "%(asctime)s" not in cli.uvicorn.config.LOGGING_CONFIG["formatters"]["default"]["fmt"]


class FakeProcess:
    def __init__(self):
        self.returncode = None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        self.returncode = 0


class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


def _fake_webview(calls):
    window = SimpleNamespace(
        events=SimpleNamespace(shown=FakeEvent(), closed=FakeEvent()),
        native=SimpleNamespace(Icon=None),
    )

    def create_window(*args, **kwargs):
        calls.append(("create", args, kwargs))
        return window

    return SimpleNamespace(
        create_window=create_window,
        start=lambda *args, **kwargs: calls.append(("start", args, kwargs)),
    ), window


def test_desktop_icon_assets_are_packaged():
    png = desktop.DESKTOP_ICON_PATH.read_bytes()
    ico = desktop.WINDOWS_ICON_PATH.read_bytes()
    icns = desktop.MACOS_ICON_PATH.read_bytes()

    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack(">II", png[16:24]) == (1024, 1024)
    assert png[25] == 6  # RGBA
    offset = 8
    compressed = bytearray()
    while offset < len(png):
        length = struct.unpack(">I", png[offset : offset + 4])[0]
        kind = png[offset + 4 : offset + 8]
        if kind == b"IDAT":
            compressed.extend(png[offset + 8 : offset + 8 + length])
        offset += length + 12
    first_scanline = zlib.decompress(compressed)[: 1 + (1024 * 4)]
    assert first_scanline[4] == 0  # Upper-left pixel alpha is transparent.
    assert ico[:4] == b"\x00\x00\x01\x00"
    assert struct.unpack("<H", ico[4:6])[0] >= 7
    assert icns[:4] == b"icns"


@pytest.mark.skipif(os.name == 'nt', reason='POSIX executable symlink')
@pytest.mark.parametrize(
    ("version", "bundle_version"),
    [("v0.26.237.15", "26.237.15"), ("v1.27.001.1", "27.1.1")],
)
def test_macos_identity_bundle_contains_plist_icon_and_python_link(
    tmp_path, monkeypatch, version, bundle_version
):
    monkeypatch.setattr(
        desktop, "_macos_application_support_dir", lambda: tmp_path
    )
    monkeypatch.setattr(desktop, "__version__", version)

    executable = desktop._ensure_macos_app_bundle()
    bundle_path = tmp_path / "Gaiascapes.app"
    with (bundle_path / "Contents" / "Info.plist").open("rb") as source:
        document = plistlib.load(source)

    assert document == {
        "CFBundleDisplayName": "Gaiascapes",
        "CFBundleName": "Gaiascapes",
        "CFBundleExecutable": "Gaiascapes",
        "CFBundleIdentifier": "earth.gaiascape.GaiaScape",
        "CFBundleIconFile": "gaia-scape-desktop-icon",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": bundle_version,
        "CFBundleVersion": bundle_version,
    }
    assert executable.is_symlink()
    assert os.readlink(executable) == sys.executable
    installed_icon = (
        bundle_path / "Contents" / "Resources" / desktop.MACOS_ICON_PATH.name
    )
    assert installed_icon.read_bytes() == desktop.MACOS_ICON_PATH.read_bytes()


def test_macos_identity_relaunch_uses_module_arguments_and_recursion_guard(
    tmp_path, monkeypatch
):
    calls = []
    executable = tmp_path / "Gaia Scape.app" / "Contents" / "MacOS" / "Gaia Scape"
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop.sys, "argv", ["desktop.py", "--example"])
    monkeypatch.delenv(desktop.MACOS_RELAUNCH_MARKER, raising=False)
    monkeypatch.delenv(desktop.MACOS_HEADLESS_MARKER, raising=False)
    monkeypatch.setattr(desktop, "_ensure_macos_app_bundle", lambda: executable)
    monkeypatch.setattr(
        desktop, "_register_macos_app_bundle", lambda path: calls.append(("register", path))
    )
    monkeypatch.setattr(
        desktop.os,
        "execve",
        lambda path, arguments, environment: calls.append(
            (path, arguments, environment)
        ),
    )

    assert desktop.relaunch_for_macos_app_identity() is True
    assert calls[0] == ("register", executable.parents[2])
    path, arguments, environment = calls[1]
    assert path == str(executable)
    assert arguments == [
        str(executable),
        "-m",
        "gaiascapes_host.desktop",
        "--example",
    ]
    assert environment[desktop.MACOS_RELAUNCH_MARKER] == "1"
    assert environment["PYTHONPATH"].split(os.pathsep)[0] == str(
        Path(desktop.__file__).resolve().parents[1]
    )

    monkeypatch.setenv(desktop.MACOS_RELAUNCH_MARKER, "1")
    assert desktop.relaunch_for_macos_app_identity() is False
    assert len(calls) == 2


def test_macos_identity_registers_bundle_with_launch_services(tmp_path, monkeypatch):
    calls = []
    bundle_path = tmp_path / "Gaia Scape.app"
    monkeypatch.setattr(
        desktop.subprocess,
        "run",
        lambda *args, **kwargs: (
            calls.append((args, kwargs)),
            SimpleNamespace(returncode=0, stderr=""),
        )[1],
    )

    desktop._register_macos_app_bundle(bundle_path)

    assert calls == [
        (
            ([str(desktop.MACOS_LSREGISTER_PATH), "-f", str(bundle_path)],),
            {"check": False, "capture_output": True, "text": True},
        )
    ]


@pytest.mark.parametrize(
    ("platform", "headless", "frozen", "executable", "expected"),
    (
        ("linux", False, False, "/usr/bin/python3", False),
        ("darwin", True, False, "/usr/bin/python3", False),
        ("darwin", False, True, "/usr/bin/python3", False),
        (
            "darwin",
            False,
            False,
            "/Applications/Gaia Scape.app/Contents/MacOS/Gaia Scape",
            False,
        ),
        ("darwin", False, False, "/usr/bin/python3", True),
        (
            "darwin", False, False,
            "/Library/Frameworks/Python.framework/Versions/3.13/Resources/Python.app/Contents/MacOS/Python",
            True,
        ),
        (
            "darwin", False, False,
            "/Applications/Gaiascapes.app/Contents/MacOS/Gaiascapes",
            False,
        ),
    ),
)
def test_macos_identity_relaunch_platform_headless_and_package_guards(
    monkeypatch, platform, headless, frozen, executable, expected
):
    monkeypatch.setattr(desktop.sys, "platform", platform)
    monkeypatch.setattr(desktop.sys, "executable", executable)
    monkeypatch.setattr(desktop.sys, "frozen", frozen, raising=False)
    monkeypatch.delenv(desktop.MACOS_RELAUNCH_MARKER, raising=False)
    if headless:
        monkeypatch.setenv(desktop.MACOS_HEADLESS_MARKER, "1")
    else:
        monkeypatch.delenv(desktop.MACOS_HEADLESS_MARKER, raising=False)

    assert desktop._should_relaunch_for_macos_identity() is expected


@pytest.mark.skipif(
    sys.platform != "darwin" or importlib.util.find_spec("Foundation") is None,
    reason="requires macOS and PyObjC",
)
def test_macos_symlinked_executable_resolves_as_main_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(
        desktop, "_macos_application_support_dir", lambda: tmp_path
    )
    executable = desktop._ensure_macos_app_bundle()
    probe = """
import json
from Foundation import NSBundle
bundle = NSBundle.mainBundle()
print(json.dumps({
    "name": bundle.objectForInfoDictionaryKey_("CFBundleDisplayName"),
    "identifier": bundle.bundleIdentifier(),
    "bundle": str(bundle.bundlePath()),
    "executable": str(bundle.executablePath()),
}))
"""

    completed = subprocess.run(
        [str(executable), "-c", probe],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    identity = json.loads(completed.stdout.strip())

    assert identity["name"] == "Gaiascapes"
    assert identity["identifier"] == desktop.MACOS_BUNDLE_IDENTIFIER
    assert identity["bundle"] == str(tmp_path / "Gaiascapes.app")
    assert identity["executable"] == str(executable)


@pytest.mark.skipif(os.name == 'nt', reason='POSIX executable symlink')
def test_macos_symlinked_executable_imports_installed_desktop_module(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        desktop, "_macos_application_support_dir", lambda: tmp_path
    )
    executable = desktop._ensure_macos_app_bundle()
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(Path(desktop.__file__).resolve().parents[1])

    completed = subprocess.run(
        [
            str(executable),
            "-c",
            "from gaiascapes_host import desktop; print(desktop.MACOS_APP_NAME)",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
        timeout=15,
    )

    assert completed.stdout.strip() == desktop.MACOS_APP_NAME


def test_desktop_starts_native_window_and_stops_owned_server(tmp_path, monkeypatch):
    calls = []
    process = FakeProcess()
    fake_webview, window = _fake_webview(calls)
    monkeypatch.setenv("GAIA_SCAPE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GAIA_SCAPE_GUI_URL", raising=False)
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setenv(desktop.MACOS_RELAUNCH_MARKER, "1")
    monkeypatch.setattr(desktop, "configure_macos_app_name", lambda: calls.append(("name",)))
    monkeypatch.setattr(desktop, "_is_healthy", lambda _url: False)
    monkeypatch.setattr(desktop, "_wait_for_health", lambda _url, _process, **_options: True)
    monkeypatch.setattr(desktop, "_start_server", lambda: process)
    monkeypatch.setattr(desktop, "_available_screen_size", lambda: None)
    monkeypatch.setattr(desktop, "_register_macos_quit_cleanup", lambda stop: lambda: None)

    assert desktop.main() == 0

    assert process.terminated is True
    assert calls.pop(0) == ("name",)
    assert calls[0][0] == "create"
    assert calls[0][1][:2] == (
        "Gaiascapes · Living Earth",
        "http://127.0.0.1:8769/",
    )
    assert calls[0][2]["width"] == 1500
    assert calls[0][2]["min_size"] == (960, 640)
    assert calls[1] == ("start", (), {})
    assert window.events.shown.handlers == [desktop.set_macos_app_icon]
    assert len(window.events.closed.handlers) == 1


def test_started_server_tracks_desktop_owner(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv("GAIA_SCAPE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(desktop.os, "getpid", lambda: 4321)
    monkeypatch.setattr(
        desktop.subprocess,
        "Popen",
        lambda *args, **kwargs: (calls.append((args, kwargs)), FakeProcess())[1],
    )

    desktop._start_server()

    assert calls[0][1]["env"][desktop.DESKTOP_OWNER_PID_ENV] == "4321"


def test_server_watchdog_terminates_after_desktop_owner_exits(monkeypatch):
    calls = []

    class StopEvent:
        def wait(self, _interval):
            return False

    monkeypatch.setattr(cli.os, "getppid", lambda: 1)
    monkeypatch.setattr(cli.os, "getpid", lambda: 9876)
    monkeypatch.setattr(cli.os, "kill", lambda pid, sig: calls.append((pid, sig)))

    cli._watch_desktop_owner(4321, StopEvent(), interval=0)

    assert calls == [(9876, cli.signal.SIGTERM)]


@pytest.mark.parametrize("wait_for_server", [False, True])
def test_desktop_attaches_without_stopping_existing_server(tmp_path, monkeypatch, wait_for_server):
    calls = []
    fake_webview, _window = _fake_webview(calls)
    monkeypatch.setenv("GAIA_SCAPE_DATA_DIR", str(tmp_path))
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setenv(desktop.MACOS_RELAUNCH_MARKER, "1")
    monkeypatch.setattr(desktop, "_is_healthy", lambda _url: not wait_for_server)

    def wait_for_health(_url, process, *, default_retries):
        assert process is None
        assert default_retries == (720 if wait_for_server else 120)
        return True

    monkeypatch.setattr(desktop, "_wait_for_health", wait_for_health)
    monkeypatch.setattr(desktop, "_start_server", lambda: (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(desktop, "_available_screen_size", lambda: None)
    monkeypatch.setattr(desktop, "_register_macos_quit_cleanup", lambda stop: lambda: None)

    assert desktop.main(wait_for_server=wait_for_server) == 0
    assert calls[-1] == ("start", (), {})


def test_gtk_autoplay_only_applies_to_the_local_app_origin(monkeypatch):
    handlers = {}

    class GtkBin:
        def __init__(self, child):
            self.child = child

        def get_child(self):
            return self.child

    class WebView:
        def connect(self, signal, callback):
            handlers[signal] = callback

    view = WebView()
    window = SimpleNamespace(native=GtkBin(GtkBin(GtkBin(view))))
    policy = object()
    webkit = SimpleNamespace(
        WebView=WebView,
        WebsitePolicies=lambda *, autoplay: policy,
        AutoplayPolicy=SimpleNamespace(ALLOW=1),
        PolicyDecisionType=SimpleNamespace(NAVIGATION_ACTION=1),
    )
    gtk = SimpleNamespace(Bin=GtkBin)
    monkeypatch.setitem(sys.modules, "webview.platforms.gtk", SimpleNamespace(gtk=gtk, webkit=webkit))
    desktop._allow_local_gtk_autoplay(window, "https://example.org/")
    assert handlers == {}

    desktop._allow_local_gtk_autoplay(window, "http://127.0.0.1:8769/")
    installed_policy = []
    request = SimpleNamespace(get_uri=lambda: "https://en.wikipedia.org/")
    action = SimpleNamespace(get_request=lambda: request)
    decision = SimpleNamespace(get_navigation_action=lambda: action,
                               use_with_policies=installed_policy.append)
    decide = handlers["decide-policy"]
    assert not decide(view, decision, 1)
    request.get_uri = lambda: "http://127.0.0.1:8000/"
    assert not decide(view, decision, 1)
    request.get_uri = lambda: "http://127.0.0.1:8769/"
    assert not decide(view, decision, 2)
    assert installed_policy == []
    assert decide(view, decision, 1)
    assert installed_policy == [policy]


@pytest.mark.parametrize("model,codename,software", [
    ("Raspberry Pi 5 Model B", "trixie", True),
    ("Raspberry Pi 4 Model B", "trixie", True),
    ("Raspberry Pi 5 Model B", "bookworm", False),
    ("Other computer", "trixie", False),
])
def test_gui_rendering_defaults_are_scoped_to_pi_trixie(monkeypatch, model, codename, software):
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop.Path, "read_text", lambda self: model)
    monkeypatch.setattr(desktop.platform, "freedesktop_os_release",
                        lambda: {"VERSION_CODENAME": codename})
    for name in ("WEBKIT_SKIA_ENABLE_CPU_RENDERING", "WEBKIT_DISABLE_DMABUF_RENDERER"):
        monkeypatch.delenv(name, raising=False)
    desktop.configure_gui_environment()
    for name in ("WEBKIT_SKIA_ENABLE_CPU_RENDERING", "WEBKIT_DISABLE_DMABUF_RENDERER"):
        assert os.environ.get(name) == ("1" if software else None)


def test_gui_rendering_preserves_operator_overrides(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop.Path, "read_text", lambda self: "Raspberry Pi 5")
    monkeypatch.setattr(desktop.platform, "freedesktop_os_release",
                        lambda: {"VERSION_CODENAME": "trixie"})
    names = ("WEBKIT_SKIA_ENABLE_CPU_RENDERING", "WEBKIT_DISABLE_DMABUF_RENDERER",
             "WEBKIT_DISABLE_COMPOSITING_MODE")
    for name in names:
        monkeypatch.setenv(name, "0")
    monkeypatch.setenv("GDK_BACKEND", "x11")
    desktop.configure_gui_environment()
    assert all(os.environ[name] == "0" for name in names)
    assert os.environ["GDK_BACKEND"] == "x11"


def test_gui_rendering_without_pi_model(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "linux")

    def missing_model(self):
        raise FileNotFoundError

    monkeypatch.setattr(desktop.Path, "read_text", missing_model)
    monkeypatch.delenv("WEBKIT_SKIA_ENABLE_CPU_RENDERING", raising=False)
    monkeypatch.delenv("WEBKIT_DISABLE_DMABUF_RENDERER", raising=False)
    desktop.configure_gui_environment()
    assert "WEBKIT_SKIA_ENABLE_CPU_RENDERING" not in os.environ
    assert "WEBKIT_DISABLE_DMABUF_RENDERER" not in os.environ


def test_desktop_health_probe_bypasses_http_proxy(monkeypatch):
    calls = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(
        desktop,
        "_direct_opener",
        SimpleNamespace(
            open=lambda url, timeout: (calls.append((url, timeout)), Response())[1]
        ),
    )

    assert desktop._is_healthy("http://127.0.0.1:8769/", timeout=2.0)
    assert calls == [("http://127.0.0.1:8769/healthz", 2.0)]


def test_linux_identity_installs_matching_icon(tmp_path: Path, monkeypatch):
    calls = []
    fake_gi = ModuleType("gi")
    fake_gi.__path__ = []
    fake_repository = ModuleType("gi.repository")
    fake_repository.GLib = SimpleNamespace(
        set_prgname=lambda value: calls.append(("id", value)),
        set_application_name=lambda value: calls.append(("name", value)),
    )
    monkeypatch.setitem(sys.modules, "gi", fake_gi)
    monkeypatch.setitem(sys.modules, "gi.repository", fake_repository)
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("GAIA_SCAPE_DATA_DIR", str(tmp_path / "runtime" / "data"))

    desktop_path = desktop.configure_linux_app_identity()

    assert calls == [("id", desktop.LINUX_APP_ID), ("name", "Gaiascapes")]
    assert desktop_path == tmp_path / "applications" / f"{desktop.LINUX_APP_ID}.desktop"
    text = desktop_path.read_text(encoding="utf-8")
    assert f"Icon={desktop.LINUX_APP_ID}\n" in text
    assert f"StartupWMClass={desktop.LINUX_APP_ID}\n" in text
    installed_icon = (
        tmp_path / "icons" / "hicolor" / "512x512" / "apps" / f"{desktop.LINUX_APP_ID}.png"
    )
    assert installed_icon.read_bytes() == desktop.DESKTOP_ICON_PATH.read_bytes()


def test_macos_icon_callback_uses_desktop_png(monkeypatch):
    calls = []
    icon = object()

    class FakeNSImage:
        @classmethod
        def alloc(cls):
            return cls()

        def initWithContentsOfFile_(self, path):
            calls.append(("load", path))
            return icon

    application = SimpleNamespace(
        setApplicationIconImage_=lambda value: calls.append(("set", value))
    )
    appkit = ModuleType("AppKit")
    appkit.NSApplication = SimpleNamespace(sharedApplication=lambda: application)
    appkit.NSImage = FakeNSImage
    pyobjc_tools = ModuleType("PyObjCTools")
    pyobjc_tools.AppHelper = SimpleNamespace(callAfter=lambda callback: callback())
    monkeypatch.setitem(sys.modules, "AppKit", appkit)
    monkeypatch.setitem(sys.modules, "PyObjCTools", pyobjc_tools)

    desktop.set_macos_app_icon()

    assert calls == [("load", str(desktop.DESKTOP_ICON_PATH)), ("set", icon)]


def test_macos_app_name_overrides_python_identity_in_process(monkeypatch):
    info = {"CFBundleName": "Python", "CFBundleDisplayName": "Python"}
    names = []
    foundation = ModuleType("Foundation")
    foundation.NSBundle = SimpleNamespace(
        mainBundle=lambda: SimpleNamespace(infoDictionary=lambda: info)
    )
    foundation.NSProcessInfo = SimpleNamespace(
        processInfo=lambda: SimpleNamespace(setProcessName_=names.append)
    )
    monkeypatch.setitem(sys.modules, "Foundation", foundation)

    desktop.configure_macos_app_name()

    assert info["CFBundleName"] == desktop.MACOS_APP_NAME
    assert info["CFBundleDisplayName"] == desktop.MACOS_APP_NAME
    assert names == [desktop.MACOS_APP_NAME]


def test_macos_quit_notification_runs_cleanup_synchronously_and_unregisters(monkeypatch):
    """Use the native termination notification without deferring cleanup to a queue."""
    calls = []
    registered = []
    observer = object()

    class Center:
        def addObserverForName_object_queue_usingBlock_(self, name, sender, queue, callback):
            assert (name, sender, queue) == ('will-terminate', None, None)
            registered.append(callback)
            return observer

        def removeObserver_(self, value):
            assert value is observer
            calls.append('removed')

    appkit = ModuleType('AppKit')
    appkit.NSApplicationWillTerminateNotification = 'will-terminate'
    foundation = ModuleType('Foundation')
    foundation.NSNotificationCenter = SimpleNamespace(defaultCenter=lambda: Center())
    monkeypatch.setitem(sys.modules, 'AppKit', appkit)
    monkeypatch.setitem(sys.modules, 'Foundation', foundation)
    remove = desktop._register_macos_quit_cleanup(lambda: calls.append('server stopped'))
    registered[0](object())
    assert calls == ['server stopped']
    remove()
    assert calls == ['server stopped', 'removed']


@pytest.mark.parametrize('action', ['menu', 'window', 'overlapping'])
def test_desktop_quit_paths_wait_for_shared_server_cleanup(tmp_path, monkeypatch, action):
    """Menu Quit and window close finish server and audio cleanup before exit."""
    calls = []
    fake_webview, window = _fake_webview([])
    callbacks = []
    stopping = threading.Event()
    release = threading.Event()

    class Process(FakeProcess):
        def terminate(self):
            super().terminate()
            calls.append('terminate')

        def wait(self, timeout=None):
            stopping.set()
            if action == 'overlapping':
                assert release.wait(2)
            super().wait(timeout)
            calls.append('server stopped')

    def register(callback):
        callbacks.append(callback)
        return lambda: calls.append('observer removed')

    def start():
        menu_quit = callbacks[0]
        window_close = window.events.closed.handlers[0]
        if action == 'overlapping':
            menu_started = threading.Event()
            menu_finished = threading.Event()

            def quit_menu():
                menu_started.set()
                menu_quit()
                menu_finished.set()

            closing_thread = threading.Thread(target=window_close)
            menu_thread = threading.Thread(target=quit_menu)
            closing_thread.start()
            try:
                assert stopping.wait(2)
                menu_thread.start()
                assert menu_started.wait(2)
                assert not menu_finished.wait(.05), 'Menu Quit returned while server was still stopping'
            finally:
                release.set()
                closing_thread.join(timeout=2)
                if menu_thread.ident is not None:
                    menu_thread.join(timeout=2)
            assert not closing_thread.is_alive() and not menu_thread.is_alive()
            assert menu_finished.is_set()
        else:
            (menu_quit if action == 'menu' else window_close)()
        assert calls == ['terminate', 'server stopped', 'audio stopped']
        calls.append('desktop exit')

    monkeypatch.setenv('GAIA_SCAPE_DATA_DIR', str(tmp_path))
    monkeypatch.delenv('GAIA_SCAPE_GUI_URL', raising=False)
    monkeypatch.setenv(desktop.MACOS_RELAUNCH_MARKER, '1')
    monkeypatch.setattr(desktop.sys, 'platform', 'darwin')
    monkeypatch.setitem(sys.modules, 'webview', fake_webview)
    monkeypatch.setattr(desktop, 'configure_macos_app_name', lambda: None)
    monkeypatch.setattr(desktop, '_is_healthy', lambda _url: False)
    monkeypatch.setattr(desktop, '_wait_for_health', lambda _url, _process, **_options: True)
    monkeypatch.setattr(desktop, '_start_server', Process)
    monkeypatch.setattr(desktop, '_available_screen_size', lambda: None)
    monkeypatch.setattr(desktop, '_register_macos_quit_cleanup', register)
    fake_webview.start = start

    assert desktop.main(on_shutdown=lambda: calls.append('audio stopped')) == 0
    assert calls == ['terminate', 'server stopped', 'audio stopped', 'desktop exit', 'observer removed']
