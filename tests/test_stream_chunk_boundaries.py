from __future__ import annotations

import pytest

from fscryptography import Manager, key


@pytest.mark.parametrize(
    "size",
    [0, 1, 2, 65535, 65536, 65537, 131071, 131072, 131073],
)
def test_authenticated_stream_round_trip_at_chunk_boundaries(tmp_path, size):
    source = tmp_path / f"payload-{size}.bin"
    original = bytes((index * 31) % 256 for index in range(size))
    source.write_bytes(original)

    with Manager(key.generate(), suffix=None) as manager:
        manager.file.encrypt.in_place(source)

        assert source.is_file()
        assert manager.file.status.verify_encrypted(source)

        manager.file.decrypt.in_place(source)

    assert source.read_bytes() == original
    assert list(tmp_path.glob(f".payload-{size}.bin.*")) == []
