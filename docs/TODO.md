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

# Transform files using an explicit filesystem strategy
manager.file.encrypt.replace(...)
manager.file.decrypt.replace(...)
```

### API structure

- `fscryptography.Manager` represents the cryptographic context.
- `manager.file` exposes operations that act on filesystem files within that context.
- File operations use concise semantic names: `encrypt`, `decrypt`, and `hash`.
- The manager owns the cryptographic context, so consumers should not need to pass the key or recreate the context for every operation.
- Each cryptographic operation exposes its filesystem transformation strategies as semantic members, such as `replace` and `in_place`.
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

The primary target API is:

```python
manager.file.encrypt.replace(path)
manager.file.decrypt.replace(path)

# Alternative direct-write strategy
manager.file.encrypt.in_place(path)
manager.file.decrypt.in_place(path)
```

- `encrypt` and `decrypt` identify the cryptographic transformation.
- `replace` and `in_place` identify how transformed bytes are applied to the original file.
- Keep the strategies symmetric between encryption and decryption.
- Do not make consumers select a strategy through boolean flags.
- The current implementation uses the `replace` strategy: it writes to a separate temporary file and replaces the original only after successful transformation and verification. The original path is retained; the caller does not provide a separate destination path.

### `replace` strategy

- Read the original file, either as a whole or in blocks.
- Transform the content and write the result to a separate temporary file.
- Complete transformation and required authentication/integrity checks before publication.
- Atomically replace the original path with the completed temporary output.
- Retain the original unchanged if transformation fails before publication.
- Use an appropriate same-filesystem temporary location when required for atomic replacement.
- Treat durability synchronization and temporary-resource cleanup as separate guarantees that must be handled and reported.

### `in_place` strategy

- Read and write directly against the original file.
- Do not create a temporary file or a second filesystem output.
- Do not describe this strategy as atomic or transactional.
- An interruption or I/O failure may leave the original partially transformed or unusable.
- Handle changes in output size explicitly; authenticated encryption adds framing and authentication overhead, while decryption removes it.
- Prove that the write order cannot overwrite input bytes that have not yet been read. A naive forward read/transform/write loop is not necessarily safe.
- Python append modes (`a`/`ab`) append to the end and do not implement overwriting. Direct random-access modification requires explicit offset management and final-length handling.
- Treat this as a distinct strategy, not as another name for the current temporary-file implementation.

### Whole-file and block-based processing

Both filesystem strategies may need whole-file or block-based processing, subject to the cryptographic format and the safety requirements of the selected write strategy.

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
fscryptography.Manager(key: str, suffix: str = "fscrypt")
```

- `key` remains the Base64-encoded public key representation.
- `suffix` configures the filename suffix used as the encryption marker.
- If the consumer omits `suffix`, use `"fscrypt"` by default.
- The marker suffix is optional configuration: consumers may choose a different suffix. Define and document consistently how the configured value maps to the filename marker (including separator/leading-dot handling).
- A custom marker is a consumer-managed convention. The consumer is responsible for keeping it consistent with actual file transformations; an inconsistent marker can mislead the consumer and produce false status results.
- Marker configuration must remain independent of the cryptographic file format.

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

#### `verify_encrypted(path)`

- Inspect the file content to determine whether it conforms to the encrypted-file format produced by this library.
- Do not use the filename marker as evidence; verification must be based on the content.
- Validate the format sufficiently to distinguish a valid encrypted stream from plaintext, malformed data, truncated data, and unsupported formats.
- Account for the authenticated structure of the current SecretStream format. Merely matching a magic header or file prefix is not sufficient to claim that the complete encrypted content is valid.
- Define whether full verification requires the manager's key and ensure that authenticated segments and the final stream marker are checked without publishing plaintext.
- Return a boolean status; document how filesystem errors and unsupported formats are handled so that operational failures are not silently misreported as a negative verification result.

The two methods answer different questions and must not be used as substitutes for one another: `is_encrypted` checks the configured name marker, while `verify_encrypted` checks the cryptographic file content.

## Implementation notes

- Inspect the current implementation before changing it. Some requirements may already be partially implemented.
- Update public exports, type annotations, documentation, and tests consistently with the final API.
- Preserve compatibility only where it is deliberate; do not let legacy names dictate the new public design.
