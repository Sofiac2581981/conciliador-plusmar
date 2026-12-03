// v27: datos de la instancia (una por empresa). Los carga App al iniciar sesión desde /api/config.
// Los valores por defecto son los de PLUSMAR (v26), así una instancia sin configurar se ve igual que antes.
export const CFG = {
  empresa: 'plusmar',
  empresa_nombre: 'PLUSMAR',
  mod_ventas: true,
  mod_contracargos: true,
  renombrar_contracargo: true,
  selector_comercio: false,
  mod_desglose: false,
  comercio_etiquetas: {},
  comercio_marcas: [],
  comercio_bines: [],
  resueltos_por: ['Contact Center', 'Payway', 'Otro'],
  mod_commander: false,
  commander_esperados: [],
  commander_resuelto_por: [],
  commander_agencias: {},
  plazo_presentacion_dias: 6,
  plazo_devolucion_dias: 6,
  url: 'https://conciliador-plusmar.zyrasite.com',
  carpeta: '/opt/conciliador-plusmar',
  servicio: 'conciliador-plusmar',
  puerto: '5070',
  hora_sync: '04:00',
  texto_rapida: 'cada 2 horas de 8 a 20',
  hora_alerta: '08:00',
  hora_informe_ultimo: '21:05',
  hora_informe_primero: '08:35',
  ventana_dias: 180,
  sp: 'unibus_payway.sp_conciliacion_dinamica_2',
  db_host: '10.1.10.119',
  sp_liquidaciones: 'unibus_payway.sp_liquidaciones_payway',
  establecimientos: '',
  sp_liquidaciones_detalle: 'unibus_payway.sp_liquidaciones_payway_detalle'
}

export function cargarCfg(datos) {
  Object.assign(CFG, datos || {})
}

export const SIN_COMERCIO = 'sin'
// v28: con COMERCIO_ETIQUETAS en el .env, cada número muestra su marca (filtro de tarjeta): "Visa · 22403448"
export const etiquetaComercio = (c, etiquetas) => (c === SIN_COMERCIO ? 'Sin número' : (etiquetas && etiquetas[c] ? `${etiquetas[c]} · ${c}` : c))
