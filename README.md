# Conciliador Payway v39 (una instancia por empresa)

v34: residuo "Campana y otros descuentos sin concepto identificado" siempre para revisar y bloque rojo "Pasar la liquidacion de Payway: se encontraron items nuevos" en el mail diario (ultimos 7 dias).

v32: justificacion por motivo (Pruebas de test, Venta/Devolucion en otra fecha, Tarjeta sin datos de Payway), tarjetas de prueba (Sincronizacion) y claves BINES_SIN_PAYWAY / MARCAS_SIN_PAYWAY.

v31: pedido del contador en Conciliacion: diferencia neta (Payway - venta) justificada, apertura del Importe Payway, % conciliado sobre valor absoluto (max 100 %), estado de pago en importe Payway, columna Payway - venta por operacion y totales del detalle y del CSV.

v30: selector de comercio apto para instancias con venta completa (se oculta y se ignora en Resto, Control y Medios).

v39: "Devoluciones en plazo de Payway" (devolucion sin cobro con menos de PLAZO_DEVOLUCION_DIAS, por defecto el
mismo plazo que las ventas); la alerta diaria usa cada plazo para lo suyo.

v38: justificacion con "Diferencias temporales" (ordenes que cierran en cero con toda su historia) y
"Pendiente de presentacion" (venta sin cobro con menos de PLAZO_PRESENTACION_DIAS, 6 por defecto); alerta diaria
con el mismo plazo (antes 3 dias).

v37: boton "Revision para Contact" (mail a Contact Center + caso por operacion + registro en contact_envios),
"Resuelto por" al cerrar casos, y reintegros por disputa ganada (1507 accredited, estado pagado) fuera de valores en revision.

v36: justificacion con las devoluciones separadas (pedido de Rodrigo, 16/11/2026): "Venta sin cobro" y
"Devoluciones pendientes en Payway"; "Cobro sin venta" y "Devoluciones de Payway sin registrar en ventas".
Con el SP sp_conciliacion_dinamica_7: devoluciones de una misma orden hechas en dias distintos quedan conciliadas.

v35: comercio asignado por marca de tarjeta (definicion de Rodrigo, 16/11/2026). Claves .env COMERCIO_BINES
(ej. 4:22403448,5:84972330,2:84972330; como empieza el numero de la tarjeta, regla principal) y COMERCIO_MARCAS
(ej. VISA:22403448,MASTER:84972330; nombre del medio de pago, solo si la venta no trae numero de tarjeta): las ventas
que Payway todavia no informo se ven en el comercio de su tarjeta; "Sin numero" aparece solo si queda alguna de otra
marca. No se guarda nada ni cambia ningun importe. Sin las claves se comporta igual que la v34.

v29: desglose con arancel por tasa, costo financiero e IVA por alicuota, base imponible IVA e imputacion Bejerman
(sp_liquidaciones_payway_detalle). Claves .env: TASAS_DEBITO, TASAS_CREDITO, COMERCIO_BANCOS, CENTRO_COSTO, CENTRO_COSTO_CAMPANA.

v28: modulo "Desglose impositivo" (sp_liquidaciones_payway). Se prende con ESTABLECIMIENTOS en el .env;
etiquetas de marca del selector con COMERCIO_ETIQUETAS (ej. 22403448:Visa,84972330:Mastercard).

Mismo codigo para PLUSMAR y VoyenBus. Lo propio de cada empresa va en su .env (EMPRESA, EMPRESA_NOMBRE, MOD_VENTAS,
MOD_CONTRACARGOS, RENOMBRAR_CONTRACARGO, SELECTOR_COMERCIO). Sin esas claves se comporta igual que la v26 de PLUSMAR.
- deploy/: archivos de PLUSMAR (conciliador-plusmar.zyrasite.com, puerto 5070)
- deploy/unibus/: archivos de VoyenBus (conciliador-unibus.zyrasite.com, puerto 5071, /opt/conciliador-unibus)

## Detalle original (PLUSMAR)

Lindo Software - conciliador-plusmar.zyrasite.com

- backend/: FastAPI (API + sirve el front compilado), sincronizacion (app/sync.py), CLI de usuarios (app/cli.py)
- frontend/src: React + Vite (fuente). frontend/dist: compilado que sirve el backend.
- deploy/: servicios systemd, timer nocturno, Nginx y ejemplo de .env
- data/ (en el servidor): SQLite, lock y backups diarios (7 dias)

