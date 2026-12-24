# File transformation strategy

This document describes the public file transformation contract in
`fscryptography`. Cryptographic processing and filesystem publication are
separate concerns.

## Public API

The initial public API exposes one filesystem strategy:

```python
manager.file.encrypt.replace(path, replace_suffix=True)
manager.file.decrypt.replace(path, replace_suffix=True)
```

`replace` means that the transformation is written to a separate temporary
file and published only after processing and required verification succeed.
It does not mean that the caller supplies a separate output path.

A direct-write `in_place` strategy is not part of the initial public API.

## Replacement workflow

For each operation:

1. Resolve the source path and inspect it without following symbolic links.
2. Acquire the manager's instance mutex and process-level locks for the
   resources involved.
3. Validate the source and determine the destination name.
4. Check that a distinct destination does not already exist.
5. Record the source identity, metadata, and content digest.
6. Transform the source into a temporary file on the destination filesystem.
7. Verify that the source remained stable during the operation.
8. Preserve the source file's permission bits on the transformed output.
9. Publish the result without overwriting an unrelated destination.
10. Clean up temporary resources and report cleanup failures separately.

The original remains available and unchanged while the transformation is in
progress. If processing, authentication, source verification, or publication
fails before publication, the source is retained.

When the destination is the original path, publication uses atomic replacement
of that path. When the filename changes, the completed temporary output is
published to the new path without overwriting it; the original path is removed
only after publication succeeds. A rename plus source removal is not a single
atomic filesystem operation. If source removal fails, the implementation
attempts to roll back the newly published destination and reports any
incomplete rollback through structured error information.

## Filename suffix

The manager's suffix is a naming convention, not cryptographic metadata.

- The configured suffix is supplied without a leading dot.
- The manager inserts the dot when constructing a filename.
- `suffix=None` disables automatic filename changes.
- Encryption appends the suffix when `replace_suffix=True`, unless the name
  already ends with that suffix.
- Decryption removes the suffix when it is present. If it is absent, the
  filename is retained.
- `replace_suffix=False` retains the source filename.
- A destination collision is an error. The library never silently overwrites
  an unrelated destination.

The suffix never proves that file content is encrypted. Encryption is blocked
only when the complete content verifies as an authenticated stream using the
manager's current key. A file whose name has the suffix but whose content does
not verify may still be encrypted. Decryption requires successful
cryptographic verification regardless of the filename.

## Authentication and status

`manager.file.status.is_encrypted(path)` checks only the configured filename
suffix. It does not inspect file content.

`manager.file.status.verify_encrypted(path)` checks the complete SecretStream
format: prefix, version, header, every authenticated segment, and the final
authenticated tag. It consumes and discards plaintext in bounded memory; it
does not create or publish a plaintext file.

Malformed, truncated, unsupported, or unauthenticated content is reported as
not verified by the public status operation. Operational filesystem errors
such as permission and I/O failures remain errors and are not converted into
a negative verification result.

## Processing granularity

Processing granularity is independent of the filesystem publication strategy.

The current SecretStream backend uses bounded segments
(`CHUNK_SIZE = 64 * 1024`). It does not load an entire file into memory.

- Bounded processing keeps memory use independent of total file size.
- Very small blocks increase loop iterations, I/O calls, and per-message
  cryptographic overhead.
- Very large blocks increase memory use and may not improve throughput.
- Chunk boundaries, authentication tags, finalization, and truncation checks
  are part of the cryptographic format and must be handled consistently by
  both supported backends.

Do not expose a public whole-file/block mode switch without benchmarks on
representative small, medium, and large files. The safe bounded-memory mode
remains the default.

## Responsibilities

- `fscryptography` owns cryptographic transformation, content verification,
  and publication of transformed files.
- `fsresource-tree` remains independent of content cryptography and does not
  participate in these operations.
- `rware` orchestrates the libraries and consumes their public APIs.
