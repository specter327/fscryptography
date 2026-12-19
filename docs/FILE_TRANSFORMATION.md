# File transformation strategies

This document defines how `fscryptography` applies encrypted or decrypted
content to files. It distinguishes the filesystem write strategy from the
way the content is fed to the cryptographic algorithm.

## Public API target

File operations are exposed through the manager's file context. The
cryptographic operation and its filesystem strategy are represented as
separate semantic objects:

```python
manager.file.encrypt.replace(path)
manager.file.decrypt.replace(path)

# Alternative strategy: direct modification of the original file.
manager.file.encrypt.in_place(path)
manager.file.decrypt.in_place(path)
```

The same strategy names apply symmetrically to encryption and decryption.
Consumers should not select them through boolean flags.

## Filesystem write strategies

### `replace`: transform to a temporary file, then replace the original

This is the strategy used by the current implementation and the primary
public API target.

1. Open and read the original file, either as a whole or in blocks.
2. Transform the input through encryption or decryption.
3. Write the transformed output to a separate temporary file.
4. Complete the transformation and all required integrity/authentication
   checks.
5. Publish the result by atomically replacing the original path.
6. Clean up temporary resources.

Conceptually:

```text
original --READ--> input --CRYPTOGRAPHY--> output --WRITE--> temporary
                                                               |
                                                     successful completion
                                                               |
                                                               v
                                                    atomic replacement
                                                               |
                                                               v
                                                         original path
```

Properties:

- The original remains available and unchanged while transformation is in
  progress.
- The temporary file is separate from the original. It should be created on
  the same filesystem as the original when atomic replacement requires it.
- The original path remains the path at which the transformed file is
  published.
- If transformation or authentication fails before publication, the original
  is retained.
- Atomic replacement protects publication from exposing a partially written
  destination. It does not, by itself, guarantee persistence across sudden
  power loss; durability requires the appropriate file and directory
  synchronization.
- Temporary-file cleanup and publication failures must be reported
  accurately.

The word `replace` describes this publication strategy. It does not mean
that the caller supplies a different destination path.

### `in_place`: write directly to the original file

This strategy reads and modifies the original file itself. It must not create
a temporary file or a second filesystem output.

1. Open the original file for direct reading and writing.
2. Read the input, either as a whole or in blocks.
3. Transform the input.
4. Write the transformed bytes directly to the original file.
5. Set the final file length as required by the result.

Conceptually:

```text
             +-------------------------------+
             |                               |
             v                               |
original --READ--> input --CRYPTOGRAPHY--> output
   ^                                       |
   |                                       |
   +--------------------WRITE---------------+
```

Properties and constraints:

- No temporary output file is created.
- The original file is modified during the operation; there is no atomic
  publication step.
- An interruption, process termination, or I/O failure can leave the file
  partially transformed or unusable.
- The implementation must handle changes in output length. Authenticated
  encryption adds framing and authentication overhead, while decryption
  removes it.
- A naive read-chunk/write-chunk loop is unsafe when writing can overwrite
  bytes that have not yet been read. The implementation must prove that its
  read/write ordering and buffering are safe for the selected format and
  transformation.
- Python append mode (`a` or `ab`) is not an overwrite mechanism: writes
  are forced to the end of the file. Direct random-access modification would
  require an appropriate read/write mode (for example, `r+b`) and explicit
  control of offsets and final truncation.
- This strategy must not be described as atomic or transactional.

This strategy is a distinct implementation target. It must not be treated as
an alias for the current temporary-file-and-replacement implementation.

## Processing modes: whole-file and block-based

Processing mode is independent of the filesystem write strategy. Both
`replace` and `in_place` may need to support whole-file or block-based
processing, subject to the safety constraints of the selected strategy and
cryptographic format.

### Whole-file processing

The implementation reads the complete input into memory, performs the
transformation, and writes the resulting output.

Potential advantages:

- Fewer Python-level read/write iterations and fewer calls between Python and
  the underlying I/O layer.
- May be competitive for small files, where loop and per-block overhead can
  be a meaningful fraction of total work.

Costs and limitations:

- Memory consumption grows with the input and output sizes.
- Large allocations and copies can increase latency and memory pressure.
- It is unsuitable as a general default for arbitrarily large files.
- A whole-file buffer does not make direct in-place writing safe by itself;
  the implementation must still account for the input/output size difference
  and failure behavior.

### Block-based processing

The implementation reads, transforms, and writes bounded chunks.

Potential advantages:

- Memory use remains bounded independently of total file size.
- Supports large files without loading their entire contents into memory.
- Allows the implementation to control the trade-off between per-block
  overhead and memory consumption.

Costs and limitations:

- Very small blocks increase loop iterations, I/O calls, and per-message
  cryptographic overhead.
- Very large blocks increase memory use and may reduce the benefit of
  streaming.
- Chunk boundaries, authentication tags, finalization, and truncation checks
  must be handled by the cryptographic format.

## Configuration and performance policy

Processing granularity may be configurable, but it must not be confused with
the filesystem strategy.

The current backend uses XChaCha20-Poly1305 SecretStream and processes data
in bounded segments (`CHUNK_SIZE = 64 * 1024`). It is already block-based;
it does not load an entire file into memory for the normal transformation
path.

Do not assume that a whole-file mode is inherently faster for small files or
that larger blocks are always faster for large files. The likely trade-offs
are:

- Small files: whole-file processing may reduce Python-level iteration
  overhead, but a small file may already fit in one segment, so the gain can
  be negligible.
- Large files: block-based processing is generally preferable for bounded
  memory and predictable resource use. Increasing the block size may reduce
  overhead, but eventually increases memory pressure and may not improve
  throughput.
- Storage speed, CPU throughput, cache behavior, cryptographic framing, and
  implementation details all affect the result.

Before exposing a public whole-file/block mode switch, benchmark representative
small, medium, and large files on supported environments. Compare multiple
block sizes (including the current 64 KiB baseline), measuring throughput,
peak memory, and latency. Keep a safe bounded-memory default. If configuration
is exposed, prefer a documented block-size setting or an automatic policy
based on measured thresholds over a mode switch that promises a performance
benefit without evidence.

For `in_place`, performance tuning is secondary to proving that writes cannot
destroy unread input and that the format can be safely transformed without a
temporary file.

## Implementation responsibilities

- `fscryptography` owns cryptographic transformation and the file write
  strategies.
- `fsresource-tree` remains responsible for filesystem abstractions and
  capability information; it does not own cryptographic transformations.
- `rware` selects and orchestrates the strategies exposed by the libraries.

The on-disk cryptographic format must remain independent of the selected
filesystem write strategy.
