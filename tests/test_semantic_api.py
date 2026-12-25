from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

import pytest

from fscryptography import Manager, key
from fscryptography.exceptions import (
    DestinationExistsError,
    InvalidKeyError,
    InvalidOperationError,
    InvalidSuffixError,
)



def test_in_place_encrypt_and_decrypt_preserve_the_path(tmp_path):
    source = tmp_path / "document.bin"
    original = b"in-place semantic transformation" * 4096
    source.write_bytes(original)

    with Manager(key.generate()) as manager:
        encrypted = manager.file.encrypt.in_place(source)

        assert encrypted == source
        assert source.is_file()
        assert not (tmp_path / "document.bin.fscrypt").exists()
        assert manager.file.status.verify_encrypted(source)

        restored = manager.file.decrypt.in_place(source)

        assert restored == source
        assert source.read_bytes() == original
        assert not (tmp_path / "document.bin.fscrypt").exists()
        assert not manager.file.status.verify_encrypted(source)


def test_in_place_preserves_source_permissions(tmp_path):
    source = tmp_path / "private.bin"
    source.write_bytes(b"permission preservation")
    source.chmod(0o640)

    with Manager(key.generate(), suffix=None) as manager:
        result = manager.file.encrypt.in_place(source)
        assert result == source
        assert source.stat().st_mode & 0o777 == 0o640

def test_semantic_api_encrypt_status_hash_and_decrypt(tmp_path):
    source = tmp_path / "document.bin"
    original = b"semantic api round trip" * 8192
    source.write_bytes(original)

    with Manager(key.generate()) as manager:
        expected_hash = hashlib.sha256(original).hexdigest()
        assert manager.file.hash.sha256(source) == expected_hash

        encrypted = manager.file.encrypt.replace(source)

        assert encrypted == tmp_path / "document.bin.fscrypt"
        assert encrypted.is_file()
        assert not source.exists()
        assert manager.file.status.is_encrypted(encrypted)
        assert manager.file.status.verify_encrypted(encrypted)

        restored = manager.file.decrypt.replace(encrypted)

        assert restored == source
        assert restored.read_bytes() == original
        assert not manager.file.status.verify_encrypted(restored)


@pytest.mark.skipif(os.name != "posix", reason="libc link fallback is POSIX-specific")
def test_native_publication_fallback_is_atomic_and_never_overwrites(tmp_path, monkeypatch):
    from fscryptography import api

    source = tmp_path / "temporary.bin"
    destination = tmp_path / "published.bin"
    source.write_bytes(b"transformed")
    monkeypatch.setattr(api.os, "link", None, raising=False)

    libc = api.ctypes.CDLL(None, use_errno=True)

    class FailingLink:
        def __call__(self, source_path, destination_path):
            api.ctypes.set_errno(api.errno.EPERM)
            return -1

    class RenameFallbackLibC:
        def __init__(self):
            self.link = FailingLink()
            self.renameat2 = libc.renameat2

    monkeypatch.setattr(api.ctypes, "CDLL", lambda *args, **kwargs: RenameFallbackLibC())

    api._publish_no_overwrite(source, destination)

    assert destination.read_bytes() == b"transformed"
    assert not source.exists()

    source.write_bytes(b"second transformed")
    destination.write_bytes(b"foreign")
    with pytest.raises(FileExistsError):
        api._publish_no_overwrite(source, destination)

    assert source.read_bytes() == b"second transformed"
    assert destination.read_bytes() == b"foreign"


def test_suffix_does_not_block_encryption_of_plaintext(tmp_path):
    source = tmp_path / "already.named.fscrypt"
    source.write_bytes(b"plaintext despite suffix")

    with Manager(key.generate()) as manager:
        result = manager.file.encrypt.replace(source)

        assert result == source
        assert manager.file.status.is_encrypted(result)
        assert manager.file.status.verify_encrypted(result)


def test_encryption_rejects_content_already_encrypted_without_suffix(tmp_path):
    source = tmp_path / "opaque.data"

    with Manager(key.generate(), suffix=None) as manager:
        source.write_bytes(b"payload")
        manager.file.encrypt.replace(source, replace_suffix=False)

        with pytest.raises(InvalidOperationError):
            manager.file.encrypt.replace(source, replace_suffix=False)


