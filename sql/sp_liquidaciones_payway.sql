CREATE DEFINER=`root`@`%` PROCEDURE `unibus_payway`.`sp_liquidaciones_payway`(
  IN p_desde DATE,
  IN p_hasta DATE,
  IN p_establecimientos VARCHAR(500)
)
BEGIN
  /* =====================================================================
     sp_liquidaciones_payway  (Lindo Software - 11/11/2026)
     Una fila por liquidacion de Payway (Pagos_Payway), leida directo por
     numero de establecimiento y fecha de pago, sin pasar por las ventas.
     Devuelve el desglose del "Resumen Mensual de Liquidaciones" de Payway,
     cada concepto con su signo. Validado contra los resumenes de octubre
     2026 de PLUSMAR: Visa 0022403448 y Mastercard 0084972330.

     Mapeo (columna de Pagos_Payway -> renglon del resumen mensual):
       impbruto      -> Total presentado
       impret        -> Arancel (credito + debito + cuotas)
       retiva_d1     -> IVA 21% sobre arancel
       costo_cuoemi  -> Servicio costos financieros (neto de devoluciones)
       retiva_cuo1   -> IVA sobre costos financieros (21% + 10,5%)
       cargo_edc_e   -> Serv. Ecommerce (cargo por transacciones)
       iva1_edc_e    -> IVA del cargo Ecommerce
       ret_ingbru    -> Retencion IIBB jurisdiccion prov_ingbru (C = CABA)
       ret_ingbru4   -> Retencion IIBB SIRTAC
       percep_ba     -> Percepcion IIBB Buenos Aires
       imp_db_cr     -> Impuesto Ley 25.413 (debitos y creditos)
       retiva_esp    -> Retencion IVA especial
       impneto       -> Saldo (neto percibido)
       otros_descuentos = bruto - neto - suma de los conceptos anteriores:
                     -> Dto. por ventas campana (Ajuste DB ventas c/dto.)
     Solo lectura: no modifica ninguna tabla.
     p_establecimientos: lista separada por comas (ej. '22403448,84972330').
     ===================================================================== */
  SELECT
    x.*,
    ROUND(x.bruto - x.neto
      - x.arancel - x.iva_arancel
      - x.costo_financiero - x.iva_costo_financiero
      - x.cargo_ecommerce - x.iva_cargo_ecommerce
      - x.cargo_pex - x.imp_serv - x.iva1_xlj - x.iva2_xlj
      - x.cargo_x_liq - x.iva_cargo_x_liq
      - x.ret_iva_especial - x.ret_iva - x.ret_ganancias
      - x.ret_iibb_1 - x.ret_iibb_2 - x.ret_iibb_3 - x.ret_iibb_sirtac - x.ret_iibb_5 - x.ret_iibb_6
      - x.percep_iibb_bsas - x.percep_iibb_agip - x.ret_iibb_agip
      - x.imp_ley_25413 - x.ret_sellos, 2) AS otros_descuentos
  FROM (
    SELECT
      CAST(p.num_est AS CHAR) AS nro_comercio,
      CAST(p.nroliq AS CHAR) AS nro_liq,
      DATE(p.fpres) AS fecha_presentacion,
      DATE(p.fpag) AS fecha_pago,
      p.tipoliq,
      p.moneda,
      IF(p.signo_1 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.impbruto, 0) AS bruto,
      IF(p.signo_2 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.impret, 0) AS arancel,
      IF(p.signo_7 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.retiva_d1, 0) AS iva_arancel,
      IF(p.signo_12 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.costo_cuoemi, 0) AS costo_financiero,
      IF(p.signo_13 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.retiva_cuo1, 0) AS iva_costo_financiero,
      IF(p.signo_18 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.cargo_edc_e, 0) AS cargo_ecommerce,
      IF(p.signo_19 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.iva1_edc_e, 0) AS iva_cargo_ecommerce,
      IF(p.signo_9 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.cargo_pex, 0) AS cargo_pex,
      IF(p.signo_15 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.imp_serv, 0) AS imp_serv,
      IF(p.signo_16 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.iva1_xlj, 0) AS iva1_xlj,
      IF(p.signo_17 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.iva2_xlj, 0) AS iva2_xlj,
      IF(p.signo_04_8 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.cargo_x_liq, 0) AS cargo_x_liq,
      IF(p.signo_04_9 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.iva1_cargo_x_liq, 0) AS iva_cargo_x_liq,
      IF(p.signo_5 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.retiva_esp, 0) AS ret_iva_especial,
      IF(p.signo_30 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.ret_iva, 0) AS ret_iva,
      IF(p.signo_31 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.ret_gcias, 0) AS ret_ganancias,
      IF(p.signo_32 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.ret_ingbru, 0) AS ret_iibb_1,
      p.prov_ingbru AS jurisdiccion_iibb_1,
      p.ali_ingbru AS alicuota_iibb_1,
      IF(p.signo_04_5 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.ret_ingbru2, 0) AS ret_iibb_2,
      p.ali_ingbru2 AS alicuota_iibb_2,
      IF(p.signo_04_30 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.ret_ingbru3, 0) AS ret_iibb_3,
      p.ali_ingbru3 AS alicuota_iibb_3,
      IFNULL(p.ret_ingbru4, 0) AS ret_iibb_sirtac,
      p.ali_ingbru4 AS alicuota_iibb_sirtac,
      IFNULL(p.ret_ingbru5, 0) AS ret_iibb_5,
      IFNULL(p.ret_ingbru6, 0) AS ret_iibb_6,
      IF(p.signo_6 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.percep_ba, 0) AS percep_iibb_bsas,
      IF(p.signo_04_12 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.percep_ib_agip, 0) AS percep_iibb_agip,
      IF(p.signo_04_13 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.reten_ib_agip, 0) AS ret_iibb_agip,
      IF(p.signo_04_10 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.imp_db_cr, 0) AS imp_ley_25413,
      IF(p.signo_04_29 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.ret_sellos, 0) AS ret_sellos,
      IF(p.signo_3 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * IFNULL(p.impneto, 0) AS neto,
      IFNULL(p.cf_exento_iva, 0) AS base_exenta_iva,
      IFNULL(p.cf_no_reduce_iva, 0) AS base_cf_no_reduce_iva
    FROM Pagos_Payway p
    WHERE p.fpag >= p_desde
      AND p.fpag < DATE_ADD(p_hasta, INTERVAL 1 DAY)
      AND (p_establecimientos IS NULL
           OR CHAR_LENGTH(TRIM(p_establecimientos)) = 0
           OR FIND_IN_SET(
                CONVERT(CAST(p.num_est AS CHAR) USING utf8mb4) COLLATE utf8mb4_unicode_ci,
                CONVERT(REPLACE(p_establecimientos, _utf8mb4' ' COLLATE utf8mb4_unicode_ci, _utf8mb4'' COLLATE utf8mb4_unicode_ci) USING utf8mb4) COLLATE utf8mb4_unicode_ci
              ) > 0)
  ) x
  ORDER BY x.nro_comercio, x.fecha_pago, x.nro_liq;
END
