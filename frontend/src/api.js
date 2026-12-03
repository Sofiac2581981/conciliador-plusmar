async function req(method, url, body) {
  const opt = { method, credentials: 'same-origin', headers: {} }
  if (method !== 'GET') opt.headers['X-CP'] = '1'
  if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body) }
  const r = await fetch(url, opt)
  if (r.status === 401 && !url.includes('/auth/login')) { window.dispatchEvent(new Event('cp-logout')); throw new Error('Sesión vencida') }
  let data = null
  try { data = await r.json() } catch { data = null }
  if (!r.ok) throw new Error((data && data.detail) || `Error ${r.status}`)
  return data
}
const qs = (p) => {
  const u = new URLSearchParams()
  Object.entries(p || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') u.set(k, v) })
  const s = u.toString()
  return s ? `?${s}` : ''
}
export const api = {
  login: (usuario, password) => req('POST', '/api/auth/login', { usuario, password }),
  logout: () => req('POST', '/api/auth/logout', {}),
  me: () => req('GET', '/api/auth/me'),
  marca: () => req('GET', '/api/marca'),
  config: () => req('GET', '/api/config'),
  comercios: () => req('GET', '/api/comercios'),
  pruebas: () => req('GET', '/api/pruebas'),
  pruebaAgregar: (b) => req('POST', '/api/pruebas', b),
  pruebaQuitar: (id) => req('DELETE', '/api/pruebas/' + id),
  desgloseMeses: () => req('GET', '/api/desglose/meses'),
  desglose: (mes) => req('GET', '/api/desglose' + qs({ mes })),
  desgloseLiquidaciones: (mes) => req('GET', '/api/desglose/liquidaciones' + qs({ mes })),
  desgloseCsvUrl: (mes) => '/api/desglose.csv' + qs({ mes }),
  estado: () => req('GET', '/api/estado'),
  kpis: (f) => req('GET', '/api/kpis' + qs(f)),
  detalle: (f) => req('GET', '/api/detalle' + qs(f)),
  liquidaciones: (f) => req('GET', '/api/liquidaciones' + qs(f)),
  cambios: (f) => req('GET', '/api/cambios' + qs(f)),
  historial: (k) => req('GET', '/api/historial/' + encodeURIComponent(k)),
  corridas: () => req('GET', '/api/corridas'),
  sincronizar: (modo) => req('POST', '/api/sincronizar?modo=' + (modo || 'rapida'), {}),
  usuarios: () => req('GET', '/api/usuarios'),
  crearUsuario: (b) => req('POST', '/api/usuarios', b),
  editarUsuario: (id, b) => req('PATCH', '/api/usuarios/' + id, b),
  auditoria: () => req('GET', '/api/auditoria'),
  asistente: (mensajes) => req('POST', '/api/asistente', { mensajes }),
  calendario: (mes) => req('GET', '/api/calendario' + qs({ mes })),
  aranceles: (f) => req('GET', '/api/auditoria-aranceles' + qs(f)),
  tasas: () => req('GET', '/api/tasas'),
  guardarTasa: (b) => req('PUT', '/api/tasas', b),
  costos: (f) => req('GET', '/api/costos-medio-pago' + qs(f)),
  casos: (f) => req('GET', '/api/casos' + qs(f)),
  caso: (id) => req('GET', '/api/casos/' + id),
  casoPorOperacion: (orderIdgral, tipo) => req('GET', '/api/casos-por-operacion' + qs({ orderIdgral, tipo })),
  crearCaso: (b) => req('POST', '/api/casos', b),
  editarCaso: (id, b) => req('PATCH', '/api/casos/' + id, b),
  reclamo: (f) => req('GET', '/api/reclamo' + qs(f)),
  reclamoUrl: (f) => '/api/reclamo.csv' + qs(f),
  banco: (f) => req('GET', '/api/banco' + qs(f)),
  bancoImportar: (b) => req('POST', '/api/banco/importar', b),
  bancoBorrar: (archivo) => req('DELETE', '/api/banco/archivo' + qs({ archivo })),
  alertas: () => req('GET', '/api/alertas'),
  guardarAlertas: (b) => req('PUT', '/api/alertas', b),
  probarAlertas: () => req('POST', '/api/alertas/probar', {}),
  resto: (f) => req('GET', '/api/resto' + qs(f)),
  restoUrl: (f) => '/api/resto.csv' + qs(f),
  medios: () => req('GET', '/api/medios'),
  guardarMedio: (b) => req('PUT', '/api/medios', b),
  control: (f) => req('GET', '/api/control' + qs(f)),
  valoresRevision: (f) => req('GET', '/api/valores-revision' + qs(f)),
  mediosSwitch: () => req('GET', '/api/medios-switch'),
  cambiarMedio: (b) => req('PUT', '/api/medios-switch', b),
  revisarTransportista: (b) => req('PUT', '/api/transportistas', b),
  informeMail: () => req('GET', '/api/informe-mail'),
  guardarInformeMail: (b) => req('PUT', '/api/informe-mail', b),
  probarInformeMail: (mes) => req('POST', '/api/informe-mail/probar' + qs({ mes }), {}),
  exportarUrl: (f) => '/api/exportar' + qs(f),
  // v37: revisión para Contact Center
  contactConfig: () => req('GET', '/api/contact/config'),
  guardarContactConfig: (b) => req('PUT', '/api/contact/config', b),
  contactPreparar: (b) => req('POST', '/api/contact/preparar', b),
  contactEnviar: (b) => req('POST', '/api/contact/enviar', b),
  contactEnvios: () => req('GET', '/api/contact/envios'),
  contactEnvio: (id) => req('GET', '/api/contact/envios/' + id),
  // v41: Conciliación Commander (módulo aparte de la conciliación de tarjetas)
  cmdPeriodo: (f) => req('GET', '/api/commander/periodo' + qs(f)),
  cmdHistorial: () => req('GET', '/api/commander/historial'),
  cmdConciliar: (b) => req('POST', '/api/commander/conciliar', b),
  cmdResultado: (f) => req('GET', '/api/commander/resultado' + qs(f)),
  cmdBoleto: (f) => req('GET', '/api/commander/boleto' + qs(f)),
  cmdComentar: (b) => req('POST', '/api/commander/comentarios', b),
  cmdHilo: (b) => req('PATCH', '/api/commander/hilos', b),
  cmdCargaIniciar: (b) => req('POST', '/api/commander/carga', b),
  cmdCargaLineas: (id, b) => req('POST', '/api/commander/carga/' + id + '/lineas', b),
  cmdCargaCerrar: (id) => req('POST', '/api/commander/carga/' + id + '/cerrar', {}),
  cmdReporteBorrar: (id) => req('DELETE', '/api/commander/reportes/' + id),
  cmdTraerBase: (b) => req('POST', '/api/commander/base/traer', b),
  cmdExportarUrl: (f) => '/api/commander/exportar.csv' + qs(f),
  cmdEstadisticas: () => req('GET', '/api/commander/estadisticas'),
  cmdConciliacionBorrar: (id) => req('DELETE', '/api/commander/conciliaciones/' + id)
}