def test_encryption_rejects_verified_ciphertext_even_when_suffix_is_present(
    tmp_path,
):
    source = tmp_path / "payload.fscrypt"
    source.write_bytes(b"payload")

    with Manager(key.generate()) as manager:
        manager.file.encrypt.replace(source)

        with pytest.raises(InvalidOperationError):
            manager.file.encrypt.replace(source)


def test_decryption_requires_valid_ciphertext_not_a_suffix(tmp_path):
    source = tmp_path / "not-really-encrypted.fscrypt"
    source.write_bytes(b"plain text")

    with Manager(key.generate()) as manager:
        with pytest.raises(InvalidOperationError):
            manager.file.decrypt.replace(source)

        assert source.read_bytes() == b"plain text"


def test_destination_collision_is_detected_before_transformation(tmp_path):
    source = tmp_path / "document.bin"
    destination = tmp_path / "document.bin.fscrypt"
    original = b"preserve source"
    source.write_bytes(original)
    destination.write_bytes(b"preserve destination")

    with Manager(key.generate()) as manager:
        with pytest.raises(DestinationExistsError):
            manager.file.encrypt.replace(source)

    assert source.read_bytes() == original
    assert destination.read_bytes() == b"preserve destination"


def test_manager_key_and_suffix_management(tmp_path):
    first_key = key.generate()
    second_key = key.generate()

    with Manager(first_key) as manager:
        assert manager.export_key() == first_key
        assert manager.export_suffix() == Manager.DEFAULT_SUFFIX

        manager.change_key(second_key)
        assert manager.export_key() == second_key

        manager.change_suffix("encrypted")
        assert manager.export_suffix() == "encrypted"

        manager.change_suffix(None)
        assert manager.export_suffix() is None


@pytest.mark.parametrize("suffix", ["", ".", "..", ".hidden", "a/b", "a\\b"])
def test_invalid_suffix_is_rejected(suffix):
    with pytest.raises(InvalidSuffixError):
        Manager(key.generate(), suffix=suffix)


