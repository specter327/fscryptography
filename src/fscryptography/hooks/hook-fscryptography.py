"""Collect fscryptography backends and preserve bundled libsodium paths."""

import importlib.util
from pathlib import Path

import fscryptography

hiddenimports = [
    "fscryptography.api",
    "fscryptography.manager",
    "fscryptography.exceptions",
    "fscryptography.key",
    "fscryptography.backends.selector",
    "fscryptography.backends.ctypes_backend",
    "fscryptography._native.bindings",
    "fscryptography._native.loader",
]

# PyNaCl is optional. Include its backend and CFFI's native extension only
# when they are installed in the environment used to build the frozen app.
if importlib.util.find_spec("nacl") is not None:
    hiddenimports.append("fscryptography.backend")
    if importlib.util.find_spec("_cffi_backend") is not None:
        hiddenimports.append("_cffi_backend")

# Preserve the relative package path. The native loader resolves binaries at
# fscryptography/_native/lib/<platform>/, so flattening them into fscryptography/
# would make --onefile and --onedir bundles fail at runtime.
package_dir = Path(fscryptography.__file__).resolve().parent
native_dir = package_dir / "_native" / "lib"

binaries = []
if native_dir.is_dir():
    for binary in native_dir.rglob("*"):
        if not binary.is_file():
            continue
        name = binary.name.lower()
        if ".so" not in name and binary.suffix.lower() not in {".dll", ".dylib"}:
            continue
        destination = Path("fscryptography") / binary.relative_to(package_dir).parent
        binaries.append((str(binary), destination.as_posix()))
