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

secret = key.generate()

with Manager(secret) as manager:
    manager.file.encrypt("documento.txt")
    manager.file.decrypt("documento.txt")
```

La clave puede serializarse como Base64:

```python
encoded = key.encode(secret)
restored = key.decode(encoded)
```

`Manager` también acepta la clave en Base64. La clave es material secreto: guárdala fuera de los datos protegidos y no la incluyas en logs ni control de versiones.

## Comportamiento

- Cifrado autenticado de archivos con XChaCha20-Poly1305 SecretStream.
- Procesamiento secuencial y memoria acotada.
- Transformaciones in-place con temporales y publicación protegida.
- Verificación de identidad e integridad del origen antes de sustituirlo.
- Bloqueo entre procesos para operaciones concurrentes.
- Backend PyNaCl en escritorio y backend ctypes con libsodium empaquetado en Android ARM64.
- Selección automática del backend; no requiere configuración manual.

La API opera sobre archivos del filesystem. No ofrece cifrado de nombres, cifrado recursivo de directorios ni una abstracción genérica de streams.

## Backends y plataformas

- **Linux, Windows y macOS:** PyNaCl se instala como dependencia de ejecución.
- **Android/Termux ARM64:** el wheel se construye en el propio Android, incluye `libsodium.so` y no declara PyNaCl como dependencia obligatoria.
- Los wheels Android no son intercambiables con los wheels de escritorio.
- PyInstaller descubre el hook del paquete mediante entry points.

La biblioteca nativa incluida se construye desde libsodium 1.0.22, verificando la firma upstream y el SHA-256 del archivo fuente. Consulta `THIRD_PARTY_NOTICES.md` y `src/fscryptography/_native/lib/android-aarch64/BUILD-INFO.txt`.

## Cambio de formato desde fscryptography 0.2.0

Las versiones publicadas 0.1.0 y 0.2.0 utilizaban Google Tink y un formato de archivo distinto. Esta línea 0.3.0 sustituye esa implementación por SecretStream. **No existe compatibilidad de descifrado entre ambos formatos ni una migración automática de archivos cifrados con versiones anteriores.** Conserva la versión antigua y las claves correspondientes mientras necesites recuperar esos archivos.

También cambia el alcance de la API: esta línea deja de ofrecer cifrado de nombres de archivos/directorios, operaciones `Manager.dir`, contenedores MasterKey protegidos con contraseña mediante Argon2id y las primitivas Tink. La API nueva se centra en cifrado autenticado de contenido de archivos. No se promete compatibilidad de API con 0.1.0/0.2.0.

La versión 0.3.0 es una nueva línea de formato/API dentro de la etapa alpha. No debe publicarse hasta completar las pruebas de migración y empaquetado.

## Licencia

El código propio del proyecto es propietario y todos los derechos están reservados. Los componentes de terceros conservan sus licencias originales; consulta `LICENSE-CRYPT-STREAM` y `THIRD_PARTY_NOTICES.md`.
