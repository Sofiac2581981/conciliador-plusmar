CREATE DEFINER=`root`@`%` PROCEDURE `unibus_payway`.`sp_liquidaciones_payway_detalle`(
  IN p_desde DATE,
  IN p_hasta DATE,
  IN p_establecimientos VARCHAR(500)
)
BEGIN
  /* =====================================================================
     sp_liquidaciones_payway_detalle  (Lindo Software - 12/11/2026)
     Complemento de sp_liquidaciones_payway. Para las mismas liquidaciones
     (Pagos_Payway por establecimiento y fecha de pago) devuelve el detalle
     de Liquidadas_Payway agrupado por liquidacion, tasa de arancel, plan
     (1 pago / cuotas) y codigo de IVA del costo financiero:
       - arancel por tasa: para separar credito, debito y cuotas y controlar
         las tarifas acordadas con Payway;
       - costo financiero por codigo de IVA (id_iva_cf): I = gravado 21 %,
         vacio = gravado 10,5 %, E = exento. Validado contra la "Base
         Imponible IVA" del resumen mensual de octubre 2026 de PLUSMAR.
       - iva_105_por_operacion: IVA 10,5 % redondeado operacion por operacion.
     Une Liquidadas con Pagos por establecimiento + numero de liquidacion +
     fecha de presentacion (la misma union que usa sp_conciliacion_dinamica_2).
     Solo lectura: no modifica ninguna tabla.
     p_establecimientos: lista separada por comas (ej. '19905306,46877577').
     ===================================================================== */
  SELECT
    CAST(k.num_est AS CHAR) AS nro_comercio,
    CAST(k.nroliq AS CHAR) AS nro_liq,
    DATE(k.fpres) AS fecha_presentacion,
    k.fecha_pago,
    l.porcdto_arancel AS tasa_arancel,
    IF(CAST(IFNULL(NULLIF(TRIM(l.plan_cuot), _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'0' COLLATE utf8mb4_unicode_ci) AS UNSIGNED) > 0,
       _utf8mb4'cuotas' COLLATE utf8mb4_unicode_ci,
       _utf8mb4'1 pago' COLLATE utf8mb4_unicode_ci) AS plan,
    IFNULL(NULLIF(TRIM(l.id_iva_cf), _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'-' COLLATE utf8mb4_unicode_ci) AS codigo_iva_cf,
    COUNT(*) AS operaciones,
    ROUND(SUM(IF(l.signo_arancel = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(l.arancel, 0)), 2) AS arancel,
    ROUND(SUM(IF(l.signo_cf = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(l.costo_fin, 0)), 2) AS costo_financiero,
    ROUND(SUM(ROUND(IF(l.signo_cf = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(l.costo_fin, 0) * 0.105, 2)), 2) AS iva_105_por_operacion,
    ROUND(SUM(IF(l.signo = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(l.importe, 0)), 2) AS importe
  FROM (
    SELECT DISTINCT p.num_est, p.nroliq, p.fpres, DATE(p.fpag) AS fecha_pago
    FROM Pagos_Payway p
    WHERE p.fpag >= p_desde
      AND p.fpag < DATE_ADD(p_hasta, INTERVAL 1 DAY)
      AND (p_establecimientos IS NULL
           OR CHAR_LENGTH(TRIM(p_establecimientos)) = 0
           OR FIND_IN_SET(
                CONVERT(CAST(p.num_est AS CHAR) USING utf8mb4) COLLATE utf8mb4_unicode_ci,
                CONVERT(REPLACE(p_establecimientos, _utf8mb4' ' COLLATE utf8mb4_unicode_ci, _utf8mb4'' COLLATE utf8mb4_unicode_ci) USING utf8mb4) COLLATE utf8mb4_unicode_ci
              ) > 0)
  ) k
  INNER JOIN Liquidadas_Payway l
    ON l.num_est = k.num_est
   AND l.fpres = k.fpres
   AND l.nro_liq = k.nroliq
  GROUP BY k.num_est, k.nroliq, k.fpres, k.fecha_pago, l.porcdto_arancel, plan, codigo_iva_cf
  ORDER BY nro_comercio, k.fecha_pago, nro_liq, tasa_arancel, plan, codigo_iva_cf;
END
