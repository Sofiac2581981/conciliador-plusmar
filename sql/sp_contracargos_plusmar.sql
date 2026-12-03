CREATE DEFINER=`root`@`%` PROCEDURE `unibus_payway`.`sp_contracargos_plusmar`(
  IN p_desde DATE,
  IN p_hasta DATE
)
BEGIN
  /* Valores en revision de PLUSMAR informados por Payway (Lindo Software - 29/10/2026).
     Regla de Emanuel (igual que sp_conciliacion_dinamica): codigo 1507 + api_status 'accredited'
     + cantidad de cuotas distinta de 3. Un 1507 sin esas tres condiciones es devolucion.
     Uso: CALL unibus_payway.sp_contracargos_plusmar('2026-05-01', '2026-10-29'); */
  SELECT
    p.id_Presentadas,
    p.fecha_pres,
    p.fecha_compra,
    p.fecha_pago,
    p.importe,
    p.establecimiento,
    p.estado,
    p.api_status,
    p.tid,
    RIGHT(p.nro_autorizacion, 6) AS autorizacion,
    p.nro_comprobante,
    p.nro_lote,
    p.cant_cuotas,
    CASE
      WHEN NULLIF(REGEXP_REPLACE(IFNULL(p.nro_tarjeta, _utf8mb4'' COLLATE utf8mb4_unicode_ci), '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NULL
        THEN NULL
      ELSE CONCAT(
        LEFT(REGEXP_REPLACE(p.nro_tarjeta, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 6),
        _utf8mb4'****' COLLATE utf8mb4_unicode_ci,
        RIGHT(REGEXP_REPLACE(p.nro_tarjeta, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 4))
    END AS tarjeta,
    NULLIF(TRIM(p.api_site_transaction_id), _utf8mb4'' COLLATE utf8mb4_unicode_ci) AS orderIdgral
  FROM Presentadas_Payway p
  WHERE CAST(p.cod_operacion AS UNSIGNED) = 1507
    AND p.api_status = _utf8mb4'accredited' COLLATE utf8mb4_unicode_ci
    AND CAST(IFNULL(p.cant_cuotas, 0) AS UNSIGNED) <> 3
    AND p.establecimiento IN (_utf8mb4'22403448' COLLATE utf8mb4_unicode_ci, _utf8mb4'84972330' COLLATE utf8mb4_unicode_ci)
    AND p.fecha_pres >= p_desde
    AND p.fecha_pres < DATE_ADD(p_hasta, INTERVAL 1 DAY)
  ORDER BY p.fecha_pres, p.id_Presentadas;
END
