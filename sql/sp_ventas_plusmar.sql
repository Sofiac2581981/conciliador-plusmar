CREATE DEFINER=`root`@`%` PROCEDURE `unibus_payway`.`sp_ventas_plusmar`(
  IN p_desde DATE,
  IN p_hasta DATE,
  IN p_comercio VARCHAR(50)
)
BEGIN
  /* =====================================================================
     sp_ventas_plusmar  (Lindo Software - 29/10/2026, canal agregado 02/11/2026)
     Venta completa de PLUSMAR a nivel boleto (unibus.ventas + unibus.boletos).
     Transportistas de PLUSMAR detectados automaticamente: todo transportista
     con venta del comercio p_comercio (PLUSMAR por defecto) en los 180 dias
     previos al rango. Sin datos personales de pasajeros; tarjeta enmascarada.
     Canal de venta: entroPor y entroPorDescripcion de unibus.agencias (al final).
     Si entroPor viene vacio (UAP, Unibot) se usa el codigo de agencia.
     Uso: CALL unibus_payway.sp_ventas_plusmar('2026-10-01', '2026-10-28', NULL);
     ===================================================================== */
  DECLARE v_comercio VARCHAR(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
  SET v_comercio = IFNULL(NULLIF(TRIM(p_comercio), _utf8mb4'' COLLATE utf8mb4_unicode_ci),
                          _utf8mb4'PLUSMAR' COLLATE utf8mb4_unicode_ci);

  DROP TEMPORARY TABLE IF EXISTS tmp_vp_transp;
  CREATE TEMPORARY TABLE tmp_vp_transp (
    idTransportista INT NOT NULL,
    PRIMARY KEY (idTransportista)
  );
  INSERT IGNORE INTO tmp_vp_transp (idTransportista)
  SELECT DISTINCT b.idTransportista
  FROM unibus.ventas v
  INNER JOIN unibus.boletos b ON b.idTicket = v.idTicket
  WHERE v.comercio = v_comercio
    AND v.fechaVenta >= DATE_SUB(p_desde, INTERVAL 180 DAY)
    AND v.fechaVenta < DATE_ADD(p_hasta, INTERVAL 1 DAY)
    AND b.idTransportista IS NOT NULL;

  SELECT
    v.idVenta, v.idTicket, v.fechaVenta, v.estadoTicket, v.formaPago, v.detallePago, v.comercio, v.localizador, v.orderIdgral,
    CASE
      WHEN NULLIF(REGEXP_REPLACE(IFNULL(v.NroTarj, _utf8mb4'' COLLATE utf8mb4_unicode_ci), '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), _utf8mb4'' COLLATE utf8mb4_unicode_ci) IS NULL
        THEN NULL
      ELSE CONCAT(
        LEFT(REGEXP_REPLACE(v.NroTarj, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 6),
        _utf8mb4'****' COLLATE utf8mb4_unicode_ci,
        RIGHT(REGEXP_REPLACE(v.NroTarj, '[^0-9]', _utf8mb4'' COLLATE utf8mb4_unicode_ci), 4))
    END AS NroTarj,
    v.autTarj, v.cuponTarj, v.tid, v.moneda, v.idAgencia, v.clasificacion, v.devuelto, v.anulado, v.contracargo, v.importeTarj,
    b.idBoleto, b.boleto, b.idUnicoAmph, b.idTransportista, b.importeCobrado, b.importeOrig, b.importeDescuento, b.importeRecargoTc,
    b.importeImpuestos, b.importeServiceCharge, b.importePercepAfip, b.denOrigen, b.denDestino, b.fechaServicio, b.butaca,
    b.calidad, b.servicio, b.internacional,
    COALESCE(NULLIF(TRIM(ag.entroPor), _utf8mb4'' COLLATE utf8mb4_unicode_ci), ag.agencia) AS entroPor,
    COALESCE(NULLIF(TRIM(ag.entroPorDescripcion), _utf8mb4'' COLLATE utf8mb4_unicode_ci), ag.denAgencia) AS entroPorDescripcion
  FROM unibus.ventas v
  INNER JOIN unibus.boletos b ON b.idTicket = v.idTicket AND b.isActiva = TRUE
  INNER JOIN tmp_vp_transp t ON t.idTransportista = b.idTransportista
  LEFT JOIN unibus.agencias ag ON ag.idAgencia = v.idAgencia
  WHERE v.fechaVenta >= p_desde
    AND v.fechaVenta < DATE_ADD(p_hasta, INTERVAL 1 DAY)
  ORDER BY v.fechaVenta, v.idVenta, b.boleto;

  DROP TEMPORARY TABLE IF EXISTS tmp_vp_transp;
END
