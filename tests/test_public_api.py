import fscryptography
from fscryptography import Manager, key
from fscryptography.exceptions import FsCryptographyError


def test_public_package_identity_and_version():
    assert fscryptography.__name__ == "fscryptography"
    assert fscryptography.__version__ == "0.3.0"
    assert Manager is not None
    assert key.KEY_SIZE == 32
    assert issubclass(FsCryptographyError, Exception)
