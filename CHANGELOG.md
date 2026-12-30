# Changelog

Todas las novedades, cambios y correcciones de `odoo-rpc-to-json-2`.

## [2.2.0] - 2026-12-30

Versión comercial `2.2.0`. En Odoo 18 la versión técnica del manifiesto es `18.0.2.2.0`, que actualiza instalaciones existentes de `18.0.2.1.0`.

### Breaking changes (migrating from 2.1.0)
- `create` exige `vals_list`.
- Los resultados de recordset se devuelven siempre como lista de ids.
- La autenticación por contraseña en JSON-RPC está desactivada salvo `jsonrpc2.allow_password_auth`.
- Allowlist ORM global y denegación de modelos técnicos.
- La documentación pasa a `/jsonrpc2/...` y exige Bearer.
- `POST /json/2` exige `Content-Type: application/json` (se acepta charset opcional); en caso contrario responde HTTP 415.
- Las claves API existentes siguen funcionando.

### Added
- Contrato REST alineado con Odoo 19: cuerpo con `ids`, `context` y kwargs; `create` exige `vals_list`; los recordsets se serializan siempre como lista de ids.
- Resolución de base de datos mediante `dbfilter` / `request.db`, sin `list_dbs(force=True)`.
- Allowlist ORM global basada en `get_public_method`; las claves solo pueden restringir métodos.
- Contadores de rate limit por clave API, independientes del log de auditoría e incrementados de forma atómica con `SELECT ... FOR UPDATE`.
- Script `migrations/18.0.2.2.0/end-migrate.py` que asigna a los usuarios internos el grupo JSON-RPC 2.0 User.
- Campo `api_key_id` en `jsonrpc2.api.log`.
- Aceptación opcional de claves nativas `res.users.apikeys` cuando el modelo existe.
- Parámetros `jsonrpc2.allow_password_auth` (desactivado por defecto) y `jsonrpc2.cors_origins`.
- Endpoints de documentación bajo `/jsonrpc2/*`, protegidos con Bearer.
- Workflow de CI para la rama 18.0.

### Changed
- Vistas Odoo 18: expresiones `invisible`, vistas `<list>` y `view_mode` `list,form`.
- `create` de claves usa `@api.model_create_multi`.
- Autenticación por contraseña en Odoo 18: `authenticate(db, credential, user_agent_env)`.
- `base.group_user` implica el grupo de usuario JSON-RPC; el grupo JSON-RPC ya no implica usuario interno.
- Logs de manager en solo lectura; cada usuario ve solo sus propios logs.
- `last_used` se actualiza como máximo una vez cada 60 segundos y sin `cr.commit()` en la ruta de autenticación.
- Documentación, OpenAPI, Postman y la descripción estática reflejan el contrato y la seguridad actuales.

### Removed
- CORS `*` y carga de Swagger desde CDN.
- Contador de llamadas del cron, que ya no existe en Odoo 18.
- Autenticación por contraseña habilitada por defecto.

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