Fuente: unibus_payway.sp_conciliacion_dinamica_2 en 10.1.10.119 con el usuario conciliador_ro (solo EXECUTE).
Sincronizacion: 04:00, ultimos 180 dias en tramos de 30 dias. La web solo lee la SQLite.

Compilar el front: cd frontend && npm install && npm run build
Sincronizacion manual: cd backend && ../venv/bin/python -m app.sync --desde AAAA-MM-DD --hasta AAAA-MM-DD
Crear usuario: cd backend && ../venv/bin/python -m app.cli crear-usuario <usuario> admin "Nombre"


## v40 (17/11/2026)
- Módulo **Venta Commander** (solo PLUSMAR, `MOD_COMMANDER=1`): conciliación de la venta de Plusmar contra los reportes
  "Detalle de Liquidación" del Commander, por quincena. Carga en el navegador (sin subir el archivo), grilla con
  justificación como Payway, comentarios por boleto y nivel de usuario **Externo** (el administrativo de Plusmar: solo
  ve este módulo y comenta). Usa `ventas_plusmar_todo`: no hay SP nuevo.
- Justificación de Payway: la tarjeta **Diferencia en conciliadas** cuenta y filtra solo las operaciones con diferencia
  (antes, todas las conciliadas).

## v41 (18/11/2026)
- El módulo de la v40 pasa a ser **Conciliación Commander**, separado de la conciliación de tarjetas: bloque propio
  del menú ("VENTA · COMMANDER"), **período elegido por el administrativo** (el mismo que exportó del Commander) en
  lugar de quincena, casilleros por período (reemplazar o borrar), botón **Conciliar** que busca la venta del mismo
  período y guarda el resultado, aviso **"Hay cambios desde la última conciliación"** e **historial**. Comentarios
  atados al boleto. Tablas `comm_*` (las `cmd_*` de la v40 quedan sin uso).

## v57 (09/12/2026)
Solo cambia el flujo del pase (`.github/workflows/pase-prod.yml`); el conciliador no cambia.
- El pase respalda la base **solo cuando cambia algo de `backend/`** (antes la copiaba entera, 229 MB, en cada pase).
- El respaldo va comprimido: `/root/backups/conciliador-plusmar.db.FECHA.bak.gz`.
- Se conservan los **últimos 3** respaldos de base hechos por el pase; los más viejos se borran solos.
  El número está arriba del flujo (`CONSERVAR=3`).
- No cambia el backup del código (`rollback-conciliador-plusmar-FECHA.tar.gz`), ni el backup diario propio
  del conciliador en `data/backups`.

## v56 (09/12/2026)
Solo documentación (este apartado y CHANGELOG.md). Es además el primer pase hecho por botón, para probar el circuito.

## v55 (09/12/2026) · Deploy por git
No cambia ninguna línea del conciliador. Desde esta versión PLUSMAR **no se actualiza más con paquetes por FileZilla**:
- `/opt/conciliador-plusmar` es una copia de git del repo `Sofiac2581981/conciliador-plusmar` (rama `main`).
- `frontend/dist` (la web compilada) **va dentro del repo**: lo que se pasa a producción es byte a byte lo que se probó
  y el servidor no compila nada. Si cambia `frontend/src` hay que subir también el `dist` que le corresponde.
- **Push a `main`**: corre *Verificar* en GitHub (compilan los `.py`, y `frontend/dist` es exactamente lo que sale de
  compilar `frontend/src`). No entra al servidor.
- **Pase a producción**: Actions → *Pase a PRODUCCION (conciliador PLUSMAR)* → escribir `PASAR`. Repite la verificación,
  frena si hay archivos tocados a mano o una sincronización corriendo, hace backup del código y de la base
  (`/root/backups/rollback-conciliador-plusmar-FECHA.tar.gz` y `conciliador-plusmar.db.FECHA.bak`; ver v57), actualiza, reinicia
  solo `conciliador-plusmar` y controla: web 200, `/api/marca` = PLUSMAR, `/api/kpis` sin sesión 401, la web servida
  igual a la del repo, los 4 timers programados y 0 errores de Python en el arranque. Si falla uno, vuelve sola a la
  versión anterior. Deja anotado el pase en `/root/deploy-estado/conciliador-plusmar.version`.
- **Restaurar**: Actions → *Restaurar PRODUCCION (conciliador PLUSMAR)* → escribir `RESTAURAR`. Vuelve el código y la web
  al pase anterior. No deshace cambios en la base (para eso está el backup).
