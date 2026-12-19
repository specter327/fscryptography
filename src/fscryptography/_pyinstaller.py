"""PyInstaller hook discovery for fscryptography."""

from pathlib import Path


def get_hook_dirs() -> list[str]:
    """Return the directory containing fscryptography's PyInstaller hooks."""

    return [str(Path(__file__).with_name("hooks"))]
