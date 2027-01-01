"""Launch Gaiascapes in a native pywebview desktop window.

Desktop startup reuses or supervises the local web server and applies
platform-specific application identity and icon behavior where available.
"""

from __future__ import annotations

import ctypes
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from gaiascapes import __version__

from .config import AppConfig, resolve_data_dir
from .runtime import module_command


STATIC_DIR = Path(__file__).resolve().parent / "static"
DESKTOP_ICON_PATH = STATIC_DIR / "gaia-scape-desktop-icon.png"
WINDOWS_ICON_PATH = STATIC_DIR / "gaia-scape-desktop-icon.ico"
MACOS_ICON_PATH = STATIC_DIR / "gaia-scape-desktop-icon.icns"
LINUX_APP_ID = "earth.gaia_scape.GaiaScape"
MACOS_APP_NAME = "Gaiascapes"
MACOS_BUNDLE_IDENTIFIER = "earth.gaiascape.GaiaScape"
MACOS_RELAUNCH_MARKER = "GAIA_SCAPE_MACOS_APP_RELAUNCHED"
MACOS_HEADLESS_MARKER = "GAIA_SCAPE_HEADLESS"
DESKTOP_OWNER_PID_ENV = "GAIA_SCAPE_DESKTOP_OWNER_PID"
MACOS_LSREGISTER_PATH = Path(
    "/System/Library/Frameworks/CoreServices.framework/Frameworks/"
    "LaunchServices.framework/Support/lsregister"
)
DEFAULT_WINDOW_WIDTH = 1500
DEFAULT_WINDOW_HEIGHT = 960
DEFAULT_MIN_WIDTH = 960
DEFAULT_MIN_HEIGHT = 640

_direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_windows_icon: Any = None


def _macos_application_support_dir() -> Path:
    """Return the per-user directory containing macOS integration metadata."""
    # Keep existing integration metadata in its established support directory.
    return Path.home() / "Library" / "Application Support" / "Gaia Scape"


def _path_is_in_app_bundle(path: Path) -> bool:
    """Return whether a lexical path is inside a Gaiascapes application bundle."""
    bundle_names = {f"{MACOS_APP_NAME}.app".lower(), "gaia scape.app"}
    return any(parent.name.lower() in bundle_names for parent in path.parents)


def _should_relaunch_for_macos_identity() -> bool:
    """Return whether this desktop process needs a macOS bundle identity."""
    if sys.platform != "darwin":
        return False
    if os.environ.get(MACOS_RELAUNCH_MARKER):
        return False
    if os.environ.get(MACOS_HEADLESS_MARKER):
        return False
    if getattr(sys, "frozen", False):
        return False
    return not _path_is_in_app_bundle(Path(sys.executable))


def _macos_bundle_version() -> str:
    """Return a three-component numeric version suitable for bundle metadata."""
    raw_version = __version__.removeprefix("v")
    components = raw_version.split(".")
    if len(components) == 4 and components[0].isascii() and components[0].isdigit():
        components = components[1:]
    if not components or len(components) > 3 or not all(
        component.isascii() and component.isdigit() for component in components
    ):
        return "1.0.0"
    return ".".join(str(int(component)) for component in components)


