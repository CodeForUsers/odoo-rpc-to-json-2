# Changelog

Todas las novedades, cambios y correcciones de `odoo-rpc-to-json-2`.

## [2.2.0] - 2026-12-30

### Added
- Contrato REST alineado con Odoo 19 `/json/2`: cuerpo con `ids`, `context` y kwargs; `create` exige `vals_list`; los recordsets se devuelven siempre como lista de ids.
- Allowlist global de métodos ORM públicos (`get_public_method` + lista del módulo). La lista de la clave solo puede restringir.
- Aceptación de claves nativas `res.users.apikeys` con scope `rpc` además de las claves `jrpc2_`.
- Contadores de rate limit por clave, campo `api_key_id` en los logs y rutas de documentación autenticadas bajo `/jsonrpc2/`.
- Workflow de CI para la rama `17.0`.

### Changed
- Versión técnica del módulo `17.0.18.2.2` (etiqueta de marketing `2.2.0`). Odoo 17 rechaza versiones con más de tres números tras la serie, así que `17.0.18.2.2` es válida y queda por encima de una instalación previa `17.0.2.1.0`.
- Vistas Odoo 17 con expresiones `invisible` en lugar de `attrs`. Se mantienen `<tree>` y `view_mode` `tree,form`.
- `create` de claves usa `@api.model_create_multi`.
- Autenticación por contraseña: `res.users.authenticate(db, login, password, user_agent_env)` y desactivada por defecto (`jsonrpc2.allow_password_auth`).
- `base.group_user` implica el grupo de usuario JSON-RPC; el grupo de usuario ya no implica `base.group_user`.
- CORS solo para orígenes listados en `jsonrpc2.cors_origins`.
- Selección de base de datos limitada a nombres permitidos por dbfilter; no se usa `list_dbs(force=True)`.
- IP del cliente tomada solo de `remote_addr`.
- UserError y ValidationError en REST responden 422.
- Rutas no reconocidas de `/json/2` responden 404 JSON.

### Breaking changes (Migrating from 2.1.0)
- `create` exige `vals_list`.
- Los resultados de recordset se devuelven siempre como lista de ids.
- La autenticación por contraseña en JSON-RPC está desactivada salvo `jsonrpc2.allow_password_auth`.
- Allowlist ORM global y denegación de modelos técnicos salvo listado explícito en la clave.
- La documentación pasa a `/jsonrpc2/...` y exige Bearer.
- `POST /json/2` exige `Content-Type: application/json`; si falta o no es JSON responde HTTP 415.
- Las claves API existentes siguen funcionando.

### Security
- Sin `cr.commit()` en la ruta de autenticación; `last_used` se actualiza como máximo una vez por minuto.
- Usuarios inactivos rechazados tras validar la clave o la contraseña.
- Los modelos técnicos se deniegan salvo que la clave los liste explícitamente.
- El contexto del cliente no puede activar `su` ni cambiar `uid`.
- Los logs son de solo lectura; el manager ve todos, el usuario solo los propios.
- `key_hash` restringido a `base.group_system`.
- El incremento del rate limit usa `SELECT ... FOR UPDATE` (`consume_rate_limit`) para evitar incrementos concurrentes no atómicos.
- `POST /json/2` rechaza Content-Type ausente o distinto de `application/json` con HTTP 415.
- Script `migrations/17.0.18.2.2/end-migrate.py` asigna el grupo de usuario JSON-RPC a los usuarios internos existentes.

## [1.0.1] - 2026-05-23

### Added
- Descripción y textos del módulo disponibles en **inglés y español**, alineados con el comportamiento real de los endpoints `/json/2` y `/jsonrpc2` y las medidas de seguridad implementadas (API keys con SHA-256 + `hmac.compare_digest`, límite de tamaño de cuerpo, bloqueo de métodos privados, etc.). 

### Fixed
- Pequeñas correcciones menores en el código y/o vistas (textos, detalles de presentación) **sin cambios en la API pública ni en los modelos de datos**.
- Ajustes menores en la documentación para que refleje con mayor precisión el flujo actual de autenticación Bearer y el comportamiento de errores HTTP/JSON-RPC.

## [1.0.0] - 2026-05-22

### Added
- Primera versión estable del módulo `odoo_rpc_to_json_2` para Odoo 16.0, 17.0 y 18.0.
- Endpoint REST moderno compatible con Odoo 19:
  - `POST /json/2/<model>/<method>` con cabeceras:
    - `Authorization: Bearer <api_key>`
    - `X-Odoo-Database: <db_name>` (opcional en entornos monobase).
- Endpoint legacy JSON-RPC 2.0:
  - `POST /jsonrpc2` con:
    - Autenticación por `api_key` en los parámetros.
    - Autenticación clásica por `db`, `login`, `password`.
- Capa de seguridad avanzada:
  - Almacenamiento seguro de claves de API mediante hash SHA-256 (nunca en texto plano).
  - Comparación de claves con `hmac.compare_digest` en recorrido completo O(N) sin salidas tempranas (mitigación de ataques de temporización).
  - Límite de tamaño de cuerpo de petición configurable por `JSONRPC2_MAX_BODY_BYTES` (por defecto 10 MB).
  - Expiración configurable de claves de API.
  - Bloqueo explícito de métodos ORM privados (que empiezan por `_`).
- UI administrativa centralizada:
  - Menú **JSON-RPC 2.0** para generar, gestionar y revocar claves de API.
  - Asistente para crear claves asociadas a usuarios, con nombre descriptivo y fecha de caducidad.
  - Vista de **API Logs** con trazas de auditoría (IP, BD, usuario, método, duración, estado y detalle de errores).
- Manejo de errores:
  - Respuestas JSON consistentes con el formato de errores de Odoo 19 para el endpoint `/json/2`, usando códigos HTTP semánticos (400, 401, 403, 404, 500).
  - Inclusión opcional del traceback (`debug`) solo en modo debug de Odoo.
- Documentación:
  - README detallado con ejemplos de uso para `/json/2` y `/jsonrpc2` usando `curl`.
  - Instrucciones de instalación y requisitos (carpeta `odoo_rpc_to_json_2`, versiones soportadas, licencia LGPL-3).
