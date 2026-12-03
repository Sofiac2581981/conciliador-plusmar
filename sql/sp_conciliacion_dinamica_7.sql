CREATE PROCEDURE `unibus_payway`.`sp_conciliacion_dinamica_7`(
  IN p_empresa VARCHAR(50),
  IN p_desde DATE,
  IN p_hasta DATE,
  IN p_tipo_fecha VARCHAR(20),
  IN p_nro_comercio VARCHAR(32),
  IN p_estado VARCHAR(32),
  IN p_tolerancia_importe DECIMAL(18, 2),
  IN p_tolerancia_dias INT,
  IN p_modo VARCHAR(20)
)
BEGIN
  /* =====================================================================
     sp_conciliacion_dinamica_7  (Lindo Software - 16/11/2026)
     SP unico para PLUSMAR y VoyenBus: sp_conciliacion_dinamica_6 mas el punto 15:
    15. Devoluciones (o ventas) de una misma orden hechas en dias distintos
        (analisis de Rodrigo, 16/11/2026): Payway agrupa sus movimientos por
        orden y tipo; antes cada boleto se comparaba solo contra la PRIMERA
        fecha de Payway y el que caia a mas de la tolerancia quedaba
        "Diferencia de fecha" mientras el otro quedaba conciliado con toda la
        diferencia. Ahora un boleto solo es "Diferencia de fecha" si su fecha
        cae fuera del rango [primera fecha de Payway - tolerancia, ultima
        fecha de Payway + tolerancia] de esa orden y tipo. Con un solo
        movimiento de Payway el resultado es identico al _6.
     sp_conciliacion_dinamica_6:
     SP unico para PLUSMAR y VoyenBus: sp_conciliacion_dinamica_5 (puntos 12 y
     13) mas el cambio del sp_conciliacion_dinamica_3 (punto 14):
    14. Boletos activos duplicados: si un ticket tiene dos boletos activos con
        el mismo numero (caso real: orden DEC-20260708145651_53601, boleto
        VAS-7486502, idBoleto 6243933 y 6437913), se toma solo el de idBoleto
        mas alto. Antes el id_conciliacion se repetia y el SP cortaba con
        error 1062. Donde no hay duplicados el resultado es identico al _5.
     sp_conciliacion_dinamica_5 = sp_conciliacion_dinamica_4 + punto 13:
    13. Rematch por operacion (pedido de Rodrigo): cuando un movimiento de
        Payway sin numero de orden (SIN_SITE) tiene varios candidatos por
        cupon + lote + terminal, y todos son boletos de LA MISMA orden y del
        mismo tipo, cuya suma da el importe de Payway (dentro de la
        tolerancia), se cruza como una sola operacion conciliada en lugar de
        quedar como "Duplicado" (Payway) y "Solo en ventas" (cada boleto).
        Si los candidatos son de ordenes distintas o la suma no da, sigue
        quedando "Duplicado" para revisar a mano, igual que antes.
     sp_conciliacion_dinamica_4 = sp_conciliacion_dinamica_2 + punto 12:
    12. Cruce de la operacion presentada con su liquidacion: primero por
        tid + codigo de operacion (como el _2); si no engancha, por
        comercio + fecha de presentacion + lote + autorizacion (6 ultimos)
        + importe + codigo de operacion, solo cuando esa clave es unica.
        Motivo: en las ventas en 3 cuotas Payway liquida con otro tid
        ("FN..."), el cruce por tid no las encontraba y quedaban como
        "Pendiente de pago" sin numero ni fecha de liquidacion aunque Payway
        las habia pagado. Verificado el 01/10/2026 (PLUSMAR): la clave nueva
        engancha 100 % de lo presentado, sin ambiguedades.
     Basado en sp_conciliacion_dinamica_2 (27/10/2026):
     Basado en sp_conciliacion_dinamica_1 + sp_conciliacion_dinamica_cruce.
     1. Tablas de trabajo TEMPORARY (sin choque entre usuarios).
     2. Cruce por orderIdgral + tipo (Venta / Devolucion): sin claves duplicadas.
     3. importe_payway y diferencia_importe: una sola vez por operacion.
     4. Pagado, importe_bruto_payway, impuestos e impneto: una sola vez por
        liquidacion (nro_liq + fecha_liquidacion).
     5. Campos de Pagos_Payway / Presentadas_Payway que venian NULL.
     6. estado_pago: Pagado / Pendiente de pago / Sin presentacion.
     7. estado_payway: Coinciden / Solo en ventas / Solo en Payway / ...
     8. Payway cruzado por tipo: sin SOLO_VENTA con datos Payway.
     9. Modo resumen completo, fecha segun p_tipo_fecha.
    10. total_impuestos incluye impret e imp_db_cr (debitos y creditos);
        dif_cierre_liq = bruto - descuentos - neto (tiene que dar 0).
    11. Importes de Pagos_Payway con su signo (liquidaciones negativas y
        conceptos a favor restan en lugar de sumar).
     Columnas extra al final del detalle: tipo_operacion, es_fila_operacion,
     es_fila_liquidacion, bucket_cobro.
     ===================================================================== */
  DECLARE v_modo VARCHAR(20);
  DECLARE v_tipo_fecha VARCHAR(20);
  DECLARE v_estado VARCHAR(32);
  DECLARE v_nro_comercio VARCHAR(32);
  DECLARE v_tol_dias INT;
  DECLARE v_tol_imp DECIMAL(18, 2);
  SET v_modo = LOWER(IFNULL(NULLIF(TRIM(p_modo), _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'detalle' COLLATE utf8mb4_unicode_ci));
  SET v_tipo_fecha = LOWER(IFNULL(NULLIF(TRIM(p_tipo_fecha), _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'venta' COLLATE utf8mb4_unicode_ci));
  SET v_estado = NULLIF(TRIM(p_estado), _utf8mb4'' COLLATE utf8mb4_unicode_ci);
  SET v_nro_comercio = NULLIF(TRIM(p_nro_comercio), _utf8mb4'' COLLATE utf8mb4_unicode_ci);
  SET v_tol_dias = IFNULL(p_tolerancia_dias, 0);
  SET v_tol_imp = IFNULL(p_tolerancia_importe, 0);
  /* ---------- 1. Cruce base (deja tmp_conciliacion_dinamica_cruce, TEMPORARY) */
  CALL sp_conciliacion_dinamica_cruce(
    p_empresa, p_desde, p_hasta, p_tipo_fecha, p_nro_comercio,
    p_tolerancia_importe, p_tolerancia_dias
  );
  /* ---------- 2. Operaciones Payway del rango, con tipo y lote */
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_pw_ops;
  CREATE TEMPORARY TABLE tmp_cd2_pw_ops (
    clave VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    tipo VARCHAR(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    id_payway BIGINT NULL,
    fecha_compra_payway DATETIME NULL,
    tarjeta_payway VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    autorizacion_payway VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    comprobante_payway VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    importe_payway DECIMAL(18,2) NOT NULL DEFAULT 0,
    fecha_estimada_pago DATE NULL,
    fecha_presentacion DATE NULL,
    nro_comercio VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    nro_cuota INT NULL,
    lote VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    tid VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    cod_operacion VARCHAR(16) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    KEY idx_cd2_pw_ops_clave (clave, tipo)
  );
  INSERT INTO tmp_cd2_pw_ops (
    clave, tipo, id_payway, fecha_compra_payway, tarjeta_payway, autorizacion_payway,
    comprobante_payway, importe_payway, fecha_estimada_pago, fecha_presentacion,
    nro_comercio, nro_cuota, lote, tid, cod_operacion
  )
  SELECT
    x.clave, x.tipo, x.id_payway, x.fecha_compra_payway, x.tarjeta_payway, x.autorizacion_payway,
    x.comprobante_payway, x.importe_payway, x.fecha_estimada_pago, x.fecha_presentacion,
    x.nro_comercio, x.nro_cuota, x.lote, x.tid, x.cod_operacion
  FROM (
    SELECT
      CASE
        WHEN NULLIF(TRIM(p.api_site_transaction_id), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NULL
          THEN CONCAT(_utf8mb4'SIN_SITE:' COLLATE utf8mb4_unicode_ci, p.tid)
        WHEN modo_loc.orderIdgral IS NOT NULL
          THEN TRIM(modo_loc.orderIdgral)
        WHEN UPPER(TRIM(p.api_site_transaction_id)) LIKE _utf8mb4'DEC-%' COLLATE utf8mb4_unicode_ci
          THEN TRIM(p.api_site_transaction_id)
        WHEN SUBSTRING_INDEX(TRIM(p.api_site_transaction_id), _utf8mb4'_' COLLATE utf8mb4_unicode_ci, -1)
             REGEXP '^[0-9]+$'
          THEN SUBSTRING_INDEX(TRIM(p.api_site_transaction_id), _utf8mb4'_' COLLATE utf8mb4_unicode_ci, 1)
        ELSE TRIM(p.api_site_transaction_id)
      END AS clave,
      IF(CAST(p.cod_operacion AS UNSIGNED) IN (6000, 1507),
         _utf8mb4'Devolucion' COLLATE utf8mb4_unicode_ci,
         _utf8mb4'Venta' COLLATE utf8mb4_unicode_ci) AS tipo,
      p.id_Presentadas AS id_payway,
      p.fecha_compra AS fecha_compra_payway,
      COALESCE(
        NULLIF(REPLACE(p.nro_tarjeta, _utf8mb4'******' COLLATE utf8mb4_unicode_ci, _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'' COLLATE utf8mb4_unicode_ci),
        NULLIF(REPLACE(p.`nro_tarjeta_/_nro_tarjeta_tokenizada`, _utf8mb4'******' COLLATE utf8mb4_unicode_ci, _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'' COLLATE utf8mb4_unicode_ci)
      ) AS tarjeta_payway,
      RIGHT(p.nro_autorizacion, 6) AS autorizacion_payway,
      p.nro_comprobante AS comprobante_payway,
      IF(CAST(p.cod_operacion AS UNSIGNED) IN (6000, 1507), p.importe * -1, p.importe) AS importe_payway,
      DATE(p.fecha_pago) AS fecha_estimada_pago,
      DATE(p.fecha_pres) AS fecha_presentacion,
      p.establecimiento AS nro_comercio,
      p.cant_cuotas AS nro_cuota,
      p.nro_lote AS lote,
      p.tid,
      p.cod_operacion
    FROM Presentadas_Payway p
    LEFT JOIN (
      SELECT
        TRIM(v2.localizador) AS localizador,
        MIN(TRIM(v2.orderIdgral)) AS orderIdgral
      FROM unibus.ventas v2
      WHERE v2.formaPago LIKE _utf8mb4'%Modo%' COLLATE utf8mb4_unicode_ci
        AND NULLIF(TRIM(v2.localizador), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL
        AND NULLIF(TRIM(v2.orderIdgral), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL
      GROUP BY TRIM(v2.localizador)
    ) modo_loc
      ON modo_loc.localizador = CASE
        WHEN SUBSTRING_INDEX(TRIM(p.api_site_transaction_id), _utf8mb4'_' COLLATE utf8mb4_unicode_ci, -1)
             REGEXP '^[0-9]+$'
          THEN SUBSTRING_INDEX(TRIM(p.api_site_transaction_id), _utf8mb4'_' COLLATE utf8mb4_unicode_ci, 1)
        ELSE TRIM(p.api_site_transaction_id)
      END
  ) x
  WHERE EXISTS (
    SELECT 1 FROM tmp_conciliacion_dinamica_cruce c
    WHERE c.orderIdgral = x.clave
  );
  /* ---------- 2b. (v4) Liquidaciones candidatas por clave alternativa (comercio + fecha de
     presentacion + lote + autorizacion + importe + codigo de operacion), para las operaciones cuyo tid
     no coincide con el de Liquidadas_Payway (p. ej. ventas en 3 cuotas con tid "FN..."). */
  SELECT MIN(fecha_presentacion), MAX(fecha_presentacion) INTO @cd4_pres_min, @cd4_pres_max FROM tmp_cd2_pw_ops;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd4_comercios;
  CREATE TEMPORARY TABLE tmp_cd4_comercios (
    num_est BIGINT NOT NULL,
    PRIMARY KEY (num_est)
  );
  INSERT IGNORE INTO tmp_cd4_comercios (num_est)
  SELECT DISTINCT CAST(nro_comercio AS UNSIGNED) FROM tmp_cd2_pw_ops WHERE nro_comercio IS NOT NULL;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd4_liq_k;
  CREATE TEMPORARY TABLE tmp_cd4_liq_k (
    num_est VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    fpres_d DATE NOT NULL,
    lote_n BIGINT NOT NULL,
    aut6 VARCHAR(16) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    importe DECIMAL(18,2) NOT NULL,
    co BIGINT NOT NULL,
    id_liq INT NOT NULL,
    cant INT NOT NULL,
    KEY idx_cd4_liq_k (num_est, fpres_d, lote_n, aut6, importe, co)
  );
  INSERT INTO tmp_cd4_liq_k (num_est, fpres_d, lote_n, aut6, importe, co, id_liq, cant)
  SELECT
    CONVERT(CAST(l.num_est AS CHAR) USING utf8mb4) COLLATE utf8mb4_unicode_ci,
    DATE(l.fpres),
    CAST(l.lote AS UNSIGNED),
    CONVERT(RIGHT(l.num_aut, 6) USING utf8mb4) COLLATE utf8mb4_unicode_ci,
    l.importe,
    CAST(l.cod_op AS UNSIGNED),
    MIN(l.id_Liquidadas),
    COUNT(*)
  FROM Liquidadas_Payway l
  INNER JOIN tmp_cd4_comercios c
    ON c.num_est = l.num_est
  WHERE @cd4_pres_min IS NOT NULL
    AND l.fpres >= @cd4_pres_min
    AND l.fpres < DATE_ADD(@cd4_pres_max, INTERVAL 1 DAY)
    AND l.num_aut IS NOT NULL
    AND l.lote IS NOT NULL
    AND l.importe IS NOT NULL
  GROUP BY 1, 2, 3, 4, 5, 6;
  /* ---------- 3. Payway agrupado por orden + tipo, con liquidacion e impuestos */
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_pw;
  CREATE TEMPORARY TABLE tmp_cd2_pw (
    clave VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    tipo VARCHAR(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    id_payway BIGINT NULL,
    fecha_compra_payway DATETIME NULL,
    fecha_compra_payway_max DATETIME NULL,
    tarjeta_payway VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    autorizacion_payway VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    comprobante_payway VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    importe_payway DECIMAL(18,2) NOT NULL DEFAULT 0,
    fecha_estimada_pago DATE NULL,
    fecha_de_pago DATE NULL,
    fecha_presentacion DATE NULL,
    fecha_liquidacion DATE NULL,
    nro_comercio VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    nro_liq VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    nro_cuota INT NULL,
    lote VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    Pagado DECIMAL(18,2) NULL,
    importe_bruto_payway DECIMAL(18,2) NULL,
    costo_cuoemi DECIMAL(18,2) NULL,
    retiva_cuo1 DECIMAL(18,2) NULL,
    retiva_cuo2 DECIMAL(18,2) NULL,
    imp_serv DECIMAL(18,2) NULL,
    iva1_xlj DECIMAL(18,2) NULL,
    iva2_xlj DECIMAL(18,2) NULL,
    cargo_pex DECIMAL(18,2) NULL,
    retiva_pex1 DECIMAL(18,2) NULL,
    retiva_pex2 DECIMAL(18,2) NULL,
    retiva_d1 DECIMAL(18,2) NULL,
    retiva_d2 DECIMAL(18,2) NULL,
    retiva_esp DECIMAL(18,2) NULL,
    ret_ingbru DECIMAL(18,2) NULL,
    ret_ingbru2 DECIMAL(18,2) NULL,
    ret_ingbru3 DECIMAL(18,2) NULL,
    ret_ingbru4 DECIMAL(18,2) NULL,
    ret_ingbru5 DECIMAL(18,2) NULL,
    ret_ingbru6 DECIMAL(18,2) NULL,
    ali_ingbru DECIMAL(18,4) NULL,
    ali_ingbru2 DECIMAL(18,4) NULL,
    ali_ingbru3 DECIMAL(18,4) NULL,
    ali_ingbru4 DECIMAL(18,4) NULL,
    ali_ingbru5 DECIMAL(18,4) NULL,
    ali_ingbru6 DECIMAL(18,4) NULL,
    percep_ba DECIMAL(18,2) NULL,
    cf_exento_iva DECIMAL(18,2) NULL,
    impret DECIMAL(18,2) NULL,
    impneto DECIMAL(18,2) NULL,
    imp_db_cr DECIMAL(18,2) NULL,
    cant_candidatos INT NOT NULL DEFAULT 0,
    PRIMARY KEY (clave, tipo)
  );
  INSERT INTO tmp_cd2_pw (
    clave, tipo, id_payway, fecha_compra_payway, fecha_compra_payway_max, tarjeta_payway, autorizacion_payway,
    comprobante_payway, importe_payway, fecha_estimada_pago, fecha_de_pago,
    fecha_presentacion, fecha_liquidacion, nro_comercio, nro_liq, nro_cuota, lote,
    Pagado, importe_bruto_payway,
    costo_cuoemi, retiva_cuo1, retiva_cuo2, imp_serv, iva1_xlj, iva2_xlj,
    cargo_pex, retiva_pex1, retiva_pex2, retiva_d1, retiva_d2, retiva_esp,
    ret_ingbru, ret_ingbru2, ret_ingbru3, ret_ingbru4, ret_ingbru5, ret_ingbru6,
    ali_ingbru, ali_ingbru2, ali_ingbru3, ali_ingbru4, ali_ingbru5, ali_ingbru6,
    percep_ba, cf_exento_iva, impret, impneto, imp_db_cr, cant_candidatos
  )
  SELECT
    o.clave,
    o.tipo,
    MIN(o.id_payway),
    MIN(o.fecha_compra_payway),
    MAX(o.fecha_compra_payway),
    MAX(o.tarjeta_payway),
    MAX(o.autorizacion_payway),
    MAX(o.comprobante_payway),
    SUM(o.importe_payway),
    MIN(o.fecha_estimada_pago),
    MIN(DATE(COALESCE(l1.fpag, l2.fpag))),
    MIN(o.fecha_presentacion),
    MIN(DATE(COALESCE(l1.fpres, l2.fpres))),
    MAX(o.nro_comercio),
    MAX(CAST(COALESCE(l1.nro_liq, l2.nro_liq) AS CHAR)),
    MAX(o.nro_cuota),
    MAX(o.lote),
    MAX(IF(pa.impbruto IS NULL, NULL, IF(pa.signo_1 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, pa.impbruto * -1, pa.impbruto))),
    MAX(pa.impbruto),
    MAX(IF(pa.signo_12 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.costo_cuoemi),
    MAX(IF(pa.signo_13 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.retiva_cuo1),
    MAX(IF(pa.signo_14 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.retiva_cuo2),
    MAX(IF(pa.signo_15 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.imp_serv),
    MAX(IF(pa.signo_16 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.iva1_xlj),
    MAX(IF(pa.signo_17 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.iva2_xlj),
    MAX(IF(pa.signo_9 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.cargo_pex),
    MAX(IF(pa.signo_10 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.retiva_pex1),
    MAX(IF(pa.signo_11 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.retiva_pex2),
    MAX(IF(pa.signo_7 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.retiva_d1),
    MAX(IF(pa.signo_8 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.retiva_d2),
    MAX(IF(pa.signo_5 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.retiva_esp),
    MAX(IF(pa.signo_32 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.ret_ingbru),
    MAX(IF(pa.signo_04_5 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.ret_ingbru2),
    MAX(IF(pa.signo_04_30 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.ret_ingbru3),
    MAX(pa.ret_ingbru4),
    MAX(pa.ret_ingbru5),
    MAX(pa.ret_ingbru6),
    MAX(pa.ali_ingbru),
    MAX(pa.ali_ingbru2),
    MAX(pa.ali_ingbru3),
    MAX(pa.ali_ingbru4),
    MAX(pa.ali_ingbru5),
    MAX(pa.ali_ingbru6),
    MAX(IF(pa.signo_6 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.percep_ba),
    MAX(pa.cf_exento_iva),
    MAX(IF(pa.signo_2 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.impret),
    MAX(IF(pa.signo_3 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.impneto),
    MAX(IF(pa.signo_04_10 = _utf8mb4'-' COLLATE utf8mb4_unicode_ci, -1, 1) * pa.imp_db_cr),
    COUNT(*)
  FROM tmp_cd2_pw_ops o
  LEFT JOIN Liquidadas_Payway l1
    ON l1.tid = o.tid
   AND CAST(o.cod_operacion AS UNSIGNED) = l1.cod_op
  LEFT JOIN tmp_cd4_liq_k k
    ON l1.id_Liquidadas IS NULL
   AND k.cant = 1
   AND k.num_est = o.nro_comercio
   AND k.fpres_d = o.fecha_presentacion
   AND k.lote_n = CAST(o.lote AS UNSIGNED)
   AND k.aut6 = o.autorizacion_payway
   AND k.importe = ABS(o.importe_payway)
   AND k.co = CAST(o.cod_operacion AS UNSIGNED)
  LEFT JOIN Liquidadas_Payway l2
    ON l2.id_Liquidadas = k.id_liq
  LEFT JOIN Pagos_Payway pa
    ON pa.nroliq = COALESCE(l1.nro_liq, l2.nro_liq)
   AND pa.fpres = COALESCE(l1.fpres, l2.fpres)
  GROUP BY o.clave, o.tipo;
  /* ---------- 4. Detalle de trabajo (TEMPORARY) */
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_det;
  CREATE TEMPORARY TABLE tmp_cd2_det (
    id_conciliacion VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    tipo_operacion VARCHAR(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    empresa VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    nro_comercio VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    id BIGINT NULL,
    fechaVenta DATETIME NULL,
    estadoTicket VARCHAR(40) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    comercio VARCHAR(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    formaPago VARCHAR(80) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    NroTarj VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    autTarj VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    cuponTarj VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    orderIdgral VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    localizador VARCHAR(80) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    detallePago VARCHAR(80) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    importeCobrado DECIMAL(18,2) NULL,
    importeOrig DECIMAL(18,2) NULL,
    importeDescuento DECIMAL(18,2) NULL,
    importeServiceCharge DECIMAL(18,2) NULL,
    importeRecargo DECIMAL(18,2) NULL,
    Origen VARCHAR(120) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    Destino VARCHAR(120) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    cuotas INT NULL,
    mailTitular VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    Boletos VARCHAR(40) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    tidVenta VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    id_payway BIGINT NULL,
    fecha_compra_payway DATETIME NULL,
    tarjeta_payway VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    autorizacion_payway VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    comprobante_payway VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    importe_payway DECIMAL(18,2) NULL,
    fecha_estimada_pago DATE NULL,
    fecha_de_pago DATE NULL,
    estado_pago VARCHAR(40) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    Pagado DECIMAL(18,2) NULL,
    nro_liq VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    lote VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    costo_cuoemi DECIMAL(18,2) NULL,
    retiva_cuo1 DECIMAL(18,2) NULL,
    retiva_cuo2 DECIMAL(18,2) NULL,
    imp_serv DECIMAL(18,2) NULL,
    iva1_xlj DECIMAL(18,2) NULL,
    iva2_xlj DECIMAL(18,2) NULL,
    cargo_pex DECIMAL(18,2) NULL,
    retiva_pex1 DECIMAL(18,2) NULL,
    retiva_pex2 DECIMAL(18,2) NULL,
    retiva_d1 DECIMAL(18,2) NULL,
    retiva_d2 DECIMAL(18,2) NULL,
    retiva_esp DECIMAL(18,2) NULL,
    ret_ingbru DECIMAL(18,2) NULL,
    ret_ingbru2 DECIMAL(18,2) NULL,
    ret_ingbru3 DECIMAL(18,2) NULL,
    ret_ingbru4 DECIMAL(18,2) NULL,
    ret_ingbru5 DECIMAL(18,2) NULL,
    ret_ingbru6 DECIMAL(18,2) NULL,
    ali_ingbru DECIMAL(18,4) NULL,
    ali_ingbru2 DECIMAL(18,4) NULL,
    ali_ingbru3 DECIMAL(18,4) NULL,
    ali_ingbru4 DECIMAL(18,4) NULL,
    ali_ingbru5 DECIMAL(18,4) NULL,
    ali_ingbru6 DECIMAL(18,4) NULL,
    percep_ba DECIMAL(18,2) NULL,
    cf_exento_iva DECIMAL(18,2) NULL,
    impret DECIMAL(18,2) NULL,
    impneto DECIMAL(18,2) NULL,
    imp_db_cr DECIMAL(18,2) NULL,
    tarjeta_bin VARCHAR(8) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    tarjeta_ult4 VARCHAR(4) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    tarjeta_marca VARCHAR(40) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    estado_conciliacion VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    regla_match VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    cant_candidatos INT NULL,
    diferencia_importe DECIMAL(18,2) NULL,
    diferencia_dias INT NULL,
    dias_cobro INT NULL,
    fecha_presentacion DATE NULL,
    fecha_liquidacion DATE NULL,
    importe_bruto_payway DECIMAL(18,2) NULL,
    arancel DECIMAL(18,2) NULL,
    iva_arancel DECIMAL(18,2) NULL,
    nro_cuota INT NULL,
    plan_cuotas VARCHAR(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    moneda VARCHAR(8) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    motivo_contracargo VARCHAR(80) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    fecha_contracargo DATE NULL,
    importe_acreditado DECIMAL(18,2) NULL,
    fecha_acreditacion DATE NULL,
    fecha_proceso DATETIME NULL,
    origen_payway VARCHAR(40) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci,
    PRIMARY KEY (id_conciliacion)
  );
  /* 4.1 Lado venta, venta y devolucion por separado */
  INSERT INTO tmp_cd2_det (
    id_conciliacion, tipo_operacion, empresa, nro_comercio, id, fechaVenta, estadoTicket,
    comercio, formaPago, NroTarj, autTarj, cuponTarj, orderIdgral, localizador, detallePago,
    importeCobrado, importeOrig, importeDescuento, importeServiceCharge, importeRecargo,
    Origen, Destino, cuotas, mailTitular, Boletos, tidVenta,
    id_payway, fecha_compra_payway, tarjeta_payway, autorizacion_payway, comprobante_payway,
    importe_payway, fecha_estimada_pago, fecha_de_pago, estado_pago, Pagado, nro_liq, lote,
    costo_cuoemi, retiva_cuo1, retiva_cuo2, imp_serv, iva1_xlj, iva2_xlj,
    cargo_pex, retiva_pex1, retiva_pex2, retiva_d1, retiva_d2, retiva_esp,
    ret_ingbru, ret_ingbru2, ret_ingbru3, ret_ingbru4, ret_ingbru5, ret_ingbru6,
    ali_ingbru, ali_ingbru2, ali_ingbru3, ali_ingbru4, ali_ingbru5, ali_ingbru6,
    percep_ba, cf_exento_iva, impret, impneto, imp_db_cr,
    tarjeta_bin, tarjeta_ult4, tarjeta_marca,
    estado_conciliacion, regla_match, cant_candidatos,
    diferencia_importe, diferencia_dias, dias_cobro,
    fecha_presentacion, fecha_liquidacion, importe_bruto_payway, nro_cuota,
    fecha_proceso, origen_payway
  )
  SELECT
    MD5(CONCAT_WS(
      _utf8mb4'#' COLLATE utf8mb4_unicode_ci,
      c.orderIdgral,
      c.tipo,
      IFNULL(v.idVenta, 0),
      IFNULL(v.idTicket, 0),
      IFNULL(b.boleto, _utf8mb4'0' COLLATE utf8mb4_unicode_ci),
      IFNULL(pw.id_payway, 0)
    )),
    c.tipo,
    c.empresa,
    pw.nro_comercio,
    v.idVenta,
    v.fechaVenta,
    v.estadoTicket,
    COALESCE(v.comercio, c.comercio),
    v.formaPago,
    CASE
      WHEN NULLIF(REGEXP_REPLACE(IFNULL(v.NroTarj, _utf8mb4'' COLLATE utf8mb4_unicode_ci), '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NULL
        THEN NULL
      ELSE CONCAT(
        LEFT(REGEXP_REPLACE(v.NroTarj, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 6),
        _utf8mb4'****' COLLATE utf8mb4_unicode_ci,
        RIGHT(REGEXP_REPLACE(v.NroTarj, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 4)
      )
    END,
    v.autTarj,
    TRIM(LEADING _utf8mb4'0' COLLATE utf8mb4_unicode_ci FROM v.cuponTarj),
    c.orderIdgral,
    v.localizador,
    v.detallePago,
    b.importeCobrado,
    b.importeOrig,
    b.importeDescuento,
    b.importeServiceCharge,
    b.importeRecargoTc,
    b.denOrigen,
    b.denDestino,
    pw.nro_cuota,
    t.mailTitular,
    b.boleto,
    v.tid,
    pw.id_payway,
    pw.fecha_compra_payway,
    CASE
      WHEN NULLIF(REGEXP_REPLACE(IFNULL(pw.tarjeta_payway, _utf8mb4'' COLLATE utf8mb4_unicode_ci), '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NULL
        THEN NULL
      ELSE CONCAT(
        LEFT(REGEXP_REPLACE(pw.tarjeta_payway, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 6),
        _utf8mb4'****' COLLATE utf8mb4_unicode_ci,
        RIGHT(REGEXP_REPLACE(pw.tarjeta_payway, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 4)
      )
    END,
    pw.autorizacion_payway,
    pw.comprobante_payway,
    pw.importe_payway,
    pw.fecha_estimada_pago,
    pw.fecha_de_pago,
    CASE
      WHEN pw.id_payway IS NULL
        THEN _utf8mb4 X'53696E2070726573656E74616369C3B36E' COLLATE utf8mb4_unicode_ci
      WHEN pw.fecha_de_pago IS NOT NULL OR pw.Pagado IS NOT NULL
        THEN _utf8mb4'Pagado' COLLATE utf8mb4_unicode_ci
      ELSE _utf8mb4'Pendiente de pago' COLLATE utf8mb4_unicode_ci
    END,
    pw.Pagado,
    pw.nro_liq,
    pw.lote,
    pw.costo_cuoemi, pw.retiva_cuo1, pw.retiva_cuo2, pw.imp_serv, pw.iva1_xlj, pw.iva2_xlj,
    pw.cargo_pex, pw.retiva_pex1, pw.retiva_pex2, pw.retiva_d1, pw.retiva_d2, pw.retiva_esp,
    pw.ret_ingbru, pw.ret_ingbru2, pw.ret_ingbru3, pw.ret_ingbru4, pw.ret_ingbru5, pw.ret_ingbru6,
    pw.ali_ingbru, pw.ali_ingbru2, pw.ali_ingbru3, pw.ali_ingbru4, pw.ali_ingbru5, pw.ali_ingbru6,
    pw.percep_ba, pw.cf_exento_iva, pw.impret, pw.impneto, pw.imp_db_cr,
    LEFT(REGEXP_REPLACE(IFNULL(v.NroTarj, pw.tarjeta_payway), '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 6),
    RIGHT(REGEXP_REPLACE(IFNULL(v.NroTarj, pw.tarjeta_payway), '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 4),
    v.detallePago,
    CASE
      WHEN v.fechaVenta IS NOT NULL
       AND pw.fecha_compra_payway IS NOT NULL
       AND v_tol_dias > 0
       AND (DATEDIFF(pw.fecha_compra_payway, v.fechaVenta) > v_tol_dias
            OR DATEDIFF(v.fechaVenta, IFNULL(pw.fecha_compra_payway_max, pw.fecha_compra_payway)) > v_tol_dias)
       AND c.estado = _utf8mb4'OK' COLLATE utf8mb4_unicode_ci
        THEN _utf8mb4'DIF_FECHA' COLLATE utf8mb4_unicode_ci
      WHEN c.estado = _utf8mb4'OK' COLLATE utf8mb4_unicode_ci
        THEN _utf8mb4'CONCILIA' COLLATE utf8mb4_unicode_ci
      WHEN c.estado = _utf8mb4'DIF' COLLATE utf8mb4_unicode_ci
        THEN _utf8mb4'DIF_IMPORTE' COLLATE utf8mb4_unicode_ci
      ELSE c.estado
    END,
    c.regla_match,
    IFNULL(pw.cant_candidatos, 0),
    c.diferencia,
    IF(v.fechaVenta IS NULL OR pw.fecha_compra_payway IS NULL, NULL, DATEDIFF(pw.fecha_compra_payway, v.fechaVenta)),
    IF(v.fechaVenta IS NULL OR pw.fecha_de_pago IS NULL, NULL, DATEDIFF(pw.fecha_de_pago, v.fechaVenta)),
    pw.fecha_presentacion,
    pw.fecha_liquidacion,
    pw.importe_bruto_payway,
    pw.nro_cuota,
    NOW(),
    _utf8mb4'Presentadas_Payway' COLLATE utf8mb4_unicode_ci
  FROM tmp_conciliacion_dinamica_cruce c
  INNER JOIN unibus.ventas v
    ON TRIM(v.orderIdgral) = c.orderIdgral
   AND (
        (c.tipo = _utf8mb4'Venta' COLLATE utf8mb4_unicode_ci AND v.importeTarj > 0)
     OR (c.tipo = _utf8mb4'Devolucion' COLLATE utf8mb4_unicode_ci AND v.importeTarj < 0)
   )
  LEFT JOIN unibus.boletos b
    ON b.idTicket = v.idTicket
   AND b.isActiva = TRUE
   AND NOT EXISTS (
     SELECT 1
     FROM unibus.boletos b2
     WHERE b2.idTicket = b.idTicket
       AND b2.isActiva = TRUE
       AND b2.boleto <=> b.boleto
       AND b2.idBoleto > b.idBoleto
   )
  LEFT JOIN unibus.titulares t
    ON t.idTitular = v.idTitular
  LEFT JOIN tmp_cd2_pw pw
    ON pw.clave = c.orderIdgral
   AND pw.tipo = c.tipo
  WHERE c.estado NOT IN (
    _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci,
    _utf8mb4'autoconciliado_Payway' COLLATE utf8mb4_unicode_ci
  );
  /* 4.2 Solo Payway (incluye autoconciliado_Payway, que en la _1 se perdia) */
  INSERT INTO tmp_cd2_det (
    id_conciliacion, tipo_operacion, empresa, nro_comercio, comercio, orderIdgral, cuotas,
    id_payway, fecha_compra_payway, tarjeta_payway, autorizacion_payway, comprobante_payway,
    importe_payway, fecha_estimada_pago, fecha_de_pago, estado_pago, Pagado, nro_liq, lote,
    costo_cuoemi, retiva_cuo1, retiva_cuo2, imp_serv, iva1_xlj, iva2_xlj,
    cargo_pex, retiva_pex1, retiva_pex2, retiva_d1, retiva_d2, retiva_esp,
    ret_ingbru, ret_ingbru2, ret_ingbru3, ret_ingbru4, ret_ingbru5, ret_ingbru6,
    ali_ingbru, ali_ingbru2, ali_ingbru3, ali_ingbru4, ali_ingbru5, ali_ingbru6,
    percep_ba, cf_exento_iva, impret, impneto, imp_db_cr,
    tarjeta_bin, tarjeta_ult4,
    estado_conciliacion, regla_match, cant_candidatos, diferencia_importe,
    fecha_presentacion, fecha_liquidacion, importe_bruto_payway, nro_cuota,
    fecha_proceso, origen_payway
  )
  SELECT
    MD5(CONCAT_WS(
      _utf8mb4'#' COLLATE utf8mb4_unicode_ci,
      c.orderIdgral,
      c.tipo,
      _utf8mb4'P' COLLATE utf8mb4_unicode_ci,
      IFNULL(pw.id_payway, 0)
    )),
    c.tipo,
    c.empresa,
    pw.nro_comercio,
    c.comercio,
    c.orderIdgral,
    pw.nro_cuota,
    pw.id_payway,
    pw.fecha_compra_payway,
    CASE
      WHEN NULLIF(REGEXP_REPLACE(IFNULL(pw.tarjeta_payway, _utf8mb4'' COLLATE utf8mb4_unicode_ci), '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NULL
        THEN NULL
      ELSE CONCAT(
        LEFT(REGEXP_REPLACE(pw.tarjeta_payway, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 6),
        _utf8mb4'****' COLLATE utf8mb4_unicode_ci,
        RIGHT(REGEXP_REPLACE(pw.tarjeta_payway, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 4)
      )
    END,
    pw.autorizacion_payway,
    pw.comprobante_payway,
    pw.importe_payway,
    pw.fecha_estimada_pago,
    pw.fecha_de_pago,
    CASE
      WHEN pw.fecha_de_pago IS NOT NULL OR pw.Pagado IS NOT NULL
        THEN _utf8mb4'Pagado' COLLATE utf8mb4_unicode_ci
      ELSE _utf8mb4'Pendiente de pago' COLLATE utf8mb4_unicode_ci
    END,
    pw.Pagado,
    pw.nro_liq,
    pw.lote,
    pw.costo_cuoemi, pw.retiva_cuo1, pw.retiva_cuo2, pw.imp_serv, pw.iva1_xlj, pw.iva2_xlj,
    pw.cargo_pex, pw.retiva_pex1, pw.retiva_pex2, pw.retiva_d1, pw.retiva_d2, pw.retiva_esp,
    pw.ret_ingbru, pw.ret_ingbru2, pw.ret_ingbru3, pw.ret_ingbru4, pw.ret_ingbru5, pw.ret_ingbru6,
    pw.ali_ingbru, pw.ali_ingbru2, pw.ali_ingbru3, pw.ali_ingbru4, pw.ali_ingbru5, pw.ali_ingbru6,
    pw.percep_ba, pw.cf_exento_iva, pw.impret, pw.impneto, pw.imp_db_cr,
    LEFT(REGEXP_REPLACE(pw.tarjeta_payway, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 6),
    RIGHT(REGEXP_REPLACE(pw.tarjeta_payway, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 4),
    c.estado,
    c.regla_match,
    IFNULL(pw.cant_candidatos, 0),
    c.diferencia,
    pw.fecha_presentacion,
    pw.fecha_liquidacion,
    pw.importe_bruto_payway,
    pw.nro_cuota,
    NOW(),
    _utf8mb4'Presentadas_Payway' COLLATE utf8mb4_unicode_ci
  FROM tmp_conciliacion_dinamica_cruce c
  LEFT JOIN tmp_cd2_pw pw
    ON pw.clave = c.orderIdgral
   AND pw.tipo = c.tipo
  WHERE c.estado IN (
    _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci,
    _utf8mb4'autoconciliado_Payway' COLLATE utf8mb4_unicode_ci
  );
  /* 4.3 SOLO_VENTA que si tienen Payway con otro codigo de operacion (el cruce solo cuenta 0005/6000):
         se comparan los totales de la orden contra Payway y se reclasifican */
  UPDATE tmp_cd2_det d
  INNER JOIN (
    SELECT orderIdgral, tipo_operacion,
           SUM(IFNULL(importeCobrado, 0)) AS total_venta,
           MAX(importe_payway) AS total_payway
    FROM tmp_cd2_det
    WHERE estado_conciliacion = _utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci
      AND id_payway IS NOT NULL
    GROUP BY orderIdgral, tipo_operacion
  ) t ON t.orderIdgral = d.orderIdgral AND t.tipo_operacion = d.tipo_operacion
  SET d.estado_conciliacion = IF(ABS(t.total_venta - t.total_payway) <= v_tol_imp,
                                 _utf8mb4'CONCILIA' COLLATE utf8mb4_unicode_ci,
                                 _utf8mb4'DIF_IMPORTE' COLLATE utf8mb4_unicode_ci),
      d.regla_match = _utf8mb4'ORDER_IDGRAL_COD' COLLATE utf8mb4_unicode_ci,
      d.diferencia_importe = t.total_venta - t.total_payway
  WHERE d.estado_conciliacion = _utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci
    AND d.id_payway IS NOT NULL;
  /* ---------- 5. Rematch de sobrantes (misma logica de la _1) */
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_used;
  CREATE TEMPORARY TABLE tmp_cd2_used (
    id_conciliacion VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    PRIMARY KEY (id_conciliacion)
  );
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_ok;
  CREATE TEMPORARY TABLE tmp_cd2_ok (
    id_v VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    id_p VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    regla VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    cand INT NOT NULL,
    PRIMARY KEY (id_v)
  );
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_cand;
  CREATE TEMPORARY TABLE tmp_cd2_cand (
    id_v VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    id_p VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    KEY idx_cd2_cand_v (id_v),
    KEY idx_cd2_cand_p (id_p)
  );
  /* (v5) Grupos: un movimiento de Payway contra todos los boletos de una misma orden */
  DROP TEMPORARY TABLE IF EXISTS tmp_cd5_grp;
  CREATE TEMPORARY TABLE tmp_cd5_grp (
    id_p VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    total_venta DECIMAL(18,2) NOT NULL,
    regla VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    PRIMARY KEY (id_p)
  );
  DROP TEMPORARY TABLE IF EXISTS tmp_cd5_grp_v;
  CREATE TEMPORARY TABLE tmp_cd5_grp_v (
    id_v VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    id_p VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    PRIMARY KEY (id_v),
    KEY idx_cd5_grp_v_p (id_p)
  );
  /* 5.1 AUT_TARJ_IMP: autorizacion + ultimos 4 + importe */
  INSERT INTO tmp_cd2_cand (id_v, id_p)
  SELECT v.id_conciliacion, p.id_conciliacion
  FROM tmp_cd2_det v
  INNER JOIN tmp_cd2_det p
    ON TRIM(LEADING _utf8mb4'0' COLLATE utf8mb4_unicode_ci FROM UPPER(TRIM(v.autTarj)))
     = TRIM(LEADING _utf8mb4'0' COLLATE utf8mb4_unicode_ci FROM UPPER(TRIM(p.autorizacion_payway)))
   AND v.tarjeta_ult4 = p.tarjeta_ult4
   AND ABS(ABS(IFNULL(v.importeCobrado, 0)) - ABS(IFNULL(p.importe_payway, 0))) <= v_tol_imp
  WHERE v.estado_conciliacion = _utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci
    AND p.estado_conciliacion = _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci
    AND NULLIF(TRIM(v.autTarj), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL
    AND NULLIF(TRIM(p.autorizacion_payway), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL
    AND NULLIF(TRIM(v.tarjeta_ult4), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL
    AND NULLIF(TRIM(p.tarjeta_ult4), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL;
  INSERT INTO tmp_cd2_ok (id_v, id_p, regla, cand)
  SELECT c.id_v, c.id_p, _utf8mb4'AUT_TARJ_IMP' COLLATE utf8mb4_unicode_ci, 1
  FROM tmp_cd2_cand c
  INNER JOIN (SELECT id_v, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_v) cv ON cv.id_v = c.id_v AND cv.n = 1
  INNER JOIN (SELECT id_p, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_p) cp ON cp.id_p = c.id_p AND cp.n = 1;
  UPDATE tmp_cd2_det d
  INNER JOIN (
    SELECT id_v AS id_x, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_v
    UNION
    SELECT id_p, COUNT(*) FROM tmp_cd2_cand GROUP BY id_p
  ) x ON x.id_x = d.id_conciliacion
  LEFT JOIN tmp_cd2_ok ok ON ok.id_v = d.id_conciliacion OR ok.id_p = d.id_conciliacion
  SET d.estado_conciliacion = _utf8mb4'DUPLICADO' COLLATE utf8mb4_unicode_ci,
      d.regla_match = _utf8mb4'AUT_TARJ_IMP' COLLATE utf8mb4_unicode_ci,
      d.cant_candidatos = x.n
  WHERE ok.id_v IS NULL
    AND x.n > 1
    AND d.estado_conciliacion IN (_utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci, _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci);
  INSERT IGNORE INTO tmp_cd2_used (id_conciliacion)
  SELECT id_v FROM tmp_cd2_ok
  UNION SELECT id_p FROM tmp_cd2_ok
  UNION SELECT id_conciliacion FROM tmp_cd2_det WHERE estado_conciliacion = _utf8mb4'DUPLICADO' COLLATE utf8mb4_unicode_ci;
  /* 5.2 CUPON_LOTE_TERM: cupon + lote (si hay) + terminal */
  TRUNCATE TABLE tmp_cd2_cand;
  INSERT INTO tmp_cd2_cand (id_v, id_p)
  SELECT v.id_conciliacion, p.id_conciliacion
  FROM tmp_cd2_det v
  INNER JOIN tmp_cd2_det p
    ON TRIM(LEADING _utf8mb4'0' COLLATE utf8mb4_unicode_ci FROM TRIM(v.cuponTarj))
     = TRIM(LEADING _utf8mb4'0' COLLATE utf8mb4_unicode_ci FROM TRIM(p.comprobante_payway))
   AND (
     NULLIF(TRIM(v.lote), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NULL
     OR NULLIF(TRIM(p.lote), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NULL
     OR TRIM(v.lote) = TRIM(p.lote)
   )
  INNER JOIN Presentadas_Payway pp
    ON pp.id_Presentadas = p.id_payway
   AND TRIM(v.tidVenta) = TRIM(pp.tid)
  LEFT JOIN tmp_cd2_used uv ON uv.id_conciliacion = v.id_conciliacion
  LEFT JOIN tmp_cd2_used up ON up.id_conciliacion = p.id_conciliacion
  WHERE v.estado_conciliacion = _utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci
    AND p.estado_conciliacion = _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci
    AND uv.id_conciliacion IS NULL
    AND up.id_conciliacion IS NULL
    AND NULLIF(TRIM(v.cuponTarj), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL
    AND NULLIF(TRIM(p.comprobante_payway), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL
    AND NULLIF(TRIM(v.tidVenta), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL
    AND NULLIF(TRIM(pp.tid), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NOT NULL;
  INSERT INTO tmp_cd2_ok (id_v, id_p, regla, cand)
  SELECT c.id_v, c.id_p, _utf8mb4'CUPON_LOTE_TERM' COLLATE utf8mb4_unicode_ci, 1
  FROM tmp_cd2_cand c
  INNER JOIN (SELECT id_v, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_v) cv ON cv.id_v = c.id_v AND cv.n = 1
  INNER JOIN (SELECT id_p, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_p) cp ON cp.id_p = c.id_p AND cp.n = 1;
  /* (v5) Un movimiento de Payway con varios candidatos que son todos boletos de la misma orden y tipo,
     cada boleto con ese unico candidato, y cuya suma da el importe de Payway: es una sola operacion */
  INSERT INTO tmp_cd5_grp (id_p, total_venta, regla)
  SELECT c.id_p, SUM(IFNULL(v.importeCobrado, 0)), _utf8mb4'CUPON_LOTE_TERM' COLLATE utf8mb4_unicode_ci
  FROM tmp_cd2_cand c
  INNER JOIN tmp_cd2_det v ON v.id_conciliacion = c.id_v
  INNER JOIN tmp_cd2_det p ON p.id_conciliacion = c.id_p
  INNER JOIN (SELECT id_v, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_v) cv ON cv.id_v = c.id_v
  GROUP BY c.id_p
  HAVING COUNT(*) > 1
     AND COUNT(DISTINCT v.orderIdgral) = 1
     AND COUNT(DISTINCT v.tipo_operacion) = 1
     AND MIN(v.tipo_operacion) = MIN(p.tipo_operacion)
     AND MAX(cv.n) = 1
     AND ABS(SUM(IFNULL(v.importeCobrado, 0)) - MIN(IFNULL(p.importe_payway, 0))) <= v_tol_imp;
  INSERT INTO tmp_cd5_grp_v (id_v, id_p)
  SELECT c.id_v, c.id_p
  FROM tmp_cd2_cand c
  INNER JOIN tmp_cd5_grp g ON g.id_p = c.id_p;
  UPDATE tmp_cd2_det d
  INNER JOIN (
    SELECT id_v AS id_x, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_v
    UNION
    SELECT id_p, COUNT(*) FROM tmp_cd2_cand GROUP BY id_p
  ) x ON x.id_x = d.id_conciliacion
  LEFT JOIN tmp_cd2_ok ok ON ok.id_v = d.id_conciliacion OR ok.id_p = d.id_conciliacion
  LEFT JOIN tmp_cd5_grp g ON g.id_p = d.id_conciliacion
  SET d.estado_conciliacion = _utf8mb4'DUPLICADO' COLLATE utf8mb4_unicode_ci,
      d.regla_match = _utf8mb4'CUPON_LOTE_TERM' COLLATE utf8mb4_unicode_ci,
      d.cant_candidatos = x.n
  WHERE ok.id_v IS NULL
    AND g.id_p IS NULL
    AND x.n > 1
    AND d.estado_conciliacion IN (_utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci, _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci);
  INSERT IGNORE INTO tmp_cd2_used (id_conciliacion)
  SELECT id_v FROM tmp_cd2_ok
  UNION SELECT id_p FROM tmp_cd2_ok
  UNION SELECT id_conciliacion FROM tmp_cd2_det WHERE estado_conciliacion = _utf8mb4'DUPLICADO' COLLATE utf8mb4_unicode_ci;
  INSERT IGNORE INTO tmp_cd2_used (id_conciliacion)
  SELECT id_v FROM tmp_cd5_grp_v
  UNION SELECT id_p FROM tmp_cd5_grp;
  /* 5.3 FECHA_IMP: fecha +/- tolerancia + importe +/- tolerancia */
  TRUNCATE TABLE tmp_cd2_cand;
  INSERT INTO tmp_cd2_cand (id_v, id_p)
  SELECT v.id_conciliacion, p.id_conciliacion
  FROM tmp_cd2_det v
  INNER JOIN tmp_cd2_det p
    ON ABS(DATEDIFF(p.fecha_compra_payway, v.fechaVenta)) <= v_tol_dias
   AND ABS(ABS(IFNULL(v.importeCobrado, 0)) - ABS(IFNULL(p.importe_payway, 0))) <= v_tol_imp
  LEFT JOIN tmp_cd2_used uv ON uv.id_conciliacion = v.id_conciliacion
  LEFT JOIN tmp_cd2_used up ON up.id_conciliacion = p.id_conciliacion
  WHERE v.estado_conciliacion = _utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci
    AND p.estado_conciliacion = _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci
    AND uv.id_conciliacion IS NULL
    AND up.id_conciliacion IS NULL
    AND v.fechaVenta IS NOT NULL
    AND p.fecha_compra_payway IS NOT NULL;
  INSERT INTO tmp_cd2_ok (id_v, id_p, regla, cand)
  SELECT c.id_v, c.id_p, _utf8mb4'FECHA_IMP' COLLATE utf8mb4_unicode_ci, 1
  FROM tmp_cd2_cand c
  INNER JOIN (SELECT id_v, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_v) cv ON cv.id_v = c.id_v AND cv.n = 1
  INNER JOIN (SELECT id_p, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_p) cp ON cp.id_p = c.id_p AND cp.n = 1;
  UPDATE tmp_cd2_det d
  INNER JOIN (
    SELECT id_v AS id_x, COUNT(*) AS n FROM tmp_cd2_cand GROUP BY id_v
    UNION
    SELECT id_p, COUNT(*) FROM tmp_cd2_cand GROUP BY id_p
  ) x ON x.id_x = d.id_conciliacion
  LEFT JOIN tmp_cd2_ok ok ON ok.id_v = d.id_conciliacion OR ok.id_p = d.id_conciliacion
  SET d.estado_conciliacion = _utf8mb4'DUPLICADO' COLLATE utf8mb4_unicode_ci,
      d.regla_match = _utf8mb4'FECHA_IMP' COLLATE utf8mb4_unicode_ci,
      d.cant_candidatos = x.n
  WHERE ok.id_v IS NULL
    AND x.n > 1
    AND d.estado_conciliacion IN (_utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci, _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci);
  /* 5.4 Fusionar pares unicos: copiar Payway sobre la venta y borrar el sobrante */
  UPDATE tmp_cd2_det v
  INNER JOIN tmp_cd2_ok m ON m.id_v = v.id_conciliacion
  INNER JOIN tmp_cd2_det p ON p.id_conciliacion = m.id_p
  SET
    v.nro_comercio = COALESCE(v.nro_comercio, p.nro_comercio),
    v.id_payway = p.id_payway,
    v.fecha_compra_payway = p.fecha_compra_payway,
    v.tarjeta_payway = p.tarjeta_payway,
    v.autorizacion_payway = p.autorizacion_payway,
    v.comprobante_payway = p.comprobante_payway,
    v.importe_payway = p.importe_payway,
    v.fecha_estimada_pago = p.fecha_estimada_pago,
    v.fecha_de_pago = p.fecha_de_pago,
    v.estado_pago = p.estado_pago,
    v.Pagado = p.Pagado,
    v.nro_liq = p.nro_liq,
    v.lote = COALESCE(v.lote, p.lote),
    v.costo_cuoemi = p.costo_cuoemi,
    v.retiva_cuo1 = p.retiva_cuo1,
    v.retiva_cuo2 = p.retiva_cuo2,
    v.imp_serv = p.imp_serv,
    v.iva1_xlj = p.iva1_xlj,
    v.iva2_xlj = p.iva2_xlj,
    v.cargo_pex = p.cargo_pex,
    v.retiva_pex1 = p.retiva_pex1,
    v.retiva_pex2 = p.retiva_pex2,
    v.retiva_d1 = p.retiva_d1,
    v.retiva_d2 = p.retiva_d2,
    v.retiva_esp = p.retiva_esp,
    v.ret_ingbru = p.ret_ingbru,
    v.ret_ingbru2 = p.ret_ingbru2,
    v.ret_ingbru3 = p.ret_ingbru3,
    v.ret_ingbru4 = p.ret_ingbru4,
    v.ret_ingbru5 = p.ret_ingbru5,
    v.ret_ingbru6 = p.ret_ingbru6,
    v.ali_ingbru = p.ali_ingbru,
    v.ali_ingbru2 = p.ali_ingbru2,
    v.ali_ingbru3 = p.ali_ingbru3,
    v.ali_ingbru4 = p.ali_ingbru4,
    v.ali_ingbru5 = p.ali_ingbru5,
    v.ali_ingbru6 = p.ali_ingbru6,
    v.percep_ba = p.percep_ba,
    v.cf_exento_iva = p.cf_exento_iva,
    v.impret = p.impret,
    v.impneto = p.impneto,
    v.imp_db_cr = p.imp_db_cr,
    v.tarjeta_bin = COALESCE(NULLIF(TRIM(v.tarjeta_bin), _utf8mb4'' COLLATE utf8mb4_unicode_ci), p.tarjeta_bin),
    v.tarjeta_ult4 = COALESCE(NULLIF(TRIM(v.tarjeta_ult4), _utf8mb4'' COLLATE utf8mb4_unicode_ci), p.tarjeta_ult4),
    v.regla_match = m.regla,
    v.cant_candidatos = 1,
    v.diferencia_importe = IFNULL(v.importeCobrado, 0) - IFNULL(p.importe_payway, 0),
    v.diferencia_dias = IF(v.fechaVenta IS NULL OR p.fecha_compra_payway IS NULL, NULL, DATEDIFF(p.fecha_compra_payway, v.fechaVenta)),
    v.dias_cobro = IF(v.fechaVenta IS NULL OR p.fecha_de_pago IS NULL, NULL, DATEDIFF(p.fecha_de_pago, v.fechaVenta)),
    v.fecha_presentacion = p.fecha_presentacion,
    v.fecha_liquidacion = p.fecha_liquidacion,
    v.importe_bruto_payway = p.importe_bruto_payway,
    v.nro_cuota = COALESCE(v.nro_cuota, p.nro_cuota),
    v.cuotas = COALESCE(v.cuotas, p.nro_cuota),
    v.origen_payway = p.origen_payway,
    v.estado_conciliacion = CASE
      WHEN v.fechaVenta IS NOT NULL
       AND p.fecha_compra_payway IS NOT NULL
       AND v_tol_dias > 0
       AND ABS(DATEDIFF(p.fecha_compra_payway, v.fechaVenta)) > v_tol_dias
        THEN _utf8mb4'DIF_FECHA' COLLATE utf8mb4_unicode_ci
      WHEN ABS(IFNULL(v.importeCobrado, 0) - IFNULL(p.importe_payway, 0)) <= v_tol_imp
        THEN _utf8mb4'CONCILIA' COLLATE utf8mb4_unicode_ci
      ELSE _utf8mb4'DIF_IMPORTE' COLLATE utf8mb4_unicode_ci
    END;
  /* (v5) Fusionar grupos: el mismo movimiento de Payway sobre todos los boletos de la orden */
  UPDATE tmp_cd2_det v
  INNER JOIN tmp_cd5_grp_v gv ON gv.id_v = v.id_conciliacion
  INNER JOIN tmp_cd5_grp m ON m.id_p = gv.id_p
  INNER JOIN tmp_cd2_det p ON p.id_conciliacion = gv.id_p
  SET
    v.nro_comercio = COALESCE(v.nro_comercio, p.nro_comercio),
    v.id_payway = p.id_payway,
    v.fecha_compra_payway = p.fecha_compra_payway,
    v.tarjeta_payway = p.tarjeta_payway,
    v.autorizacion_payway = p.autorizacion_payway,
    v.comprobante_payway = p.comprobante_payway,
    v.importe_payway = p.importe_payway,
    v.fecha_estimada_pago = p.fecha_estimada_pago,
    v.fecha_de_pago = p.fecha_de_pago,
    v.estado_pago = p.estado_pago,
    v.Pagado = p.Pagado,
    v.nro_liq = p.nro_liq,
    v.lote = COALESCE(v.lote, p.lote),
    v.costo_cuoemi = p.costo_cuoemi,
    v.retiva_cuo1 = p.retiva_cuo1,
    v.retiva_cuo2 = p.retiva_cuo2,
    v.imp_serv = p.imp_serv,
    v.iva1_xlj = p.iva1_xlj,
    v.iva2_xlj = p.iva2_xlj,
    v.cargo_pex = p.cargo_pex,
    v.retiva_pex1 = p.retiva_pex1,
    v.retiva_pex2 = p.retiva_pex2,
    v.retiva_d1 = p.retiva_d1,
    v.retiva_d2 = p.retiva_d2,
    v.retiva_esp = p.retiva_esp,
    v.ret_ingbru = p.ret_ingbru,
    v.ret_ingbru2 = p.ret_ingbru2,
    v.ret_ingbru3 = p.ret_ingbru3,
    v.ret_ingbru4 = p.ret_ingbru4,
    v.ret_ingbru5 = p.ret_ingbru5,
    v.ret_ingbru6 = p.ret_ingbru6,
    v.ali_ingbru = p.ali_ingbru,
    v.ali_ingbru2 = p.ali_ingbru2,
    v.ali_ingbru3 = p.ali_ingbru3,
    v.ali_ingbru4 = p.ali_ingbru4,
    v.ali_ingbru5 = p.ali_ingbru5,
    v.ali_ingbru6 = p.ali_ingbru6,
    v.percep_ba = p.percep_ba,
    v.cf_exento_iva = p.cf_exento_iva,
    v.impret = p.impret,
    v.impneto = p.impneto,
    v.imp_db_cr = p.imp_db_cr,
    v.tarjeta_bin = COALESCE(NULLIF(TRIM(v.tarjeta_bin), _utf8mb4'' COLLATE utf8mb4_unicode_ci), p.tarjeta_bin),
    v.tarjeta_ult4 = COALESCE(NULLIF(TRIM(v.tarjeta_ult4), _utf8mb4'' COLLATE utf8mb4_unicode_ci), p.tarjeta_ult4),
    v.regla_match = m.regla,
    v.cant_candidatos = 1,
    v.diferencia_importe = m.total_venta - IFNULL(p.importe_payway, 0),
    v.diferencia_dias = IF(v.fechaVenta IS NULL OR p.fecha_compra_payway IS NULL, NULL, DATEDIFF(p.fecha_compra_payway, v.fechaVenta)),
    v.dias_cobro = IF(v.fechaVenta IS NULL OR p.fecha_de_pago IS NULL, NULL, DATEDIFF(p.fecha_de_pago, v.fechaVenta)),
    v.fecha_presentacion = p.fecha_presentacion,
    v.fecha_liquidacion = p.fecha_liquidacion,
    v.importe_bruto_payway = p.importe_bruto_payway,
    v.nro_cuota = COALESCE(v.nro_cuota, p.nro_cuota),
    v.cuotas = COALESCE(v.cuotas, p.nro_cuota),
    v.origen_payway = p.origen_payway,
    v.estado_conciliacion = CASE
      WHEN v.fechaVenta IS NOT NULL
       AND p.fecha_compra_payway IS NOT NULL
       AND v_tol_dias > 0
       AND ABS(DATEDIFF(p.fecha_compra_payway, v.fechaVenta)) > v_tol_dias
        THEN _utf8mb4'DIF_FECHA' COLLATE utf8mb4_unicode_ci
      WHEN ABS(m.total_venta - IFNULL(p.importe_payway, 0)) <= v_tol_imp
        THEN _utf8mb4'CONCILIA' COLLATE utf8mb4_unicode_ci
      ELSE _utf8mb4'DIF_IMPORTE' COLLATE utf8mb4_unicode_ci
    END;
  DELETE p
  FROM tmp_cd2_det p
  INNER JOIN tmp_cd2_ok m ON m.id_p = p.id_conciliacion;
  DELETE p
  FROM tmp_cd2_det p
  INNER JOIN tmp_cd5_grp m ON m.id_p = p.id_conciliacion;
  /* ---------- 6. Salida: marcas de una vez por operacion y una vez por liquidacion */
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_out;
  CREATE TEMPORARY TABLE tmp_cd2_out AS
  SELECT
    d.*,
    CONCAT_WS(_utf8mb4'#' COLLATE utf8mb4_unicode_ci, d.orderIdgral, d.tipo_operacion, IFNULL(d.id_payway, 0)) AS op_key,
    ROW_NUMBER() OVER (
      PARTITION BY d.orderIdgral, d.tipo_operacion, IFNULL(d.id_payway, 0)
      ORDER BY d.Boletos, d.id_conciliacion
    ) AS rn_op,
    ROW_NUMBER() OVER (
      PARTITION BY d.nro_liq
      ORDER BY d.orderIdgral, d.tipo_operacion, d.Boletos, d.id_conciliacion
    ) AS rn_liq,
    CASE d.estado_conciliacion
      WHEN _utf8mb4'CONCILIA' COLLATE utf8mb4_unicode_ci THEN _utf8mb4'Coinciden' COLLATE utf8mb4_unicode_ci
      WHEN _utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci THEN _utf8mb4'Solo en ventas' COLLATE utf8mb4_unicode_ci
      WHEN _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci THEN _utf8mb4'Solo en Payway' COLLATE utf8mb4_unicode_ci
      WHEN _utf8mb4'DIF_IMPORTE' COLLATE utf8mb4_unicode_ci THEN _utf8mb4'Diferencia de importe' COLLATE utf8mb4_unicode_ci
      WHEN _utf8mb4'DIF_FECHA' COLLATE utf8mb4_unicode_ci THEN _utf8mb4'Diferencia de fecha' COLLATE utf8mb4_unicode_ci
      WHEN _utf8mb4'DUPLICADO' COLLATE utf8mb4_unicode_ci THEN _utf8mb4'Duplicado' COLLATE utf8mb4_unicode_ci
      ELSE d.estado_conciliacion
    END AS estado_payway,
    CASE
      WHEN v_tipo_fecha = _utf8mb4'pago' COLLATE utf8mb4_unicode_ci THEN d.fecha_de_pago
      WHEN v_tipo_fecha = _utf8mb4'liquidacion' COLLATE utf8mb4_unicode_ci THEN d.fecha_liquidacion
      ELSE COALESCE(DATE(d.fechaVenta), DATE(d.fecha_compra_payway))
    END AS fecha_resumen,
    CASE
      WHEN d.dias_cobro IS NULL THEN 4
      WHEN d.dias_cobro <= 1 THEN 1
      WHEN d.dias_cobro <= 7 THEN 2
      ELSE 3
    END AS bucket_cobro,
    IF(d.nro_liq IS NULL OR d.Pagado IS NULL, NULL,
       ROUND(d.Pagado - d.impneto
       - IFNULL(d.impret, 0) - IFNULL(d.imp_db_cr, 0) - IFNULL(d.costo_cuoemi, 0)
       - IFNULL(d.iva1_xlj, 0) - IFNULL(d.iva2_xlj, 0)
       - IFNULL(d.retiva_cuo1, 0) - IFNULL(d.retiva_cuo2, 0) - IFNULL(d.retiva_pex1, 0) - IFNULL(d.retiva_pex2, 0)
       - IFNULL(d.retiva_d1, 0) - IFNULL(d.retiva_d2, 0) - IFNULL(d.retiva_esp, 0)
       - IFNULL(d.ret_ingbru, 0) - IFNULL(d.ret_ingbru2, 0) - IFNULL(d.ret_ingbru3, 0)
       - IFNULL(d.ret_ingbru4, 0) - IFNULL(d.ret_ingbru5, 0) - IFNULL(d.ret_ingbru6, 0)
       - IFNULL(d.percep_ba, 0) - IFNULL(d.cargo_pex, 0) - IFNULL(d.imp_serv, 0), 2)) AS dif_cierre_liq
  FROM tmp_cd2_det d
  WHERE (v_estado IS NULL OR d.estado_conciliacion = v_estado COLLATE utf8mb4_unicode_ci)
    AND (v_nro_comercio IS NULL OR d.nro_comercio = v_nro_comercio COLLATE utf8mb4_unicode_ci);
  IF v_modo = _utf8mb4'resumen' COLLATE utf8mb4_unicode_ci THEN
    SELECT
      o.fecha_resumen AS fecha,
      o.empresa,
      o.nro_comercio,
      o.estado_conciliacion,
      o.estado_pago,
      o.estadoTicket,
      o.bucket_cobro,
      o.nro_liq,
      COUNT(DISTINCT o.op_key) AS cant_operaciones,
      COUNT(DISTINCT o.Boletos) AS cant_boletos,
      COUNT(DISTINCT IF(o.estado_conciliacion IN (_utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci, _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci), o.op_key, NULL)) AS cant_sin_match,
      COUNT(DISTINCT IF(o.cant_candidatos > 1, o.op_key, NULL)) AS cant_ambiguas,
      SUM(IFNULL(o.importeCobrado, 0)) AS importe_cobrado,
      SUM(IFNULL(o.importeOrig, 0)) AS importe_orig,
      SUM(IFNULL(o.importeDescuento, 0)) AS importe_descuento,
      SUM(IFNULL(o.importeServiceCharge, 0)) AS importe_service_charge,
      SUM(IFNULL(o.importeRecargo, 0)) AS importe_recargo,
      SUM(IF(o.rn_op = 1, IFNULL(o.importe_payway, 0), 0)) AS importe_payway,
      SUM(IF(o.rn_liq = 1, IFNULL(o.Pagado, 0), 0)) AS importe_pagado,
      SUM(IF(o.rn_liq = 1, IFNULL(o.impneto, 0), 0)) AS importe_neto,
      SUM(IF(o.rn_op = 1, IFNULL(o.diferencia_importe, 0), 0)) AS diferencia_importe,
      SUM(IF(o.rn_op = 1, ABS(IFNULL(o.diferencia_importe, 0)), 0)) AS diferencia_abs,
      SUM(IF(o.rn_liq = 1, IFNULL(o.costo_cuoemi, 0), 0)) AS imp_costo_cuotas,
      SUM(IF(o.rn_liq = 1, IFNULL(o.iva1_xlj, 0) + IFNULL(o.iva2_xlj, 0), 0)) AS imp_iva,
      SUM(IF(o.rn_liq = 1,
          IFNULL(o.retiva_cuo1, 0) + IFNULL(o.retiva_cuo2, 0) + IFNULL(o.retiva_pex1, 0) + IFNULL(o.retiva_pex2, 0)
        + IFNULL(o.retiva_d1, 0) + IFNULL(o.retiva_d2, 0) + IFNULL(o.retiva_esp, 0), 0)) AS imp_ret_iva,
      SUM(IF(o.rn_liq = 1,
          IFNULL(o.ret_ingbru, 0) + IFNULL(o.ret_ingbru2, 0) + IFNULL(o.ret_ingbru3, 0)
        + IFNULL(o.ret_ingbru4, 0) + IFNULL(o.ret_ingbru5, 0) + IFNULL(o.ret_ingbru6, 0), 0)) AS imp_iibb,
      SUM(IF(o.rn_liq = 1, IFNULL(o.percep_ba, 0), 0)) AS imp_percepciones,
      SUM(IF(o.rn_liq = 1, IFNULL(o.cargo_pex, 0) + IFNULL(o.imp_serv, 0), 0)) AS imp_cargos,
      SUM(IF(o.rn_liq = 1, IFNULL(o.impret, 0), 0)) AS imp_impret,
      SUM(IF(o.rn_liq = 1, IFNULL(o.imp_db_cr, 0), 0)) AS imp_debitos_creditos,
      SUM(IF(o.rn_liq = 1,
          IFNULL(o.costo_cuoemi, 0)
        + IFNULL(o.iva1_xlj, 0) + IFNULL(o.iva2_xlj, 0)
        + IFNULL(o.retiva_cuo1, 0) + IFNULL(o.retiva_cuo2, 0) + IFNULL(o.retiva_pex1, 0) + IFNULL(o.retiva_pex2, 0)
        + IFNULL(o.retiva_d1, 0) + IFNULL(o.retiva_d2, 0) + IFNULL(o.retiva_esp, 0)
        + IFNULL(o.ret_ingbru, 0) + IFNULL(o.ret_ingbru2, 0) + IFNULL(o.ret_ingbru3, 0)
        + IFNULL(o.ret_ingbru4, 0) + IFNULL(o.ret_ingbru5, 0) + IFNULL(o.ret_ingbru6, 0)
        + IFNULL(o.percep_ba, 0)
        + IFNULL(o.cargo_pex, 0) + IFNULL(o.imp_serv, 0)
        + IFNULL(o.impret, 0) + IFNULL(o.imp_db_cr, 0), 0)) AS total_impuestos,
      SUM(IF(o.rn_liq = 1, o.dif_cierre_liq, 0)) AS dif_cierre_liq,
      AVG(IF(o.rn_op = 1, o.dias_cobro, NULL)) AS dias_cobro_prom,
      MAX(o.dias_cobro) AS dias_cobro_max,
      MAX(o.fecha_proceso) AS fecha_proceso
    FROM tmp_cd2_out o
    GROUP BY
      o.fecha_resumen, o.empresa, o.nro_comercio, o.estado_conciliacion,
      o.estado_pago, o.estadoTicket, o.bucket_cobro, o.nro_liq
    ORDER BY
      o.fecha_resumen, o.estado_conciliacion, o.estado_pago, o.nro_liq;
  ELSE
    SELECT
      o.id_conciliacion, o.empresa, o.nro_comercio,
      o.id, o.fechaVenta, o.estadoTicket, o.comercio, o.formaPago,
      o.NroTarj, o.autTarj, o.cuponTarj, o.orderIdgral, o.localizador, o.detallePago,
      o.importeCobrado, o.importeOrig, o.importeDescuento, o.importeServiceCharge,
      o.importeRecargo, o.Origen, o.Destino, o.cuotas, o.mailTitular, o.Boletos, o.tidVenta,
      o.id_payway, o.fecha_compra_payway, o.tarjeta_payway, o.autorizacion_payway,
      o.comprobante_payway,
      IF(o.rn_op = 1, o.importe_payway, IF(o.importe_payway IS NULL, NULL, 0)) AS importe_payway,
      o.fecha_estimada_pago, o.fecha_de_pago,
      o.estado_payway, o.estado_pago,
      IF(o.rn_liq = 1, o.Pagado, IF(o.Pagado IS NULL, NULL, 0)) AS Pagado,
      o.nro_liq, o.lote,
      IF(o.rn_liq = 1, o.costo_cuoemi, IF(o.costo_cuoemi IS NULL, NULL, 0)) AS costo_cuoemi,
      IF(o.rn_liq = 1, o.retiva_cuo1, IF(o.retiva_cuo1 IS NULL, NULL, 0)) AS retiva_cuo1,
      IF(o.rn_liq = 1, o.retiva_cuo2, IF(o.retiva_cuo2 IS NULL, NULL, 0)) AS retiva_cuo2,
      IF(o.rn_liq = 1, o.imp_serv, IF(o.imp_serv IS NULL, NULL, 0)) AS imp_serv,
      IF(o.rn_liq = 1, o.iva1_xlj, IF(o.iva1_xlj IS NULL, NULL, 0)) AS iva1_xlj,
      IF(o.rn_liq = 1, o.iva2_xlj, IF(o.iva2_xlj IS NULL, NULL, 0)) AS iva2_xlj,
      IF(o.rn_liq = 1, o.cargo_pex, IF(o.cargo_pex IS NULL, NULL, 0)) AS cargo_pex,
      IF(o.rn_liq = 1, o.retiva_pex1, IF(o.retiva_pex1 IS NULL, NULL, 0)) AS retiva_pex1,
      IF(o.rn_liq = 1, o.retiva_pex2, IF(o.retiva_pex2 IS NULL, NULL, 0)) AS retiva_pex2,
      IF(o.rn_liq = 1, o.retiva_d1, IF(o.retiva_d1 IS NULL, NULL, 0)) AS retiva_d1,
      IF(o.rn_liq = 1, o.retiva_d2, IF(o.retiva_d2 IS NULL, NULL, 0)) AS retiva_d2,
      IF(o.rn_liq = 1, o.retiva_esp, IF(o.retiva_esp IS NULL, NULL, 0)) AS retiva_esp,
      IF(o.rn_liq = 1, o.ret_ingbru, IF(o.ret_ingbru IS NULL, NULL, 0)) AS ret_ingbru,
      IF(o.rn_liq = 1, o.ret_ingbru2, IF(o.ret_ingbru2 IS NULL, NULL, 0)) AS ret_ingbru2,
      IF(o.rn_liq = 1, o.ret_ingbru3, IF(o.ret_ingbru3 IS NULL, NULL, 0)) AS ret_ingbru3,
      IF(o.rn_liq = 1, o.ret_ingbru4, IF(o.ret_ingbru4 IS NULL, NULL, 0)) AS ret_ingbru4,
      IF(o.rn_liq = 1, o.ret_ingbru5, IF(o.ret_ingbru5 IS NULL, NULL, 0)) AS ret_ingbru5,
      IF(o.rn_liq = 1, o.ret_ingbru6, IF(o.ret_ingbru6 IS NULL, NULL, 0)) AS ret_ingbru6,
      o.ali_ingbru, o.ali_ingbru2, o.ali_ingbru3, o.ali_ingbru4, o.ali_ingbru5, o.ali_ingbru6,
      IF(o.rn_liq = 1, o.percep_ba, IF(o.percep_ba IS NULL, NULL, 0)) AS percep_ba,
      IF(o.rn_liq = 1, o.cf_exento_iva, IF(o.cf_exento_iva IS NULL, NULL, 0)) AS cf_exento_iva,
      IF(o.rn_liq = 1, o.impret, IF(o.impret IS NULL, NULL, 0)) AS impret,
      IF(o.rn_liq = 1, o.impneto, IF(o.impneto IS NULL, NULL, 0)) AS impneto,
      IF(o.rn_liq = 1, o.imp_db_cr, IF(o.imp_db_cr IS NULL, NULL, 0)) AS imp_db_cr,
      o.tarjeta_bin, o.tarjeta_ult4, o.tarjeta_marca,
      o.estado_conciliacion, o.regla_match, o.cant_candidatos,
      IF(o.rn_op = 1, o.diferencia_importe, IF(o.diferencia_importe IS NULL, NULL, 0)) AS diferencia_importe,
      o.diferencia_dias, o.dias_cobro,
      o.fecha_presentacion, o.fecha_liquidacion,
      IF(o.rn_liq = 1, o.importe_bruto_payway, IF(o.importe_bruto_payway IS NULL, NULL, 0)) AS importe_bruto_payway,
      o.arancel, o.iva_arancel, o.nro_cuota, o.plan_cuotas, o.moneda,
      o.motivo_contracargo, o.fecha_contracargo,
      o.importe_acreditado, o.fecha_acreditacion,
      o.fecha_proceso, o.origen_payway,
      o.tipo_operacion,
      IF(o.rn_op = 1, 1, 0) AS es_fila_operacion,
      IF(o.rn_liq = 1 AND o.nro_liq IS NOT NULL, 1, 0) AS es_fila_liquidacion,
      o.bucket_cobro,
      IF(o.rn_liq = 1, o.dif_cierre_liq, NULL) AS dif_cierre_liq
    FROM tmp_cd2_out o
    ORDER BY
      FIELD(
        o.estado_conciliacion,
        _utf8mb4'CONCILIA' COLLATE utf8mb4_unicode_ci,
        _utf8mb4'DIF_FECHA' COLLATE utf8mb4_unicode_ci,
        _utf8mb4'DIF_IMPORTE' COLLATE utf8mb4_unicode_ci,
        _utf8mb4'SOLO_PAYWAY' COLLATE utf8mb4_unicode_ci,
        _utf8mb4'SOLO_VENTA' COLLATE utf8mb4_unicode_ci,
        _utf8mb4'DUPLICADO' COLLATE utf8mb4_unicode_ci
      ),
      o.orderIdgral,
      o.tipo_operacion,
      o.id;
  END IF;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_out;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_det;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_cand;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_ok;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_used;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_pw;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd2_pw_ops;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd4_liq_k;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd4_comercios;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd5_grp_v;
  DROP TEMPORARY TABLE IF EXISTS tmp_cd5_grp;
END