- El pase **no** instala dependencias (`backend/requirements.txt`), **no** copia servicios, timers ni nginx (`deploy/`)
  y **no** crea los SP (`sql/`): eso sigue siendo a mano. No toca `.env`, `data/`, `venv/` ni la instancia de VoyenBus.
- No hay ambiente de test: la única instancia es producción. Por eso nada llega al servidor sin el botón.

## v54 (02/12/2026)
sync.ajustes_stage, nueva regla 0) _payway_partido_por_tramo: la sincronización llama al SP en tramos de TRAMO_DIAS; si la
fecha de Payway de una operación cae en un tramo y la de su venta en el siguiente, el tramo sin la venta devuelve un
SOLO_PAYWAY suelto (sin boleto ni venta) y el otro la operación con su venta (ids distintos, quedaban los dos). Se quita el
suelto cuando su op_key (orden|tipo|id_payway) está en otro renglón con boleto: queda igual al SP con el rango entero y el
importe de Payway lo toma ese renglón (Payway total igual). Verificado el 02/12/2026 llamando al SP partido y junto en los 4
casos de la base (1005266724, DEC-20260803221213_23186, 01M1590HBHXHE1MPZK5H75AT39, DEC-20260930092845_10458). Efecto: la
tarjeta "Conciliadas sin diferencia" vuelve a 0 (octubre daba -152.460) y la diferencia sale en su motivo real.

## v53 (02/12/2026)
main.detalle: vuelve a FROM conciliacion sin alias (la v48 puso t0 y las condiciones de las tarjetas, que nombran
conciliacion.orderIdgral, daban HTTP 500 al hacer clic en una tarjeta de la justificación o filtrar por canal).

## v52 (27/11/2026)
Corrección de la v51 (vista en la prueba en seco con datos reales, antes de sincronizar): _sin_site_por_tarjeta toca solo
los renglones de la devolución que tenían diferencia (DIF_IMPORTE/SOLO_VENTA), nunca uno ya conciliado de la misma orden; y
si el importe no cierra, esos renglones quedan DIF_IMPORTE (ya tienen Payway) en vez de seguir como SOLO_VENTA.

## v51 (27/11/2026)
Análisis de Facundo (PLUSMAR 01-23/11). sync.ajustes_stage: (1) _sin_site_por_tarjeta: devolución SIN_SITE de Payway ->
orden cuya venta tiene la misma tarjeta (bin6+ult4) y le falta devolución; única candidata; el importe pasa al primer
renglón de la orden y el SIN_SITE se quita (Payway igual); CONCILIA si cierra. (2) NARANJA_BINES (589562) junto a
CABAL_BINES en la regla de MODO; medio "… · MODO · Naranja". (3) _venta_sin_orden_por_localizador: SOLO_PAYWAY Venta
cuyo orderIdgral es un localizador con ventas sin orden que suman exacto -> CONCILIA con importe y boletos.

## v50 (27/11/2026)
Conciliación Commander (solo pantalla): semáforo del período en el paso 1 (verde completo / amarillo faltan / rojo datos
de la base que no pasan controles) y punto de color por casillero; aviso en el paso 2 y en el resultado de qué pools quedan
afuera. El cruce ya concilia solo los pools con reporte (commander._cruzar: la base de un (empresa, canal) sin reporte no
entra) — verificado en el código; no cambia el backend.

## v49 (27/11/2026)
Conciliación Commander, paso 1: al abrir un período (usuarios Admin/Supervisor), si hay casilleros vacíos se llama solo a
/api/commander/base/traer (sin reemplazar lo de Excel) y se recarga; aviso de cuántos y cuáles reportes faltan para el 100%
(subirlos por Excel) o de que están todos. Verificado el 27/11/2026: los 5 reportes que hay en unibus.sittPlusmar coinciden
renglón por renglón con los Excel de Facundo (6.445 renglones, 0 diferencias); faltan común PR7, web PLP y los 3 de app.
Además: mail diario a las 08:15 (deploy/conciliador-plusmar-alertas.timer), después de la sincronización rápida de las 08:00.

