# Changelog · Conciliador Payway PLUSMAR

## v57 · 09/12/2026
- Pase a produccion: la base se respalda solo cuando cambia backend/, comprimida (.bak.gz), y se conservan los ultimos 3 respaldos de base hechos por el pase.
- Sin cambios en el codigo del conciliador.

## v56 · 09/12/2026
- Documentacion del deploy por git en README.md. Primer pase a produccion hecho por boton.

## v55 · 09/12/2026
- Deploy por git: /opt/conciliador-plusmar pasa a ser copia de git del repo.
- frontend/dist (la web compilada) entra al repo; .gitignore deja de excluirlo.
- Flujos: Verificar (cada push, sin entrar al servidor), Pase a PRODUCCION (boton + PASAR) y Restaurar PRODUCCION (boton + RESTAURAR).
- Sin cambios en el codigo del conciliador: la web compilada es identica a la de la v54 (index-BKkmapqL.js).

## v1.0.0 · 03/12/2026
- Carga inicial en git a partir de la version en produccion (/opt/conciliador-plusmar, zyra-server).
- Fuera del repo: .env, data/ (base y backups), venv/, frontend/node_modules/ y frontend/dist/ (se genera con el build). Desde la v55 frontend/dist/ si esta en el repo.
