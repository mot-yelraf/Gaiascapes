"""Keep the Debian desktop stack supplied by the destination system.

PyInstaller collects GTK dependencies from the build host, but WebKitGTK is
loaded at runtime from the destination's GI typelibs. Both must use the same
native libraries when the distribution upgrades either stack.
"""

import shutil
import subprocess
import sysconfig
from pathlib import Path


DESKTOP_LIBRARIES = ("libgtk-3.so.0", "libwebkit2gtk-4.1.so.0", "libgirepository-1.0.so.1")


def use_system_desktop_stack(bundle: Path) -> None:
    """Remove bundled copies of the native libraries used by system WebKitGTK."""
    library_dir = Path("/usr/lib") / sysconfig.get_config_var("MULTIARCH")
    system_libraries = set(DESKTOP_LIBRARIES)
    for name in DESKTOP_LIBRARIES:
        library = library_dir / name
        if not library.is_file():
            raise RuntimeError(f"Linux desktop build dependency is missing: {library}")
        linked_libraries = subprocess.check_output(["ldd", str(library)], text=True)
        for line in linked_libraries.splitlines():
            soname, separator, target = line.strip().partition(" => ")
            if separator:
                if target == "not found":
                    raise RuntimeError(f"{library} requires missing library {soname}")
                system_libraries.add(soname)

    internal = bundle / "_internal"
    # Keep the bundled Python, PyGObject extension, and wheel-private libraries.
    for entry in internal.iterdir():
        if entry.name in system_libraries:
            entry.unlink()
    typelibs = internal / "gi_typelibs"
    if typelibs.is_dir():
        shutil.rmtree(typelibs)
