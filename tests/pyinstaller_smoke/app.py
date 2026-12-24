from pathlib import Path
from tempfile import TemporaryDirectory

# Import the desktop backend directly so a PyInstaller packaging defect cannot
# be hidden by the runtime selector's intentional ctypes fallback.
from fscryptography import backend as pynacl_backend  # noqa: F401
from fscryptography import Manager, key as key_utils


def main() -> None:
    payload = (
        b"fscryptography PyInstaller integration smoke test.\\n"
        + bytes(range(256)) * 1024
    )
    secret_key = key_utils.encode(bytes(range(32)))

    with TemporaryDirectory(prefix="fscryptography-pyinstaller-") as directory:
        target = Path(directory) / "payload.bin"
        target.write_bytes(payload)

        with Manager(secret_key) as manager:
            manager.file.encrypt.replace(target, replace_suffix=False)
            backend = manager.backend_name
            if backend != "pynacl":
                raise RuntimeError(
                    f"Expected the PyNaCl backend in this cross-platform "
                    f"packaging test, got {backend!r}"
                )
            manager.file.decrypt.replace(target, replace_suffix=False)

        restored = target.read_bytes()
        if restored != payload:
            raise AssertionError("Decrypted payload does not match the original")

    print("PYINSTALLER_SMOKE_OK backend=pynacl")


if __name__ == "__main__":
    main()
