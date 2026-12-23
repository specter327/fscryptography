# fscryptography

**Cifrado autenticado de archivos mediante streaming**, con un motor basado en libsodium SecretStream.

La distribución de PyPI y el módulo Python se llaman `fscryptography`.

## Instalación

```bash
python -m pip install fscryptography
```

Python 3.10 o posterior.

## Uso básico

```python
from fscryptography import Manager, key

secret_key = key.generate()

with Manager(
    key=secret_key,
    suffix=Manager.DEFAULT_SUFFIX,
) as manager:
    encrypted_path = manager.file.encrypt.replace("documento.txt")

    if manager.file.status.verify_encrypted(encrypted_path):
        print("Contenido cifrado y autenticado")

    digest = manager.file.hash.sha256(encrypted_path)

    restored_path = manager.file.decrypt.replace(encrypted_path)
```

La clave pública es siempre una cadena Base64. `key.generate()` la genera y devuelve en ese formato; `Manager` la decodifica una sola vez para el procesamiento criptográfico. La clave es material secreto: guárdala fuera de los datos protegidos y no la incluyas en logs ni control de versiones.

Para conversiones explícitas, `key.encode(bytes)` y `key.decode(str)` siguen disponibles. No son necesarias en el flujo habitual.

## API

- `Manager(key: str, suffix: str | None = Manager.DEFAULT_SUFFIX)` crea el contexto criptográfico.
- `manager.file.encrypt.replace(path, replace_suffix=True)` cifra y publica el resultado mediante un archivo temporal.
- `manager.file.decrypt.replace(path, replace_suffix=True)` verifica y descifra el contenido antes de publicarlo.
- `manager.file.encrypt.in_place(path)` y `manager.file.decrypt.in_place(path)` transforman el contenido conservando la misma ruta y sin modificar el nombre.
- `manager.file.hash.sha256(path)` devuelve el SHA-256 hexadecimal del contenido.
- `manager.file.status.is_encrypted(path)` comprueba únicamente si el nombre termina con el sufijo configurado.
- `manager.file.status.verify_encrypted(path)` verifica criptográficamente el stream completo, incluidos todos sus segmentos y el marcador final autenticado.
- `manager.export_key()` y `manager.change_key(new_key)` gestionan la clave en Base64.
- `manager.export_suffix()` y `manager.change_suffix(new_suffix)` gestionan el sufijo sin punto inicial. El gestor añade el separador al construir el nombre.

El sufijo es una convención de nomenclatura, **no una prueba de cifrado**. Nunca bloquea el cifrado: si un archivo tiene el sufijo pero su contenido no supera la verificación criptográfica, puede cifrarse. Si el contenido ya está cifrado y se verifica con la clave del gestor, se lanza `InvalidOperationError`. El descifrado también exige que el contenido supere la verificación, independientemente del nombre.

`verify_encrypted()` devuelve `False` ante contenido no reconocido, incompleto o que no autentica con la clave actual. Los errores operacionales de acceso al archivo se propagan.

## Publicación y nombres

- Por defecto, el cifrado añade `.fscrypt` al nombre. Si el sufijo ya está presente, no lo duplica.
- El descifrado elimina el sufijo configurado únicamente cuando está presente.
- `replace_suffix=False` conserva el nombre original en ambas operaciones.
- `suffix=None` deshabilita los cambios automáticos de nombre.
- Si el destino ya existe, la operación falla antes de transformar el origen. La publicación final vuelve a comprobar la colisión y nunca sobrescribe un destino ajeno.
- Cuando cambia el nombre, el resultado se publica sin sobrescritura y el origen se retira después de publicar correctamente el destino.

## Comportamiento

- Cifrado autenticado de archivos con XChaCha20-Poly1305 SecretStream.
- Procesamiento secuencial y memoria acotada.
- `replace()` y `in_place()` procesan por bloques en un temporal del mismo directorio y sustituyen el archivo mediante publicación atómica; `in_place()` conserva la ruta, no escribe destructivamente sobre los bytes de origen. El temporal es necesario porque el cifrado autenticado puede aumentar el tamaño del archivo y una escritura directa podría sobrescribir datos todavía no leídos.
- Verificación de identidad e integridad del origen antes de publicar.
- Bloqueo entre procesos y sincronización de operaciones por instancia.
- Backend PyNaCl en escritorio y backend ctypes con libsodium empaquetado en Android ARM64.
- Selección automática del backend; no requiere configuración manual.

La biblioteca opera sobre archivos del filesystem. No ofrece cifrado de nombres, cifrado recursivo de directorios ni una abstracción genérica de streams.

## Backends y plataformas

- **Linux y Windows:** PyNaCl se instala como dependencia de ejecución.
- **Android/Termux ARM64:** el wheel se construye en el propio Android, incluye `libsodium.so` y no declara PyNaCl como dependencia obligatoria.
- **macOS:** la compatibilidad permanece pendiente de validación; no se declara como plataforma soportada.
- Los wheels Android no son intercambiables con los wheels de escritorio.
- PyInstaller descubre el hook del paquete mediante entry points.

La biblioteca nativa incluida se construye desde libsodium 1.0.22, verificando la firma upstream y el SHA-256 del archivo fuente. Consulta `THIRD_PARTY_NOTICES.md` y `src/fscryptography/_native/lib/android-aarch64/BUILD-INFO.txt`.

## Cambio de formato desde fscryptography 0.2.0

Las versiones publicadas 0.1.0 y 0.2.0 utilizaban Google Tink y un formato de archivo distinto. Esta línea 0.3.0 sustituye esa implementación por SecretStream. **No existe compatibilidad de descifrado entre ambos formatos ni una migración automática de archivos cifrados con versiones anteriores.** Conserva la versión antigua y las claves correspondientes mientras necesites recuperar esos archivos.

También cambia el alcance de la API: esta línea deja de ofrecer cifrado de nombres de archivos/directorios, operaciones `Manager.dir`, contenedores MasterKey protegidos con contraseña mediante Argon2id y las primitivas Tink. La API nueva se centra en cifrado autenticado de contenido de archivos. No se promete compatibilidad de API con 0.1.0/0.2.0.

La versión 0.3.0 es una nueva línea de formato/API dentro de la etapa alpha. No debe publicarse hasta completar las pruebas de migración y empaquetado.

## Licencia

El código propio del proyecto es propietario y todos los derechos están reservados. Los componentes de terceros conservan sus licencias originales; consulta `LICENSE-CRYPT-STREAM` y `THIRD_PARTY_NOTICES.md`.
