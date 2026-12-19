from pathlib import Path
import tempfile

import fscryptography
from fscryptography import Manager, key


package_file = Path(fscryptography.__file__).resolve()
source_root = Path(__file__).resolve().parents[1]

assert source_root not in package_file.parents, (
    f"Imported fscryptography from the source checkout: {package_file}"
)

secret = key.generate()
assert isinstance(secret, str)
assert len(key.decode(secret)) == 32

original = b"fscryptography clean-install smoke test\\x00\\xff" * 4096

with tempfile.TemporaryDirectory(prefix="fscryptography-install-") as directory:
    target = Path(directory) / "payload.bin"
    target.write_bytes(original)

    with Manager(secret) as manager:
        manager.file.encrypt.replace(target, replace_suffix=False)
        assert manager.backend_name == "pynacl", manager.backend_name
        encrypted = target.read_bytes()
        assert encrypted != original

        manager.file.decrypt.replace(target, replace_suffix=False)
        assert manager.backend_name == "pynacl", manager.backend_name

    assert target.read_bytes() == original

print(f"PASS: installed package imported from {package_file}")
print("PASS: Base64 key generation, encryption and decryption via PyNaCl")
