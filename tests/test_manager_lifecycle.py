from __future__ import annotations

import pytest

from fscryptography import Manager, key
from fscryptography.exceptions import SourceAccessError


def test_manager_accepts_base64_key():
    secret = key.generate()
    manager = Manager(secret)

    try:
        assert bytes(manager._key) == key.decode(secret)
        assert manager.export_key() == secret
    finally:
        manager.close()


def test_manager_zeroizes_key_and_rejects_operations_after_close(tmp_path):
    target = tmp_path / "source.bin"
    target.write_bytes(b"payload")
    manager = Manager(key.generate())

    manager.close()

    assert manager._closed is True
    assert bytes(manager._key) == b"\\x00" * 32

    with pytest.raises(RuntimeError, match="cerrado"):
        manager.file.encrypt.replace(target)

    assert target.read_bytes() == b"payload"


def test_manager_rejects_symbolic_link_without_modifying_target(tmp_path):
    target = tmp_path / "target.bin"
    link = tmp_path / "link.bin"
    original = b"do not modify through symlink"
    target.write_bytes(original)

    try:
        link.symlink_to(target)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"Symbolic links are unavailable: {exc}")

    manager = Manager(key.generate())
    try:
        with pytest.raises(SourceAccessError):
            manager.file.encrypt.replace(link, replace_suffix=False)
    finally:
        manager.close()

    assert target.read_bytes() == original
    assert link.is_symlink()