def _ensure_macos_app_bundle() -> Path:
    """Create or repair the lightweight bundle used for macOS process identity."""
    bundle_path = _macos_application_support_dir() / f"{MACOS_APP_NAME}.app"
    contents_path = bundle_path / "Contents"
    executable_dir = contents_path / "MacOS"
    resources_dir = contents_path / "Resources"
    executable_path = executable_dir / MACOS_APP_NAME
    info_path = contents_path / "Info.plist"

    executable_dir.mkdir(parents=True, exist_ok=True)
    resources_dir.mkdir(parents=True, exist_ok=True)

    icon_name = MACOS_ICON_PATH.name
    icon_path = resources_dir / icon_name
    if (
        not icon_path.is_file()
        or icon_path.read_bytes() != MACOS_ICON_PATH.read_bytes()
    ):
        temporary_icon = icon_path.with_name(f".{icon_name}.{os.getpid()}.tmp")
        shutil.copyfile(MACOS_ICON_PATH, temporary_icon)
        temporary_icon.replace(icon_path)

    bundle_version = _macos_bundle_version()
    document = {
        "CFBundleDisplayName": MACOS_APP_NAME,
        "CFBundleName": MACOS_APP_NAME,
        "CFBundleExecutable": MACOS_APP_NAME,
        "CFBundleIdentifier": MACOS_BUNDLE_IDENTIFIER,
        "CFBundleIconFile": MACOS_ICON_PATH.stem,
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": bundle_version,
        "CFBundleVersion": bundle_version,
    }
    plist_data = plistlib.dumps(document, sort_keys=True)
    if not info_path.is_file() or info_path.read_bytes() != plist_data:
        temporary_info = info_path.with_name(f".Info.plist.{os.getpid()}.tmp")
        temporary_info.write_bytes(plist_data)
        temporary_info.replace(info_path)

    python_path = Path(sys.executable)
    if not python_path.is_absolute():
        python_path = Path.cwd() / python_path
    target = str(python_path)
    if not executable_path.is_symlink() or os.readlink(executable_path) != target:
        temporary_executable = executable_path.with_name(
            f".{MACOS_APP_NAME}.{os.getpid()}.tmp"
        )
        temporary_executable.unlink(missing_ok=True)
        temporary_executable.symlink_to(target)
        temporary_executable.replace(executable_path)
    return executable_path


