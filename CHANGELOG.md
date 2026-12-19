# Changelog

## 0.3.0 — unreleased

- Replaces the previous Google Tink implementation with libsodium XChaCha20-Poly1305 SecretStream.
- Rebrands the streaming implementation from `crypt-stream` / `crypt_stream` to `fscryptography`.
- Adds a bundled libsodium ctypes backend and Android ARM64 wheel support.
- Changes the encrypted-file format and public API. Files produced by versions 0.1.0 and 0.2.0 are not compatible with this implementation.
- Retires the former Tink-based name/directory operations and password-protected MasterKey container; this release focuses on authenticated file-content streaming.
- Carries forward the key, backend, manager lifecycle, integrity, ctypes runtime and PyInstaller test coverage.
