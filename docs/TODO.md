# TODO

This document tracks planned API and design updates for `fscryptography`.

## 1. Update key representation

Establish a strict boundary between the public API representation and the internal cryptographic representation.

### Public API: Base64 strings

Keys exposed to consumers must use Base64-encoded `str` values.

```python
fscryptography.key.generate() -> str

manager = fscryptography.Manager(key: str)

manager.export_key() -> str
manager.change_key(new_key: str)
```

- `key.generate()` generates a key and returns it encoded in Base64.
- `Manager(key=...)` accepts a Base64-encoded key.
- `manager.export_key()` returns the current key encoded in Base64.
- `manager.change_key(new_key)` accepts a Base64-encoded key and updates the manager's internal key.

### Internal representation: binary bytes

- Decode the Base64 key when it enters the manager.
- Keep the internal key as `bytes` for cryptographic processing.
- Encode the key when it leaves the public API.
- Avoid repeated Base64 conversions during cryptographic operations.
- Consumers should not need to know or manipulate the binary representation.

### Explicit conversion helpers

Keep these public helpers in `fscryptography.key`:

```python
fscryptography.key.encode(...)
fscryptography.key.decode(...)
```

They support explicit conversions for alternative use cases and integrations. They are not part of the normal workflow, because the public API performs the conversions at its boundaries.

## 2. Update API semantics

Redesign the public API to be more natural, readable, and simple. Prefer semantic object relationships and short operation names over underscore-separated or compound function names.

### Intended usage

```python
import fscryptography

# Generate a key
secret_key = fscryptography.key.generate()

# Create the context manager
manager = fscryptography.Manager(key=secret_key)

# Perform file operations through the manager's file context
manager.file.encrypt(...)
manager.file.decrypt(...)
manager.file.hash(...)
```

### API structure

- `fscryptography.Manager` represents the cryptographic context.
- `manager.file` exposes operations that act on filesystem files within that context.
- File operations should use concise semantic names: `encrypt()`, `decrypt()`, and `hash()`.
- The manager owns the cryptographic context, so consumers should not need to pass the key or recreate the context for every operation.
- Review and replace the current public naming where appropriate; avoid retaining compound underscore-based names as the primary interface.

### Path handling

File operations receive a filesystem resource path.

- Accept both absolute and relative paths.
- Resolve relative paths to absolute paths before processing.
- Relative paths are interpreted from the process's current working directory.
- Keep path resolution within `fscryptography`; this API does not make `fscryptography` depend on `fsresource-tree`.

## Implementation notes

- Inspect the current implementation before changing it. Some requirements may already be partially implemented.
- Update public exports, type annotations, documentation, and tests consistently with the final API.
- Preserve compatibility only where it is deliberate; do not let legacy names dictate the new public design.
