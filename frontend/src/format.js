import { CFG } from './cfg.js'

const nf = new Intl.NumberFormat('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const nf0 = new Intl.NumberFormat('es-AR', { maximumFractionDigits: 0 })
export const money = (v) => (v === null || v === undefined ? '—' : (v < 0 ? '-$ ' : '$ ') + nf.format(Math.abs(v)))
export const num = (v) => (v === null || v === undefined ? '—' : nf0.format(v))
export const pct = (v, d = 1) => (v === null || v === undefined ? '—' : `${Number(v).toFixed(d).replace('.', ',')} %`)
export const fecha = (s) => {
  if (!s) return '—'
  const [y, m, d] = s.slice(0, 10).split('-')
  const hora = s.length > 10 ? s.slice(11, 16) : ''
  return `${d}/${m}/${y}` + (hora && hora !== '00:00' ? ' ' + hora : '')
}
export const hoyISO = () => new Date().toISOString().slice(0, 10)
export const haceDias = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return d.toISOString().slice(0, 10) }
export const BUCKETS = { 1: '0 a 1 día', 2: '2 a 7 días', 3: 'Más de 7 días', 4: 'Sin fecha de cobro' }
export const ESTADO_LABEL = {
  CONCILIA: 'Conciliado', SOLO_VENTA: 'Solo en ventas', SOLO_PAYWAY: 'Solo en Payway', DIF_IMPORTE: 'Diferencia de importe',
  DIF_FECHA: 'Diferencia de fecha', DUPLICADO: 'Duplicado', autoconciliado_Venta: 'Autoconciliado (ventas)',
  autoconciliado_Payway: 'Autoconciliado (Payway)'
}
// v27: el reemplazo de la palabra original es propio de cada instancia (RENOMBRAR_CONTRACARGO en el .env)
export const visible = (v) => (typeof v === 'string' && CFG.renombrar_contracargo
  ? v.replace(/_?contracargos/gi, ' valores en revisión').replace(/_?contracargo/gi, ' valor en revisión').trim()
  : v)
export const estadoClase = (e) => ({ CONCILIA: 'ok', SOLO_VENTA: 'warn', SOLO_PAYWAY: 'c2', DIF_IMPORTE: 'bad', DIF_FECHA: 'warn', DUPLICADO: 'bad' }[e] || 'mu')
