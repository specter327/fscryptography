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

### Internal representation: mutable binary key

- Decode the Base64 key once when it enters the manager.
- Keep the manager-owned key in a mutable `bytearray` so `close()` can overwrite that buffer.
- Convert to `bytes` only at the backend boundary for cryptographic processing.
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

# Transform files using an explicit filesystem strategy
manager.file.encrypt.replace(...)
manager.file.decrypt.replace(...)
```

### API structure

- `fscryptography.Manager` represents the cryptographic context.
- `manager.file` exposes operations that act on filesystem files within that context.
- File operations use concise semantic names: `encrypt`, `decrypt`, and `hash`.
- The manager owns the cryptographic context, so consumers should not need to pass the key or recreate the context for every operation.
- The initial public API exposes `replace` as the filesystem transformation strategy. `in_place` is explicitly out of scope.
- Review and replace the current public naming where appropriate; avoid retaining compound underscore-based names as the primary interface.

### Path handling

File operations receive a filesystem resource path.

- Accept both absolute and relative paths.
- Resolve relative paths to absolute paths before processing.
- Relative paths are interpreted from the process's current working directory.
- Keep path resolution within `fscryptography`; this API does not make `fscryptography` depend on `fsresource-tree`.

## 3. Separate filesystem write strategies from processing granularity

The filesystem write strategy determines where transformed bytes are written. Processing granularity determines whether input is handled as a whole or in bounded blocks. These are independent design dimensions.

### Target API

The initial public API exposes:

```python
manager.file.encrypt.replace(path, replace_suffix=True)
manager.file.decrypt.replace(path, replace_suffix=True)
```

- `encrypt` and `decrypt` identify the cryptographic transformation.
- `replace` identifies the publication strategy.
- The API does not expose `in_place` in its initial version.
- Do not make consumers select a strategy through boolean flags, except for the explicitly defined `replace_suffix` option controlling filename changes.
- The implementation transforms into a separate temporary file and publishes only after successful transformation and source-stability verification.
- When the destination is the original path, publication uses atomic replacement. When the filename changes, the destination is published without overwriting and the source is removed only after publication succeeds; this two-path transition is not a single atomic filesystem operation.

### `replace` strategy

- Read the original file, either as a whole or in blocks.
- Transform the content and write the result to a separate temporary file.
- Complete transformation and required authentication/integrity checks before publication.
- When the destination is the original path, atomically replace that path with the completed temporary output.
- When the filename changes, publish to the distinct destination without overwriting and remove the original only after publication succeeds; this two-path transition is not a single atomic operation.
- Retain the original unchanged if transformation or destination publication fails.
- Use an appropriate same-filesystem temporary location when required for atomic replacement.
- Treat durability synchronization and temporary-resource cleanup as separate guarantees that must be handled and reported.

### Configurable filename suffix during replacement

Both replacement operations accept:

```python
replace(path, replace_suffix: bool = True)
```

- When `replace_suffix=True`, encryption appends the manager's configured suffix to the original filename. For example, `document.pdf` becomes `document.pdf.fscrypt` when the configured suffix is `"fscrypt"`.
- When `replace_suffix=False`, encryption retains the original filename, for example `document.pdf` remains `document.pdf`.
- For decryption, when `replace_suffix=True`, remove the configured suffix from the encrypted filename after successful decryption, if that suffix is present. For example, `document.pdf.fscrypt` becomes `document.pdf`.
- When `replace_suffix=False`, decryption retains the encrypted filename even though its content has been decrypted.
- The suffix operation changes the destination filename, not the cryptographic content format. It must be coordinated with the successful replacement so that a failed transformation does not leave a misleading filename or lose the original.
- The suffix is a naming convention, never proof of cryptographic state. A suffix must not block encryption when the content does not verify. The consumer is responsible for maintaining consistency between the configured suffix, the `replace_suffix` option, and the actual cryptographic state.
- Define behavior for collisions, paths whose names do not end with the configured suffix during decryption, and cases where no suffix is configured. Do not silently overwrite an unrelated destination.

### `in_place` scope

Direct modification of the original file is not part of the initial public API.
It must not be exposed as an alias for `replace`. Reconsider it only through
a separate design and safety review.

### Whole-file and block-based processing

The `replace` strategy uses block-based processing, subject to the cryptographic format and publication-safety requirements.

- Whole-file processing can reduce Python-level loop and I/O-call overhead, and may be competitive for small files. Its memory consumption grows with input and output size, making it unsuitable as a universal default.
- Block-based processing bounds memory use and supports large files. Very small blocks add iteration, I/O, and per-message cryptographic overhead; very large blocks increase memory pressure.
- A whole-file buffer does not, by itself, make direct in-place writes safe. Output-size changes and failure behavior still need to be addressed.
- The current SecretStream backend already processes files in bounded 64 KiB segments. It is not a whole-file implementation.
- Do not assume that whole-file processing is always faster for small files or that increasing block size always improves large-file throughput.
- Before exposing a public processing-mode switch, benchmark representative small, medium, and large files, comparing multiple block sizes against the current 64 KiB baseline. Measure throughput, peak memory, and latency on supported environments.
- Prefer a safe bounded-memory default. If configuration is exposed, first evaluate a configurable block size or measured automatic policy; do not promise a performance improvement without benchmark evidence.

### Responsibilities

- `fscryptography` owns cryptographic transformation and file write strategies.
- `fsresource-tree` exposes filesystem abstractions and capabilities; it does not own cryptographic transformations.
- `rware` selects and orchestrates the strategies exposed by the libraries.
- Keep the on-disk cryptographic format independent of the filesystem write strategy.

See [FILE_TRANSFORMATION.md](FILE_TRANSFORMATION.md) for the detailed strategy definitions, processing trade-offs, and implementation constraints.

## 4. File status checks and configurable marker suffix

Add a status interface that exposes two independent checks. The configured filename marker is a workflow convention; it must not be treated as proof of the cryptographic state of the file.

### Manager configuration

Extend the intended constructor signature:

```python
fscryptography.Manager(key: str, suffix: str | None = Manager.DEFAULT_SUFFIX)
```

- `key` remains the Base64-encoded public key representation.
- `suffix` configures the filename suffix used as the encryption marker.
- If the consumer omits `suffix`, use `"fscrypt"` by default.
- The marker suffix is optional configuration: consumers may choose a different suffix. Define and document consistently how the configured value maps to the filename marker (including separator/leading-dot handling).
- A custom marker is a consumer-managed convention. The consumer is responsible for keeping it consistent with actual file transformations; an inconsistent marker can mislead the consumer and produce false status results.
- Marker configuration must remain independent of the cryptographic file format.

### Suffix management

Expose explicit methods to inspect and change the manager's configured suffix:

```python
manager.change_suffix(new_suffix: str | None)
manager.export_suffix() -> str | None
```

- `change_suffix(new_suffix)` updates the suffix used by subsequent status checks and replacement operations. It changes configuration only; it does not rename existing files.
- `export_suffix()` returns the currently configured suffix, or `None` when no suffix is configured.
- Keep the suffix configuration centralized in the manager so `manager.file.status` and `manager.file.encrypt/decrypt.replace` use the same value.
- Define validation and normalization rules, including whether separators are supplied by the caller or managed by the library.
- A consumer changing the suffix is responsible for keeping existing filenames and future operations consistent with the new convention.

### Status API

The target interface is:

```python
manager.file.status.is_encrypted(path) -> bool
manager.file.status.verify_encrypted(path) -> bool
```

#### `is_encrypted(path)`

- Check only whether the file's name ends with the configured marker suffix.
- Do not open, read, parse, or inspect the file content.
- Return `True` when the configured marker is present in the filename; otherwise return `False`.
- This is a filename-convention check only. It does not establish that the file is encrypted, valid, intact, or decryptable.
- When no suffix is configured, return `False`; a missing marker configuration must not be mistaken for proof that a file is encrypted.

#### `verify_encrypted(path)`

- Inspect the file content to determine whether it conforms to the encrypted-file format produced by this library.
- Do not use the filename marker as evidence; verification must be based on the content.
- Validate the format sufficiently to distinguish a valid encrypted stream from plaintext, malformed data, truncated data, and unsupported formats.
- Account for the authenticated structure of the current SecretStream format. Merely matching a magic header or file prefix is not sufficient to claim that the complete encrypted content is valid.
- Full verification requires the manager's key and checks every authenticated segment and the final stream marker without writing plaintext to disk.
- Return `False` for malformed, truncated, unsupported, or unauthenticated content. Propagate operational filesystem errors rather than converting them to `False`.

The two methods answer different questions and must not be used as substitutes for one another: `is_encrypted` checks the configured name marker, while `verify_encrypted` checks the cryptographic file content.

## Implementation notes

- Inspect the current implementation before changing it. Some requirements may already be partially implemented.
- Update public exports, type annotations, documentation, and tests consistently with the final API.
- Preserve compatibility only where it is deliberate; do not let legacy names dictate the new public design.


## 5. Migrate consumers to the new public API

The semantic, object-oriented API and explicit filesystem transformation strategies defined above are the target public contract for `fscryptography`. This is a deliberate evolution of the library's public interface, not merely an internal refactor or a naming cleanup.

Once the new API has been implemented, tested, and stabilized, migrate the consumers of `fscryptography` to that contract.

### Implementation and migration order

1. Finalize the public API contracts and unresolved behavior documented in this TODO.
2. Implement the new API in `fscryptography`, preserving the valuable internal guarantees of the current implementation where applicable: bounded-memory SecretStream processing, backend separation, locking, source-stability checks, temporary-file publication, atomic replacement, and specialized exceptions.
3. Add and run comprehensive tests for the new API, including failure handling, path resolution, key and suffix management, status verification, and each supported transformation strategy.
4. Validate the implementation on Termux/Android and on the other platforms explicitly supported by the project. Do not claim support for an unvalidated platform.
5. Migrate `rware` and its `AssuranceEngine` to the stabilized API.
6. Review and migrate any other consumers, examples, and integrations that depend on the previous public contract.
7. Update dependency pins, package metadata, documentation, examples, type annotations, exports, and tests so that all consumers target mutually compatible revisions.

### Consumer responsibilities

- `fscryptography` remains responsible for cryptographic operations, file-content hashing, cryptographic format validation, and the implementation of its file transformation strategies.
- `rware` remains responsible for application-level orchestration, CLI/web interfaces, workflow policy, and the `AssuranceEngine`. The `AssuranceEngine` must not be moved into either library.
- Update `AssuranceEngine` to use the new file hash and status/verification interfaces where appropriate. Its design must distinguish content equality, cryptographic-format/authentication verification, and filename-marker conventions; these checks provide different guarantees and must not be conflated.
- Update `rware` to use the new Base64 key contract, manager configuration, the `replace` strategy, suffix behavior, and status interfaces as applicable.
- Keep `fsresource-tree` independent of cryptography and content IO. It must not acquire responsibilities that belong to `fscryptography` or `rware`.
- Keep `fscryptography` independent of `fsresource-tree`; file operations resolve and handle paths within `fscryptography` itself.
- Do not migrate consumers against an API that is still changing. Stabilize and validate the library contract first.

### Expected outcome

This migration should produce a more expressive, capable, and reusable `fscryptography` API while enriching `rware` with stronger orchestration and assurance capabilities. Cryptographic implementation details remain encapsulated in `fscryptography`; application-level coordination and evaluation of guarantees remain in `rware`.
