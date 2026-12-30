# Changelog

Todas las novedades, cambios y correcciones de `odoo-rpc-to-json-2`.

## [2.2.0] - 2026-12-30

### Added
- Contrato REST alineado con Odoo 19: cuerpo con `ids`, `context` y kwargs; `create` exige `vals_list`; los recordsets se serializan siempre como lista de ids.
- Allowlist ORM global (`read`, `search`, `search_read`, `search_count`, `create`, `write`, `unlink`, `name_get`, `name_search`, `fields_get`, `default_get`, `onchange`, `read_group`, `copy`, `action_archive`, `action_unarchive`, `exists`, `export_data`) combinada con `get_public_method`.
- Contadores de rate limit por clave API, independientes del log de auditoría.
- Campo `api_key_id` en `jsonrpc2.api.log`.
- Rutas de documentación autenticadas bajo `/jsonrpc2/` (`docs`, `schema`, `models`, `openapi.json`, `postman_collection.json`).
- Catch-all JSON 404 para rutas `/json/2` no reconocidas.
- CI de la rama 16.0.

### Changed
- Versión técnica del módulo: `16.0.18.2.2.0` (etiqueta comercial `2.2.0`). En Odoo 16, la instalación previa `18.0.2.1.0` se adapta a `16.0.18.0.2.1.0`; una versión `16.0.2.2.0` se trataría como downgrade y las migraciones no se ejecutarían.
- `POST /json/2` exige `Content-Type: application/json` (se acepta charset opcional). Un tipo ausente o distinto responde HTTP 415.
- El incremento del rate limit usa `consume_rate_limit()` con `SELECT ... FOR UPDATE` en todas las rutas autenticadas con clave API.
- Selección de base de datos mediante `request.db` y la lista filtrada; ya no se usa `list_dbs(force=True)`.
- `base.group_user` implica el grupo de usuario JSON-RPC; el grupo JSON-RPC ya no implica `base.group_user`.
- Los logs son visibles por el usuario dueño; el manager los ve todos en solo lectura.
- La IP del cliente se toma solo de `remote_addr`.
- CORS desactivado por defecto; orígenes en `jsonrpc2.cors_origins`.
- Autenticación por contraseña en `/jsonrpc2` desactivada salvo `jsonrpc2.allow_password_auth`.
- `last_used` se actualiza como máximo una vez cada 60 segundos y sin `cr.commit()` explícito.

### Breaking changes (migrating from 2.1.0)
- `create` exige `vals_list`.
- Los resultados de recordset se devuelven siempre como lista de ids.
- La autenticación por contraseña en JSON-RPC está desactivada salvo `jsonrpc2.allow_password_auth`.
- Allowlist ORM global y denegación de modelos técnicos.
- La documentación pasa a `/jsonrpc2/...` y requiere Bearer.
- `Content-Type: application/json` es obligatorio en `/json/2`.
- Las claves API existentes siguen funcionando.

### Security
- Modelos técnicos (`ir.*`, `jsonrpc2.*`, `bus.*` e infraestructura) denegados salvo lista explícita en la clave y ACL.
- El contexto del cliente no puede activar `su` ni cambiar `uid`.
- Usuarios inactivos reciben 401 genérico.
- `key_hash` restringido a `base.group_system`.
- Un no-manager solo puede generar claves para sí mismo y no puede reasignar `user_id`.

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
