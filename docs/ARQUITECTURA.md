# Conciliador Payway PLUSMAR · Arquitectura

Resumen tecnico. El detalle funcional esta en el README.md de la raiz.

## Stack

- Backend: Python + FastAPI, servido por uvicorn en 127.0.0.1:5070 (solo dentro del servidor), detras de nginx con HTTPS.
- Frontend: React, compilado a frontend/dist (se sirve el compilado; el codigo fuente esta en frontend/src).
- Base local: SQLite en data/ (fuera del repo).
- Asistente con IA: API de Anthropic, limitado por usuario y por hora.
- Correo: SMTP (alertas e informes).

## Servicios systemd (zyra-server)

| Servicio | Estado al 03/12/2026 |
|---|---|
| conciliador-plusmar | Aplicacion web, activo |
| conciliador-plusmar-sync | Inactivo entre ejecuciones |
| conciliador-plusmar-rapida | Inactivo entre ejecuciones |
| conciliador-plusmar-alertas | Inactivo entre ejecuciones |
| conciliador-plusmar-informe | Inactivo entre ejecuciones |

Pendiente de documentar: que dispara cada uno y con que frecuencia.

Todos trabajan en /opt/conciliador-plusmar/backend y corren con el usuario "conciliador", sin privilegios de root.

## Datos

- Lee la base de Voy en Bus por VPN con un usuario que solo puede ejecutar procedimientos almacenados (sql/).
- Nunca escribe en las bases de Voy en Bus.
- Tarjetas siempre enmascaradas (6 primeros y 4 ultimos digitos).

## Seguridad (resumen del informe del 06/11/2026)

- Contrasenas con PBKDF2-SHA256; sesion JWT en cookie HttpOnly, Secure, SameSite=Strict.
- Roles Admin, Supervisor y Consulta controlados por el servidor.
- Bloqueo por intentos fallidos; auditoria de accesos y exportaciones.
- Secretos solo en .env del servidor (permisos 640).
