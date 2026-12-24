from __future__ import annotations

import pytest

from fscryptography import key


def test_generated_key_is_base64_and_decodes_to_32_bytes():
    secret = key.generate()

    assert isinstance(secret, str)
    assert len(key.decode(secret)) == key.KEY_SIZE
    assert key.encode(key.decode(secret)) == secret


@pytest.mark.parametrize("secret", [b"", b"x", b"x" * 31, b"x" * 33])
def test_encode_rejects_invalid_key_lengths(secret):
    with pytest.raises(ValueError):
        key.encode(secret)


@pytest.mark.parametrize("secret", ["not-bytes", bytearray(b"x" * 32), None])
def test_encode_requires_bytes(secret):
    with pytest.raises(TypeError):
        key.encode(secret)


@pytest.mark.parametrize("encoded", ["!", "%%%=", "abcd====", ""])
def test_decode_rejects_invalid_or_wrong_length_base64(encoded):
    with pytest.raises(ValueError):
        key.decode(encoded)


def test_decode_requires_string():
    with pytest.raises(TypeError):
        key.decode(b"eA==")


@pytest.mark.parametrize("secret", [b"", b"x" * 31, b"x" * 33])
def test_decode_rejects_wrong_decoded_key_length(secret):
    import base64

    encoded = base64.b64encode(secret).decode("ascii")

    with pytest.raises(ValueError):
        key.decode(encoded)
