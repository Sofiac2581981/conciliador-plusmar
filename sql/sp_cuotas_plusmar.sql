-- SP en AMPHORA (10.0.103.30, MySQL 5.0.95), esquema amphora. Creado el 03/11/2026 con el usuario consulta.
-- Permiso: GRANT EXECUTE ON PROCEDURE amphora.sp_cuotas_plusmar TO 'conciliador_ro'@'10.10.11.%' (lo creó Lucas).
-- Verificado: CALL ('2026-10-01','2026-10-31') = 10.079 órdenes / 15.893 boletos, 570 ms.
CREATE DEFINER=`consulta`@`%` PROCEDURE `amphora`.`sp_cuotas_plusmar`(
  IN p_desde DATE,
  IN p_hasta DATE
)
BEGIN
  /* =====================================================================
     sp_cuotas_plusmar  (Lindo Software - 03/11/2026)
     Cantidad de cuotas por orden de la venta de PLUSMAR (grupo PLUM),
     para el Conciliador Payway PLUSMAR. Las cuotas no existen en unibus.
     Solo lectura. Sin datos personales: devuelve orden, cuotas y boletos.
     Las cuotas son unicas por orden (verificado en octubre 2026: 10.079
     ordenes, ninguna con dos valores distintos).
     Excluye ordenes NULL o vacias ('').
     Uso: CALL amphora.sp_cuotas_plusmar('2026-10-01', '2026-10-31');
     ===================================================================== */
  SELECT
    v.orderIdGral,
    MAX(NULLIF(TRIM(v.cuotas), '')) AS cuotas,
    COUNT(*) AS boletos
  FROM amphora.big_ventasaplanadas v
  WHERE v.grupo = 'PLUM'
    AND v.fechaVenta >= p_desde
    AND v.fechaVenta < DATE_ADD(p_hasta, INTERVAL 1 DAY)
    AND TRIM(v.orderIdGral) <> ''
  GROUP BY v.orderIdGral;
END
