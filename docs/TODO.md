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

## 3. Separate file transformation strategies

Separate the cryptographic transformation from the strategy used to apply its result to the filesystem. Model these semantics through object relationships in the public API.

### Intended API

Expose transformation strategies below each file operation:

```python
manager.file.encrypt.in_place(...)
manager.file.decrypt.in_place(...)

# Future strategy
manager.file.encrypt.replace(...)
manager.file.decrypt.replace(...)
```

- `encrypt` and `decrypt` identify the cryptographic transformation.
- `in_place` and `replace` identify how the transformed result is applied to the filesystem.
- Keep the strategies symmetric between encryption and decryption.
- Do not make consumers select a strategy through boolean flags or unrelated compound function names.

### In-place strategy: implement first

- Add the explicit `manager.file.encrypt.in_place(...)` and `manager.file.decrypt.in_place(...)` API.
- Preserve the original file's logical path.
- Implement the transformation through a temporary output and publish it by replacing the original only after successful completion and verification.
- Do not interpret `in_place` as writing transformed bytes directly over the original file while processing.
- The current implementation already follows this in-place strategy internally through `Manager._transform_in_place()`; the pending work is to expose it explicitly through the new semantic API.

### Replace strategy: future work

- Reserve `manager.file.encrypt.replace(...)` and `manager.file.decrypt.replace(...)` for a separate destination-oriented strategy.
- This strategy produces and publishes a destination distinct from the source.
- Handling of the original source (retain, rename, or remove) must be an explicit policy of that strategy, not an implicit side effect.
- Do not implement this strategy as part of the initial in-place API update.

### Strategy requirements

- Evaluate filesystem capabilities and guarantees against the selected strategy, not merely against the fact that a file can be encrypted or decrypted.
- Keep transformation format and cryptographic semantics independent of the filesystem strategy.
- Preserve the separation of responsibilities: `fscryptography` implements file transformation strategies; `fsresource-tree` exposes filesystem capabilities and guarantees; `rware` selects and orchestrates the strategy.