def _register_macos_app_bundle(bundle_path: Path) -> None:
    """Refresh LaunchServices metadata so system UI sees the current bundle icon."""
    try:
        completed = subprocess.run(
            [str(MACOS_LSREGISTER_PATH), "-f", str(bundle_path)],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        print(
            f"Gaiascapes could not register its macOS application bundle: {exc}",
            file=sys.stderr,
        )
        return
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit status {completed.returncode}"
        print(
            f"Gaiascapes could not refresh its macOS application icon: {detail}",
            file=sys.stderr,
        )


def relaunch_for_macos_app_identity() -> bool:
    """Replace this process with one launched through the Gaiascapes bundle."""
    if not _should_relaunch_for_macos_identity():
        return False
    try:
        executable_path = _ensure_macos_app_bundle()
        _register_macos_app_bundle(executable_path.parents[2])
        environment = os.environ.copy()
        environment[MACOS_RELAUNCH_MARKER] = "1"
        package_root = str(Path(__file__).resolve().parents[1])
        python_paths = [
            item
            for item in environment.get("PYTHONPATH", "").split(os.pathsep)
            if item
        ]
        if package_root not in python_paths:
            python_paths.insert(0, package_root)
        environment["PYTHONPATH"] = os.pathsep.join(python_paths)
        arguments = [
            str(executable_path),
            "-m",
            "gaiascapes_host.desktop",
            *sys.argv[1:],
        ]
        os.execve(str(executable_path), arguments, environment)
    except OSError as exc:
        print(
            f"Gaiascapes could not establish its macOS application identity: {exc}",
            file=sys.stderr,
        )
        return False
    return True


def configure_macos_app_name() -> None:
    """Set Cocoa's application name before pywebview initializes its menus."""
    try:
        from Foundation import NSBundle, NSProcessInfo

        # Framework Python can retain Python.app's identity after a relaunch.
        # These overrides affect this process only, not the Python installation.
        info = NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = MACOS_APP_NAME
        info["CFBundleDisplayName"] = MACOS_APP_NAME
        NSProcessInfo.processInfo().setProcessName_(MACOS_APP_NAME)
    except Exception as exc:
        print(f"Gaiascapes could not set its macOS app name: {exc}", file=sys.stderr)


def _base_url() -> str:
    configured = os.environ.get("GAIA_SCAPE_GUI_URL")
    if configured:
        return configured.rstrip("/") + "/"
    config = AppConfig.load(resolve_data_dir() / "config.json")
    return f"http://127.0.0.1:{config.http_port}/"


def _int_env(name: str, default: int | None) -> int | None:
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _available_screen_size() -> tuple[int, int] | None:
    """Return the primary display size when the platform exposes it."""
    try:
        if sys.platform == "darwin":
            from AppKit import NSScreen

            screen = NSScreen.mainScreen()
            if screen is not None:
                size = screen.visibleFrame().size
                return int(size.width), int(size.height)
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
        if sys.platform.startswith("linux"):
            import gi

            gi.require_version("Gdk", "3.0")
            from gi.repository import Gdk

            display = Gdk.Display.get_default()
            if display is not None:
                monitor = display.get_primary_monitor() or display.get_monitor(0)
                if monitor is not None:
                    area = monitor.get_workarea()
                    return int(area.width), int(area.height)
    except Exception:
        pass
    return None


def _window_geometry() -> dict[str, int | None]:
    width = max(
        640, _int_env("GAIA_SCAPE_GUI_WIDTH", DEFAULT_WINDOW_WIDTH) or DEFAULT_WINDOW_WIDTH
    )
    height = max(
        480,
        _int_env("GAIA_SCAPE_GUI_HEIGHT", DEFAULT_WINDOW_HEIGHT)
        or DEFAULT_WINDOW_HEIGHT,
    )
    if screen_size := _available_screen_size():
        width = min(width, screen_size[0])
        height = min(height, screen_size[1])
    return {
        "width": width,
        "height": height,
        "x": _int_env("GAIA_SCAPE_GUI_X", None),
        "y": _int_env("GAIA_SCAPE_GUI_Y", None),
    }


def _is_healthy(base_url: str, timeout: float = 1.0) -> bool:
    try:
        with _direct_opener.open(
            base_url.rstrip("/") + "/healthz", timeout=timeout
        ) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def _wait_for_health(base_url: str, process: subprocess.Popen[Any] | None,
                     *, default_retries: int = 120) -> bool:
    retries = max(1, _int_env("GAIA_SCAPE_GUI_RETRIES", default_retries) or default_retries)
    delay = max(0.0, _float_env("GAIA_SCAPE_GUI_RETRY_DELAY", 0.25))
    for _ in range(retries):
        if _is_healthy(base_url):
            return True
        if process is not None and process.poll() is not None:
            return False
        time.sleep(delay)
    return False


def _start_server() -> subprocess.Popen[Any]:
    """Start the web server with this installation's interpreter or helper."""
    environment = os.environ.copy()
    environment[DESKTOP_OWNER_PID_ENV] = str(os.getpid())
    options = {}
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        options.update(stdout=sys.stdout, stderr=sys.stderr,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    return subprocess.Popen(
        module_command("gaiascapes_host"),
        cwd=resolve_data_dir().parent,
        env=environment,
        **options,
    )


def _stop_owned_server(process: subprocess.Popen[Any] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _register_macos_quit_cleanup(stop_server: Callable[[], None]) -> Callable[[], None]:
    """Wait for owned-server cleanup before native menu Quit terminates Python."""
    from AppKit import NSApplicationWillTerminateNotification
    from Foundation import NSNotificationCenter

    center = NSNotificationCenter.defaultCenter()
    # A nil queue runs synchronously on the thread posting the notification.
    observer = center.addObserverForName_object_queue_usingBlock_(
        NSApplicationWillTerminateNotification, None, None,
        lambda _notification: stop_server(),
    )
    return lambda: center.removeObserver_(observer)


def _desktop_exec_arg(value: str) -> str:
    quoted = "".join("\\" + char if char in '\\"`$' else char for char in str(value))
    escaped = quoted.replace("\\", "\\\\").replace("%", "%%")
    return '"' + escaped.replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r") + '"'


def configure_linux_app_identity() -> Path | None:
    """Install the per-user Linux desktop identity used by GTK and Wayland."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        from gi.repository import GLib

        GLib.set_prgname(LINUX_APP_ID)
        GLib.set_application_name("Gaiascapes")
    except Exception as exc:
        print(f"Gaiascapes could not set its Linux application ID: {exc}", file=sys.stderr)

    return write_linux_app_launcher(resolve_data_dir().parent)


def write_linux_app_launcher(runtime_dir: Path) -> Path | None:
    """Create the Linux menu launcher without starting GTK or the application."""
    data_root = Path(
        os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
    ).expanduser()
    applications_dir = data_root / "applications"
    icons_dir = data_root / "icons" / "hicolor" / "512x512" / "apps"
    desktop_path = applications_dir / f"{LINUX_APP_ID}.desktop"
    themed_icon_path = icons_dir / f"{LINUX_APP_ID}.png"
    launcher_path = (Path(sys.executable).resolve() if getattr(sys, "frozen", False)
                     else runtime_dir / "scripts" / "run_gaiascapes_gui.sh")
    desktop_text = "\n".join(
        (
            "[Desktop Entry]",
            "Type=Application",
            "Name=Gaiascapes",
            "Comment=Open the Gaiascapes living Earth soundscape",
            f"Exec={_desktop_exec_arg(str(launcher_path))}",
            "Path=" + str(runtime_dir).replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"),
            f"Icon={LINUX_APP_ID}",
            "Terminal=false",
            "StartupNotify=true",
            "Categories=AudioVideo;Audio;",
            f"StartupWMClass={LINUX_APP_ID}",
            "",
        )
    )
    try:
        applications_dir.mkdir(parents=True, exist_ok=True)
        icons_dir.mkdir(parents=True, exist_ok=True)
        if (
            not themed_icon_path.is_file()
            or themed_icon_path.read_bytes() != DESKTOP_ICON_PATH.read_bytes()
        ):
            temporary_icon = themed_icon_path.with_suffix(".png.tmp")
            shutil.copyfile(DESKTOP_ICON_PATH, temporary_icon)
            temporary_icon.replace(themed_icon_path)
        if not desktop_path.is_file() or desktop_path.read_text(encoding="utf-8") != desktop_text:
            temporary_desktop = desktop_path.with_suffix(".desktop.tmp")
            temporary_desktop.write_text(desktop_text, encoding="utf-8")
            temporary_desktop.replace(desktop_path)
    except OSError as exc:
        print(f"Gaiascapes could not install its Linux desktop entry: {exc}", file=sys.stderr)
        return None
    return desktop_path


def set_macos_app_icon() -> None:
    """Set the running Cocoa application's Dock and app-switcher icon."""
    if not DESKTOP_ICON_PATH.is_file():
        return
    try:
        from AppKit import NSApplication, NSImage
        from PyObjCTools import AppHelper

        def apply_icon() -> None:
            """Apply the packaged icon on the Cocoa application thread."""
            icon = NSImage.alloc().initWithContentsOfFile_(str(DESKTOP_ICON_PATH))
            if icon is not None:
                NSApplication.sharedApplication().setApplicationIconImage_(icon)

        AppHelper.callAfter(apply_icon)
    except Exception as exc:
        print(f"Gaiascapes could not set its macOS app icon: {exc}", file=sys.stderr)


def set_windows_app_icon(window: Any) -> None:
    """Set the WinForms window and taskbar icon after native creation."""
    global _windows_icon
    if not WINDOWS_ICON_PATH.is_file() or window.native is None:
        return
    try:
        from System.Drawing import Icon

        _windows_icon = Icon(str(WINDOWS_ICON_PATH))
        window.native.Icon = _windows_icon
    except Exception as exc:
        print(f"Gaiascapes could not set its Windows app icon: {exc}", file=sys.stderr)


def configure_gui_environment() -> None:
    """Apply Pi/Trixie rendering defaults before GTK and WebKit initialize."""
    os.environ.setdefault("WEBKIT_DISABLE_COMPOSITING_MODE", "1")
    if not sys.platform.startswith("linux"):
        return
    os.environ.setdefault("GDK_BACKEND", "wayland,x11")
    try:
        model = Path("/proc/device-tree/model").read_text()
        release = platform.freedesktop_os_release()
    except (OSError, UnicodeError):
        return
    if "Raspberry Pi" in model and release.get("VERSION_CODENAME") == "trixie":
        # Match Sensorius' workaround for corrupted WebKitGTK/Mesa surfaces.
        os.environ.setdefault("WEBKIT_SKIA_ENABLE_CPU_RENDERING", "1")
        os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")


def _allow_local_gtk_autoplay(window, base_url: str) -> None:
    """Allow unattended recording playback on the native window's local origin."""
    origin = urllib.parse.urlsplit(base_url)
    if origin.scheme not in {"http", "https"} or origin.hostname not in {"127.0.0.1", "::1", "localhost"}:
        return

    from webview.platforms.gtk import gtk, webkit

    # pywebview's GTK before_show event runs before its initial navigation.
    view = window.native
    while isinstance(view, gtk.Bin):
        view = view.get_child()
    if not isinstance(view, webkit.WebView):
        raise RuntimeError("Cannot configure autoplay without the native WebKit view")
    policies = webkit.WebsitePolicies(autoplay=webkit.AutoplayPolicy.ALLOW)

    def decide_policy(_view, decision, decision_type):
        if decision_type != webkit.PolicyDecisionType.NAVIGATION_ACTION:
            return False
        target = urllib.parse.urlsplit(decision.get_navigation_action().get_request().get_uri())
        if (target.scheme, target.netloc) != (origin.scheme, origin.netloc):
            return False
        decision.use_with_policies(policies)
        return True

    view.connect("decide-policy", decide_policy)


def main(*, on_shutdown: Callable[[], None] | None = None, wait_for_server: bool = False) -> int:
    """Display the desktop and finish optional owned-resource cleanup on Quit."""
    if relaunch_for_macos_app_identity():
        return 0
    base_url = _base_url()
    owned_server: subprocess.Popen[Any] | None = None
    shutdown_callback = on_shutdown
    server_stop_lock = threading.Lock()
    configure_gui_environment()

    def stop_owned_server() -> None:
        """Wait for one shared cleanup on window close, menu Quit, or loop exit."""
        nonlocal owned_server, shutdown_callback
        with server_stop_lock:
            try:
                _stop_owned_server(owned_server)
                owned_server = None
            finally:
                if shutdown_callback is not None:
                    shutdown_callback()
                    shutdown_callback = None

    if sys.platform.startswith("linux"):
        if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            print(
                "Gaiascapes GUI not started: no DISPLAY or WAYLAND_DISPLAY is set.",
                file=sys.stderr,
            )
            return 1
        configure_linux_app_identity()

    if sys.platform == "darwin":
        configure_macos_app_name()

    try:
        import webview
    except Exception as exc:
        print(
            f"Gaiascapes GUI not started: pywebview import failed: {exc}",
            file=sys.stderr,
        )
        return 1

    if not wait_for_server and not _is_healthy(base_url):
        if os.environ.get("GAIA_SCAPE_GUI_URL"):
            print(
                f"Gaiascapes GUI not started: {base_url.rstrip('/')} is not ready.",
                file=sys.stderr,
            )
            return 1
        try:
            owned_server = _start_server()
        except OSError as exc:
            print(f"Gaiascapes GUI could not start its server: {exc}", file=sys.stderr)
            return 1

    if not _wait_for_health(base_url, owned_server, default_retries=720 if wait_for_server else 120):
        stop_owned_server()
        print(
            f"Gaiascapes GUI not started: {base_url.rstrip('/')} did not become ready.",
            file=sys.stderr,
        )
        return 1

    remove_quit_observer = None
    try:
        geometry = _window_geometry()
        window = webview.create_window(
            "Gaiascapes · Living Earth",
            base_url,
            width=geometry["width"],
            height=geometry["height"],
            x=geometry["x"],
            y=geometry["y"],
            min_size=(
                min(DEFAULT_MIN_WIDTH, int(geometry["width"])),
                min(DEFAULT_MIN_HEIGHT, int(geometry["height"])),
            ),
            resizable=True,
            frameless=False,
            confirm_close=True,
        )
        window.events.closed += stop_owned_server
        if sys.platform == "darwin":
            remove_quit_observer = _register_macos_quit_cleanup(stop_owned_server)
            window.events.shown += set_macos_app_icon
            webview.start()
        elif sys.platform == "win32":
            window.events.shown += lambda: set_windows_app_icon(window)
            webview.start()
        elif sys.platform.startswith("linux"):
            window.events.before_show += lambda: _allow_local_gtk_autoplay(window, base_url)
            webview.start(gui="gtk", icon=str(DESKTOP_ICON_PATH))
        else:
            webview.start()
    finally:
        try:
            stop_owned_server()
        finally:
            if remove_quit_observer is not None:
                remove_quit_observer()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
