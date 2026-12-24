import fscryptography
from fscryptography import Manager, key
from fscryptography.exceptions import (
    FsCryptographyError,
    InvalidOperationError,
    InvalidSuffixError,
)


def test_public_package_identity_and_version():
    assert fscryptography.__name__ == "fscryptography"
    assert fscryptography.__version__ == "0.3.0"
    assert Manager is not None
    assert key.KEY_SIZE == 32
    assert issubclass(FsCryptographyError, Exception)


def test_semantic_operation_errors_are_public():
    assert fscryptography.InvalidOperationError is InvalidOperationError
    assert fscryptography.InvalidSuffixError is InvalidSuffixError
    assert issubclass(InvalidOperationError, FsCryptographyError)
    assert issubclass(InvalidSuffixError, FsCryptographyError)