def test_closed_manager_rejects_operations(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")
    manager = Manager(key.generate())
    manager.close()

    with pytest.raises(RuntimeError):
        manager.file.hash.sha256(source)

    with pytest.raises(RuntimeError):
        manager.export_key()



def test_change_key_waits_for_active_transformation(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")
    transformation_started = threading.Event()
    allow_transformation_to_finish = threading.Event()
    key_change_finished = threading.Event()
    failures = []

    class BlockingBackend:
        def verify_file(self, path, secret):
            return Path(path).name == "transformed.tmp"

        def encrypt_file(self, input_path, output_path, secret):
            transformation_started.set()
            if not allow_transformation_to_finish.wait(timeout=5):
                raise TimeoutError("test did not release the transformation")
            Path(output_path).write_bytes(b"encrypted")

        def decrypt_file(self, input_path, output_path, secret):
            raise AssertionError("Unexpected decryption")

        def close(self):
            pass

    manager = Manager(key.generate(), backend_factory=BlockingBackend)

    def encrypt():
        try:
            manager.file.encrypt.replace(source, replace_suffix=False)
        except BaseException as exc:
            failures.append(exc)

    def change_key():
        try:
            manager.change_key(key.generate())
        except BaseException as exc:
            failures.append(exc)
        finally:
            key_change_finished.set()

    operation_thread = threading.Thread(target=encrypt)
    key_thread = threading.Thread(target=change_key)

    operation_thread.start()
    assert transformation_started.wait(timeout=2)

    key_thread.start()
    assert not key_change_finished.wait(timeout=0.1)

    allow_transformation_to_finish.set()
    operation_thread.join(timeout=5)
    key_thread.join(timeout=5)

    try:
        assert not operation_thread.is_alive()
        assert not key_thread.is_alive()
        assert failures == []
        assert key_change_finished.is_set()
        assert source.read_bytes() == b"encrypted"
    finally:
        manager.close()



def test_public_manager_rejects_binary_keys():
    with pytest.raises(TypeError):
        Manager(b"x" * 32)


def test_wrong_key_does_not_verify_ciphertext(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"authenticated payload")

    with Manager(key.generate(), suffix=None) as encryptor:
        encryptor.file.encrypt.replace(source, replace_suffix=False)

    with Manager(key.generate(), suffix=None) as verifier:
        assert not verifier.file.status.is_encrypted(source)
        assert not verifier.file.status.verify_encrypted(source)
        with pytest.raises(InvalidOperationError):
            verifier.file.decrypt.replace(source, replace_suffix=False)


def test_destination_created_during_transform_is_never_overwritten(tmp_path):
    source = tmp_path / "document.bin"
    destination = tmp_path / "document.bin.fscrypt"
    original = b"keep the original"
    foreign_content = b"created concurrently"
    source.write_bytes(original)

    class RacingBackend:
        def verify_file(self, path, secret):
            return Path(path).name == "transformed.tmp"

        def encrypt_file(self, input_path, output_path, secret):
            Path(output_path).write_bytes(b"transformed")
            destination.write_bytes(foreign_content)

        def decrypt_file(self, input_path, output_path, secret):
            raise AssertionError("Unexpected decryption")

        def close(self):
            pass

    with Manager(key.generate(), backend_factory=RacingBackend) as manager:
        with pytest.raises(DestinationExistsError):
            manager.file.encrypt.replace(source)

    assert source.read_bytes() == original
    assert destination.read_bytes() == foreign_content



def test_decryption_of_verified_file_without_suffix_keeps_filename(tmp_path):
    source = tmp_path / "opaque.data"
    original = b"ciphertext with no filename marker"

    with Manager(key.generate(), suffix=None) as manager:
        source.write_bytes(original)
        encrypted = manager.file.encrypt.replace(source)
        assert encrypted == source
        assert manager.file.status.verify_encrypted(source)

        restored = manager.file.decrypt.replace(source)
        assert restored == source
        assert restored.read_bytes() == original




def test_transform_closes_backend_after_success_and_failure(tmp_path):
    created = []

    class TrackingBackend:
        def __init__(self, fail=False):
            self.fail = fail
            self.closed = False
            created.append(self)

        def verify_file(self, path, secret):
            return Path(path).name == "transformed.tmp"

        def encrypt_file(self, input_path, output_path, secret):
            if self.fail:
                raise RuntimeError("simulated backend failure")
            Path(output_path).write_bytes(b"ciphertext")

        def decrypt_file(self, input_path, output_path, secret):
            raise AssertionError("Unexpected decryption")

        def close(self):
            self.closed = True

    source = tmp_path / "success.bin"
    source.write_bytes(b"plaintext")
    with Manager(key.generate(), suffix=None, backend_factory=TrackingBackend) as manager:
        manager.file.encrypt.replace(source, replace_suffix=False)

    assert created
    assert all(backend.closed for backend in created)

    created.clear()
    failed_source = tmp_path / "failure.bin"
    failed_source.write_bytes(b"plaintext")

    def failing_factory():
        backend = TrackingBackend(fail=True)
        return backend

    with Manager(key.generate(), suffix=None, backend_factory=failing_factory) as manager:
        with pytest.raises(RuntimeError, match="simulated backend failure"):
            manager.file.encrypt.replace(failed_source, replace_suffix=False)

    assert created
    assert all(backend.closed for backend in created)
    assert failed_source.read_bytes() == b"plaintext"
    assert list(tmp_path.glob(".failure.bin.*")) == []

def test_invalid_key_or_suffix_change_preserves_manager_configuration():
    original_key = key.generate()

    with Manager(original_key) as manager:
        with pytest.raises(InvalidKeyError):
            manager.change_key("not valid base64")

        assert manager.export_key() == original_key

        with pytest.raises(InvalidSuffixError):
            manager.change_suffix("../invalid")

        assert manager.export_suffix() == Manager.DEFAULT_SUFFIX


def test_verify_encrypted_does_not_create_per_file_lock(tmp_path, monkeypatch):
    source = tmp_path / "document.bin"
    source.write_bytes(b"verification without lock-file churn")
    manager = Manager(key.generate())

    def unexpected_lock(*args, **kwargs):
        raise AssertionError("read-only verification must not acquire a file lock")

    monkeypatch.setattr(manager, "_lock_resources", unexpected_lock)
    try:
        encrypted = manager.file.encrypt.replace(source)
        assert manager.file.status.verify_encrypted(encrypted)
        assert not manager.file.status.verify_encrypted(tmp_path / "missing.bin")
    finally:
        manager.close()
