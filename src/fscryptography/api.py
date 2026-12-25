"""Semantic public API for authenticated file operations."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import os
import shutil
import stat
import tempfile
import threading

from contextlib import ExitStack
from pathlib import Path

from . import key as key_utils
from .exceptions import (
    AuthenticationError,
    CleanupError,
    DestinationExistsError,
    InvalidFileError,
    InvalidKeyError,
    InvalidOperationError,
    InvalidSuffixError,
    OperationError,
    ReplaceError,
    SourceAccessError,
    TemporaryResourceError,
    TransformationIOError,
    VerificationError,
)
from .manager import _exclusive_file_lock


def _publish_no_overwrite(source: Path, destination: Path) -> None:
    """Atomically publish a file without replacing an existing destination."""
    link = getattr(os, "link", None)
    if callable(link):
        try:
            link(source, destination)
            return
        except OSError as exc:
            if exc.errno == errno.EEXIST:
                raise
            if exc.errno not in {
                errno.EACCES,
                errno.EPERM,
                errno.ENOSYS,
                getattr(errno, "EOPNOTSUPP", errno.ENOSYS),
                getattr(errno, "ENOTSUP", errno.ENOSYS),
            }:
                raise

    if os.name != "posix":
        raise OSError(
            errno.ENOSYS,
            "La plataforma no proporciona publicación atómica sin sobrescritura.",
            os.fspath(destination),
        )

    libc = ctypes.CDLL(None, use_errno=True)
    try:
        native_link = libc.link
    except AttributeError:
        native_link = None

    if native_link is not None:
        native_link.argtypes = (ctypes.c_char_p, ctypes.c_char_p)
        native_link.restype = ctypes.c_int
        ctypes.set_errno(0)
        result = native_link(os.fsencode(source), os.fsencode(destination))
        if result == 0:
            return
        error_number = ctypes.get_errno() or errno.EIO
        if error_number == errno.EEXIST:
            raise FileExistsError(
                error_number, os.strerror(error_number), os.fspath(destination)
            )
        if error_number not in {
            errno.EACCES,
            errno.EPERM,
            errno.ENOSYS,
            getattr(errno, "EOPNOTSUPP", errno.ENOSYS),
            getattr(errno, "ENOTSUP", errno.ENOSYS),
        }:
            raise OSError(
                error_number, os.strerror(error_number), os.fspath(destination)
            )

    try:
        renameat2 = libc.renameat2
    except AttributeError as exc:
        raise OSError(
            errno.ENOSYS,
            "No hay una primitiva disponible para publicar sin sobrescribir.",
            os.fspath(destination),
        ) from exc

    renameat2.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    renameat2.restype = ctypes.c_int
    ctypes.set_errno(0)
    result = renameat2(
        -100,
        os.fsencode(source),
        -100,
        os.fsencode(destination),
        1,
    )
    if result != 0:
        error_number = ctypes.get_errno() or errno.EIO
        if error_number == errno.EEXIST:
            raise FileExistsError(
                error_number, os.strerror(error_number), os.fspath(destination)
            )
        raise OSError(
            error_number, os.strerror(error_number), os.fspath(destination)
        )


class _HashContext:
    def __init__(self, manager: "Manager") -> None:
        self._manager = manager

    def sha256(self, path: str | Path) -> str:
        return self._manager._hash_sha256(path)


class _StatusContext:
    def __init__(self, manager: "Manager") -> None:
        self._manager = manager

    def is_encrypted(self, path: str | Path) -> bool:
        return self._manager._is_encrypted(path)

    def verify_encrypted(self, path: str | Path) -> bool:
        return self._manager._verify_encrypted(path)


class _TransformContext:
    def __init__(self, manager: "Manager", *, encrypt: bool) -> None:
        self._manager = manager
        self._encrypt = encrypt

    def replace(
        self,
        path: str | Path,
        *,
        replace_suffix: bool = True,
    ) -> Path:
        return self._manager._transform_replace(
            path,
            encrypt=self._encrypt,
            replace_suffix=replace_suffix,
        )

    def in_place(self, path: str | Path) -> Path:
        """Transform the file while preserving its pathname."""
        return self._manager._transform_replace(
            path,
            encrypt=self._encrypt,
            replace_suffix=False,
        )


class _FileContext:
    def __init__(self, manager: "Manager") -> None:
        self.encrypt = _TransformContext(manager, encrypt=True)
        self.decrypt = _TransformContext(manager, encrypt=False)
        self.hash = _HashContext(manager)
        self.status = _StatusContext(manager)


class Manager:
    """Owns a key and exposes semantic file transformation contexts."""

    DEFAULT_SUFFIX = "fscrypt"

    def __init__(
        self,
        key: str,
        *,
        suffix: str | None = DEFAULT_SUFFIX,
        backend_factory=None,
    ) -> None:
        if not isinstance(key, str):
            raise TypeError("La clave pública debe ser una cadena Base64")

        try:
            key_bytes = key_utils.decode(key)
        except (TypeError, ValueError) as exc:
            raise InvalidKeyError(str(exc)) from exc

        if backend_factory is not None and not callable(backend_factory):
            raise TypeError("backend_factory debe ser invocable")

        self._suffix = self._validate_suffix(suffix)
        self._key = bytearray(key_bytes)
        self._backend_factory = backend_factory
        self._backend_name = "custom" if backend_factory is not None else None
        self._mutex = threading.RLock()
        self._closed = False
        self.file = _FileContext(self)

    @staticmethod
    def _validate_suffix(suffix: str | None) -> str | None:
        if suffix is None:
            return None
        if not isinstance(suffix, str):
            raise TypeError("suffix debe ser str o None")
        if (
            not suffix
            or suffix in {".", ".."}
            or suffix.startswith(".")
            or any(character in suffix for character in '/\\<>:"|?*')
            or suffix.endswith((" ", "."))
            or any(ord(character) < 32 for character in suffix)
        ):
            raise InvalidSuffixError(
                "El sufijo debe ser un nombre no vacío, sin punto inicial "
                "ni separadores de ruta."
            )
        return suffix

    @property
    def backend_name(self) -> str | None:
        with self._mutex:
            return self._backend_name

    def export_key(self) -> str:
        with self._mutex:
            self._ensure_open()
            return key_utils.encode(bytes(self._key))

    def change_key(self, new_key: str) -> None:
        if not isinstance(new_key, str):
            raise TypeError("La nueva clave debe ser una cadena Base64")
        try:
            replacement = key_utils.decode(new_key)
        except (TypeError, ValueError) as exc:
            raise InvalidKeyError(str(exc)) from exc

        with self._mutex:
            self._ensure_open()
            for index in range(len(self._key)):
                self._key[index] = 0
            self._key = bytearray(replacement)

    def export_suffix(self) -> str | None:
        with self._mutex:
            self._ensure_open()
            return self._suffix

    def change_suffix(self, new_suffix: str | None) -> None:
        validated = self._validate_suffix(new_suffix)
        with self._mutex:
            self._ensure_open()
            self._suffix = validated

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("El gestor criptográfico está cerrado")

    def _resolve_path(self, path: str | Path) -> Path:
        candidate = Path(path).expanduser()
        try:
            parent = candidate.parent.resolve(strict=True)
        except OSError as exc:
            raise SourceAccessError(
                f"No se pudo resolver el directorio del archivo: {exc}",
                operation="inspect",
                stage="resolve_parent",
                path=candidate,
                source=candidate,
                errno=exc.errno,
            ) from exc
        return parent / candidate.name

    def _lock_resources(self, paths: tuple[Path, ...], operation: str):
        lock_dir = Path.home() / ".cache" / "fscryptography" / "locks"
        try:
            lock_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(lock_dir, 0o700)
        except OSError as exc:
            raise TemporaryResourceError(
                f"No se pudo preparar el directorio privado de bloqueos: {exc}",
                operation=operation,
                stage="prepare_lock_directory",
                path=lock_dir,
                errno=exc.errno,
            ) from exc

        stack = ExitStack()
        try:
            for target in sorted(set(paths), key=lambda item: os.fspath(item)):
                identity = target.parent.resolve(strict=True) / target.name
                lock_id = hashlib.sha256(os.fsencode(str(identity))).hexdigest()
                lock_path = lock_dir / f"{lock_id}.lock"
                stack.enter_context(
                    _exclusive_file_lock(
                        lock_path,
                        target=target,
                        operation=operation,
                    )
                )
        except BaseException:
            stack.close()
            raise
        return stack

    @staticmethod
    def _signature(info: os.stat_result) -> tuple[int, int, int, int, int]:
        return (
            info.st_dev,
            info.st_ino,
            info.st_size,
            info.st_mtime_ns,
            stat.S_IMODE(info.st_mode),
        )

    def _digest_path(self, path: Path, operation: str) -> tuple[bytes, tuple]:
        digest = hashlib.sha256()
        try:
            with path.open("rb") as stream:
                before = os.fstat(stream.fileno())
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
                after = os.fstat(stream.fileno())
        except OSError as exc:
            raise SourceAccessError(
                f"No se pudo leer el archivo para verificarlo: {exc}",
                operation=operation,
                stage="hash_file",
                path=path,
                source=path,
                errno=exc.errno,
            ) from exc

        before_signature = self._signature(before)
        after_signature = self._signature(after)
        if before_signature != after_signature:
            raise VerificationError(
                "El archivo cambió mientras se calculaba su hash.",
                operation=operation,
                stage="verify_hash_stability",
                path=path,
                source=path,
            )
        return digest.digest(), after_signature

    def _hash_sha256(self, path: str | Path) -> str:
        with self._mutex:
            self._ensure_open()
        target = self._resolve_path(path)
        try:
            info = target.lstat()
        except OSError as exc:
            raise SourceAccessError(
                f"No se pudo inspeccionar el archivo: {exc}",
                operation="hash",
                stage="inspect_source",
                path=target,
                source=target,
                errno=exc.errno,
            ) from exc
        if not stat.S_ISREG(info.st_mode):
            raise SourceAccessError(
                "La ruta debe apuntar a un archivo normal.",
                operation="hash",
                stage="validate_source_type",
                path=target,
                source=target,
            )
        digest, signature = self._digest_path(target, "hash")
        try:
            final_info = target.lstat()
        except OSError as exc:
            raise VerificationError(
                f"El archivo dejó de estar disponible durante el cálculo del hash: {exc}",
                operation="hash",
                stage="verify_source_after",
                path=target,
                source=target,
                errno=exc.errno,
            ) from exc
        if (
            not stat.S_ISREG(final_info.st_mode)
            or signature != self._signature(info)
            or signature != self._signature(final_info)
        ):
            raise VerificationError(
                "La identidad o el contenido del archivo cambió durante el cálculo del hash.",
                operation="hash",
                stage="verify_source_identity",
                path=target,
                source=target,
            )
        return digest.hex()

    def _is_encrypted(self, path: str | Path) -> bool:
        with self._mutex:
            self._ensure_open()
            suffix = self._suffix
        if suffix is None:
            return False
        target = Path(path).expanduser()
        return target.name.endswith("." + suffix)

    def _select_backend(self):
        if self._backend_factory is not None:
            self._backend_name = "custom"
            return self._backend_factory()
        from .backends.selector import select_backend

        factory, name = select_backend()
        self._backend_name = name
        return factory()

    def _verify_encrypted_locked(self, target: Path) -> bool:
        try:
            before_info = target.lstat()
        except OSError as exc:
            raise SourceAccessError(
                f"No se pudo inspeccionar el archivo para verificarlo: {exc}",
                operation="verify",
                stage="inspect_source",
                path=target,
                source=target,
                errno=exc.errno,
            ) from exc

        if not stat.S_ISREG(before_info.st_mode):
            return False

        before_signature = self._signature(before_info)
        backend = self._select_backend()
        try:
            try:
                verified = backend.verify_file(target, bytes(self._key))
            except InvalidFileError:
                verified = False
            except OSError as exc:
                raise SourceAccessError(
                    f"No se pudo leer el archivo para verificarlo: {exc}",
                    operation="verify",
                    stage="read_source",
                    path=target,
                    source=target,
                    errno=exc.errno,
                ) from exc

            try:
                after_info = target.lstat()
            except OSError as exc:
                raise VerificationError(
                    f"El archivo dejó de estar disponible durante la verificación: {exc}",
                    operation="verify",
                    stage="verify_path_after",
                    path=target,
                    source=target,
                    errno=exc.errno,
                ) from exc

            if (
                not stat.S_ISREG(after_info.st_mode)
                or self._signature(after_info) != before_signature
            ):
                raise VerificationError(
                    "La identidad o los metadatos del archivo cambiaron durante la verificación.",
                    operation="verify",
                    stage="verify_source_stability",
                    path=target,
                    source=target,
                )
            return verified
        finally:
            backend.close()

    def _verify_encrypted(self, path: str | Path) -> bool:
        target = self._resolve_path(path)
        # Verification is read-only. The backend authenticates the complete
        # stream and checks the opened file's identity/metadata before and
        # after reading. Holding the manager mutex protects the key, while
        # avoiding a per-file cross-process lock file (and its fsync) keeps
        # large directory scans practical. Atomic replace operations expose
        # either the old or new inode; the path signature check in
        # _verify_encrypted_locked rejects a path that changes during the read.
        with self._mutex:
            self._ensure_open()
            try:
                info = target.lstat()
            except OSError as exc:
                if exc.errno == errno.ENOENT:
                    return False
                raise SourceAccessError(
                    f"No se pudo inspeccionar el archivo: {exc}",
                    operation="verify",
                    stage="inspect_source",
                    path=target,
                    source=target,
                    errno=exc.errno,
                ) from exc
            if not stat.S_ISREG(info.st_mode):
                return False
            return self._verify_encrypted_locked(target)

    def _transform_replace(
        self,
        path: str | Path,
        *,
        encrypt: bool,
        replace_suffix: bool,
    ) -> Path:
        operation = "encrypt" if encrypt else "decrypt"
        if not isinstance(replace_suffix, bool):
            raise TypeError("replace_suffix debe ser bool")
        source = self._resolve_path(path)

        with self._mutex:
            self._ensure_open()
            suffix = self._suffix

            source_info = None
            try:
                source_info = source.lstat()
            except OSError as exc:
                raise SourceAccessError(
                    f"No se pudo inspeccionar el archivo de origen: {exc}",
                    operation=operation,
                    stage="inspect_source",
                    path=source,
                    source=source,
                    errno=exc.errno,
                ) from exc

            if not stat.S_ISREG(source_info.st_mode):
                raise SourceAccessError(
                    "La ruta debe apuntar a un archivo normal, no a un enlace simbólico.",
                    operation=operation,
                    stage="validate_source_type",
                    path=source,
                    source=source,
                )

            stack = self._lock_resources((source,), operation)
            try:
                source_info = source.lstat()
                if not stat.S_ISREG(source_info.st_mode):
                    raise SourceAccessError(
                        "El origen dejó de ser un archivo normal.",
                        operation=operation,
                        stage="revalidate_source_type",
                        path=source,
                        source=source,
                    )

                marker_present = self._is_encrypted(source)
                already_encrypted = self._verify_encrypted_locked(source)
                if encrypt and already_encrypted:
                    raise InvalidOperationError(
                        "El archivo ya está cifrado y su autenticidad ha sido verificada.",
                        operation=operation,
                        stage="check_encryption_state",
                        path=source,
                        source=source,
                    )
                if not encrypt and not already_encrypted:
                    raise InvalidOperationError(
                        "El archivo no contiene un stream cifrado válido para esta clave.",
                        operation=operation,
                        stage="check_encryption_state",
                        path=source,
                        source=source,
                    )

                destination = source
                if replace_suffix and suffix is not None:
                    marker = "." + suffix
                    if encrypt and not marker_present:
                        destination = source.with_name(source.name + marker)
                    elif not encrypt and marker_present:
                        new_name = source.name[:-len(marker)]
                        if not new_name:
                            raise InvalidOperationError(
                                "No se puede eliminar el sufijo porque dejaría un nombre vacío.",
                                operation=operation,
                                stage="resolve_destination",
                                path=source,
                                source=source,
                            )
                        destination = source.with_name(new_name)

                if destination != source and os.path.lexists(destination):
                    raise DestinationExistsError(
                        f"El archivo de destino ya existe: {destination}",
                        operation=operation,
                        stage="validate_destination",
                        path=destination,
                        source=source,
                        destination=destination,
                    )

                if destination != source:
                    stack.close()
                    stack = self._lock_resources((source, destination), operation)
                    source_info = source.lstat()
                    if not stat.S_ISREG(source_info.st_mode):
                        raise SourceAccessError(
                            "El origen dejó de ser un archivo normal.",
                            operation=operation,
                            stage="revalidate_source_type",
                            path=source,
                            source=source,
                        )
                    if os.path.lexists(destination):
                        raise DestinationExistsError(
                            f"El archivo de destino ya existe: {destination}",
                            operation=operation,
                            stage="revalidate_destination",
                            path=destination,
                            source=source,
                            destination=destination,
                        )

                original_signature = self._signature(source_info)
                original_digest, digest_signature = self._digest_path(
                    source, operation
                )
                if digest_signature != original_signature:
                    raise VerificationError(
                        "El archivo cambió antes de iniciar la transformación.",
                        operation=operation,
                        stage="verify_source_before",
                        path=source,
                        source=source,
                    )

                temp_dir = None
                primary_error = None
                published = False
                try:
                    try:
                        temp_dir = Path(
                            tempfile.mkdtemp(
                                dir=destination.parent,
                                prefix=f".{destination.name}.",
                            )
                        )
                    except OSError as exc:
                        raise TemporaryResourceError(
                            f"No se pudo crear el directorio temporal: {exc}",
                            operation=operation,
                            stage="create_temporary_directory",
                            path=destination.parent,
                            source=source,
                            destination=destination,
                            errno=exc.errno,
                        ) from exc

                    transformed = temp_dir / "transformed.tmp"
                    backend = self._select_backend()
                    try:
                        secret = bytes(self._key)
                        if encrypt:
                            backend.encrypt_file(source, transformed, secret)
                            if hasattr(backend, "verify_file"):
                                try:
                                    output_verified = backend.verify_file(
                                        transformed, secret
                                    )
                                except InvalidFileError as exc:
                                    raise VerificationError(
                                        "El resultado cifrado no contiene un stream válido.",
                                        operation=operation,
                                        stage="verify_transformed_output",
                                        path=transformed,
                                        source=source,
                                        destination=destination,
                                    ) from exc
                                if not output_verified:
                                    raise VerificationError(
                                        "El resultado cifrado no superó la verificación criptográfica.",
                                        operation=operation,
                                        stage="verify_transformed_output",
                                        path=transformed,
                                        source=source,
                                        destination=destination,
                                    )
                        else:
                            backend.decrypt_file(source, transformed, secret)
                    finally:
                        backend.close()

                    current_info = source.lstat()
                    if self._signature(current_info) != original_signature:
                        raise VerificationError(
                            "La identidad o los metadatos del origen cambiaron durante la transformación.",
                            operation=operation,
                            stage="verify_source_identity",
                            path=source,
                            source=source,
                            destination=destination,
                        )
                    current_digest, current_signature = self._digest_path(
                        source, operation
                    )
                    try:
                        final_source_info = source.lstat()
                    except OSError as exc:
                        raise VerificationError(
                            f"El origen dejó de estar disponible durante la verificación: {exc}",
                            operation=operation,
                            stage="verify_source_after",
                            path=source,
                            source=source,
                            destination=destination,
                            errno=exc.errno,
                        ) from exc

                    if (
                        not stat.S_ISREG(final_source_info.st_mode)
                        or current_signature != original_signature
                        or current_signature != self._signature(final_source_info)
                        or current_digest != original_digest
                    ):
                        raise VerificationError(
                            "La identidad o el contenido del origen cambió durante la transformación.",
                            operation=operation,
                            stage="verify_source_content",
                            path=source,
                            source=source,
                            destination=destination,
                        )

                    try:
                        os.chmod(transformed, stat.S_IMODE(source_info.st_mode))
                    except OSError as exc:
                        raise TransformationIOError(
                            f"No se pudieron preservar los permisos del origen: {exc}",
                            operation=operation,
                            stage="set_transformed_permissions",
                            path=transformed,
                            source=source,
                            destination=destination,
                            errno=exc.errno,
                        ) from exc

                    if destination == source:
                        try:
                            os.replace(transformed, source)
                        except OSError as exc:
                            raise ReplaceError(
                                f"No se pudo sustituir el archivo de origen: {exc}",
                                operation=operation,
                                stage="replace_source",
                                path=source,
                                source=source,
                                destination=source,
                                errno=exc.errno,
                            ) from exc
                        published = True
                    else:
                        try:
                            _publish_no_overwrite(transformed, destination)
                        except FileExistsError as exc:
                            raise DestinationExistsError(
                                f"El archivo de destino ya existe: {destination}",
                                operation=operation,
                                stage="publish_destination",
                                path=destination,
                                source=source,
                                destination=destination,
                                errno=exc.errno,
                            ) from exc
                        except OSError as exc:
                            raise TransformationIOError(
                                f"No se pudo publicar el resultado sin sobrescribir: {exc}",
                                operation=operation,
                                stage="publish_destination",
                                path=destination,
                                source=source,
                                destination=destination,
                                errno=exc.errno,
                            ) from exc
                        published = True
                        try:
                            source.unlink()
                        except OSError as exc:
                            try:
                                destination.unlink()
                                published = False
                            except OSError as rollback_exc:
                                raise CleanupError(
                                    "Se publicó el destino, pero no se pudo retirar el origen ni revertir la publicación.",
                                    operation=operation,
                                    stage="rollback_source_removal",
                                    path=destination,
                                    source=source,
                                    destination=destination,
                                    errno=rollback_exc.errno,
                                    cleanup_error=rollback_exc,
                                    partial_effects=("destination_published", "source_retained"),
                                ) from exc
                            raise SourceAccessError(
                                f"No se pudo retirar el archivo de origen: {exc}",
                                operation=operation,
                                stage="remove_source_after_publish",
                                path=source,
                                source=source,
                                destination=destination,
                                errno=exc.errno,
                            ) from exc

                    return destination

                except BaseException as exc:
                    primary_error = exc
                    raise
                finally:
                    if temp_dir is not None:
                        try:
                            shutil.rmtree(temp_dir)
                        except OSError as cleanup_exc:
                            if primary_error is not None:
                                if isinstance(primary_error, OperationError):
                                    primary_error.cleanup_error = cleanup_exc
                                if hasattr(primary_error, "add_note"):
                                    primary_error.add_note(
                                        f"También falló la limpieza: {cleanup_exc!r}"
                                    )
                            else:
                                raise CleanupError(
                                    "La transformación terminó, pero no se pudo eliminar el directorio temporal.",
                                    operation=operation,
                                    stage="cleanup_temporary_directory",
                                    path=temp_dir,
                                    source=source,
                                    destination=destination if published else None,
                                    errno=cleanup_exc.errno,
                                    cleanup_error=cleanup_exc,
                                    partial_effects=("destination_published",)
                                    if published else ("temporary_resource_remaining",),
                                ) from cleanup_exc
            finally:
                stack.close()

    def close(self) -> None:
        with self._mutex:
            if self._closed:
                return
            for index in range(len(self._key)):
                self._key[index] = 0
            self._closed = True

    def __enter__(self) -> "Manager":
        with self._mutex:
            self._ensure_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