## v48 (27/11/2026)
(1) sync.ajustes_stage: orden+tipo toda en DIF_IMPORTE cuyos boletos suman exacto lo de Payway -> CONCILIA (importeTarj de
cabecera distinto del cobrado; PLUSMAR: 135 devoluciones 30/06-18/09/2026; VoyenBus: MW2R0YWH-9VNI2). (2) db.comercio_asignado_sql:
una devolución sin NroTarj usa la tarjeta de la venta de la misma orden y boleto (subconsulta con alias t0; las vistas y los
dos usos de main.py pasan el alias). (3) /api/exportar: por defecto EXPORT_ESENCIALES (las 26 de Rodrigo + formaPago, más
payway_menos_venta_operacion); columnas=todas saca DETALLE_COLS. Checkbox "Todas las columnas" en Conciliación.

## v47 (25/11/2026)
Análisis de Rodrigo (doc 5). En la sincronización (sync.ajustes_stage, antes de guardar la ventana): (1) ventas por MODO con
Amex (BIN 34/37, AMEX_PREFIJOS) o Cabal (CABAL_BINES, hoy 650087 y 650272) sin nada en Payway salen de la conciliación, como
las Amex/Cabal de Decidir; en la venta el medio pasa a "… · MODO · American Express/Cabal" (otra procesadora, no conciliable).
(2) Venta y anulación del mismo localizador con órdenes distintas que suman cero, sin Payway: autoconciliado_Venta.
Requiere una sincronización completa (y el tramo viejo) para aplicarse a lo ya cargado.

## v46 (24/11/2026)
Desglose impositivo: una liquidación sin ventas (bruto 0) cuyo importe entero queda sin concepto se clasifica como
"Descuento de campaña (ajuste de Payway)" (cuenta y centro de costo de campañas) y no dispara la alerta de ítems nuevos.
Verificado con datos reales: Pagos_Payway no identifica la campaña (dto_campania siempre 0, tipoliq siempre E) ni hay
operaciones en Liquidadas_Payway; las 4 liquidaciones de ese tipo de Visa de octubre suman exactamente los 54.000 de campañas
del resumen. Un residuo dentro de una liquidación con ventas se sigue avisando.

## v45 (20/11/2026)
Conciliación Commander: botón "Traer de la base" en el paso 1. Lee los reportes del período desde COMMANDER_TABLA_BASE
(unibus.sittPlusmar, de Emanuel; GRANT SELECT solo sobre esa tabla) y los guarda como si fueran Excel (pasaje y tasa en
renglones aparte), con los mismos controles (Total Liquidación y fechas del período). Convive con el Excel: no reemplaza un
reporte subido desde Excel salvo que se pida. Columna comm_reportes.origen ('excel' o 'base'). Payway sin cambios.

## v44 (18/11/2026)
Conciliación Commander: (1) la venta se compara por su importe neto (importeOrig - importeDescuento): la venta con descuento
queda Conciliada (antes "Descuento en el Commander", explicada pero contada como diferencia); anulaciones y devoluciones
siguen contra importeOrig. (2) Tabla comm_estadisticas: resumen por empresa y canal de cada conciliación, se guarda
siempre; panel "Estadísticas" (cada cuánto se concilia, % con diferencia por pool, a analizar por pool en el tiempo).
(3) Retención COMMANDER_RETENCION_DIAS (90): borra detalle y encabezado de conciliaciones viejas salvo la última de cada
período, y los reportes de períodos sin actividad en ese plazo; corre al arrancar, al conciliar y al abrir estadísticas.
(4) El Admin puede borrar una conciliación anterior del historial. Reglas v44: hay que volver a conciliar.

## v43 (18/11/2026)
Conciliación Commander: "Vendido y anulado en el Commander" (venta + anulación o devolución por el total del mismo boleto,
suma cero, sin movimientos en nuestra base) deja de contar como diferencia: sale de la justificación, del filtro "Con
diferencia" y del conteo "con diferencia"; se ve aparte ("No son diferencia: N boletos" + Ver). Las tarjetas de la
justificación cuentan boletos distintos (y los movimientos entre paréntesis si son más). Reglas v43: las conciliaciones
guardadas avisan "Se actualizaron las reglas" y hay que volver a conciliar. Payway sin cambios.

## v42 (18/11/2026)
- Conciliación Commander: estado **"Vendido y anulado en el Commander"** (explicado): boletos cuyos movimientos del
  Commander en el período suman cero y no tienen ninguno en nuestra base (ej. venta y anulación en la agencia U06).
  Los vendidos y devueltos con retención siguen en "Solo en el Commander" (a analizar), por decisión de Mariano.
  Las conciliaciones guardadas con reglas anteriores avisan que hay que volver a conciliar.
