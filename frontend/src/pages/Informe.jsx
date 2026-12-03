import React, { useState } from 'react'
import { api } from '../api.js'
import { BUCKETS, ESTADO_LABEL, money, num, pct } from '../format.js'
import { Cargando, ErrorBox, useAsync } from '../components/ui.jsx'
import { CFG } from '../cfg.js'

const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
const p = (v) => (v == null ? '—' : `${Number(v).toFixed(2).replace('.', ',')} %`)

export default function Informe() {
  const hoy = new Date()
  const [mes, setMes] = useState(() => { const d = new Date(hoy.getFullYear(), hoy.getMonth() - (hoy.getDate() < 5 ? 1 : 0), 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}` })
  const [y, m] = mes.split('-').map(Number)
  const desde = `${mes}-01`
  const hasta = new Date(y, m, 0).toISOString().slice(0, 10)
  const r = { desde, hasta }
  const k = useAsync(() => api.kpis(r), [mes])
  const l = useAsync(() => api.liquidaciones(r), [mes])
  const c = useAsync(() => api.costos(r), [mes])
  const a = useAsync(() => api.aranceles(r), [mes])
  const listo = k.data && l.data && c.data && a.data
  const err = k.error || l.error || c.error || a.error
  const meses = Array.from({ length: 6 }, (_, i) => { const d = new Date(hoy.getFullYear(), hoy.getMonth() - i, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}` })
  return (
    <>
      <div className="filters no-print">
        <label>Mes<select className="inp" value={mes} onChange={(e) => setMes(e.target.value)}>
          {meses.map((x) => <option key={x} value={x}>{MESES[Number(x.slice(5)) - 1]} {x.slice(0, 4)}</option>)}</select></label>
        <button className="btn sm" disabled={!listo} onClick={() => window.print()}>Imprimir / guardar PDF</button>
        <span className="note" style={{ margin: '0 0 8px' }}>En la ventana de impresión elegí "Guardar como PDF".</span>
      </div>
      {err ? <ErrorBox msg={err} /> : !listo ? <Cargando /> : <Reporte mes={`${MESES[m - 1]} ${y}`} k={k.data} l={l.data} c={c.data} a={a.data} />}
    </>
  )
}

function Reporte({ mes, k, l, c, a }) {
  const t = k.totales, lt = l.totales
  return (
    <div className="card informe">
      <div className="inf-head">
        <div><div className="kicker">{CFG.empresa_nombre.toUpperCase()} · PAYWAY</div><h2 style={{ fontSize: 22, margin: '4px 0 0' }}>Informe de conciliación · {mes}</h2></div>
        <div className="note" style={{ textAlign: 'right' }}>Generado el {new Date().toLocaleDateString('es-AR')}<br />Lindo Software</div>
      </div>
      <h3>1. Ventas y conciliación</h3>
      <table className="inf-t"><tbody>
        <tr><td>Venta bruta</td><td className="num">{money(t.venta_bruta)}</td><td>Operaciones</td><td className="num">{num(t.operaciones)}</td></tr>
        <tr><td>Importe Payway</td><td className="num">{money(t.importe_payway)}</td><td>Conciliado</td><td className="num">{pct(t.pct_conciliado, 2)}</td></tr>
        <tr><td>Cobrado</td><td className="num">{money(t.cobrado)}</td><td>Pendiente de pago</td><td className="num">{money(t.pendiente)}</td></tr>
        <tr><td>Sin presentación</td><td className="num">{money(t.sin_presentacion)}</td>{CFG.mod_contracargos ? <><td>Valores en revisión</td><td className="num">{money(t.en_revision || 0)}</td></> : <><td /><td /></>}</tr>
      </tbody></table>
      <table className="inf-t" style={{ marginTop: 8 }}><thead><tr><th>Estado</th><th className="num">Operaciones</th><th className="num">Importe</th></tr></thead>
        <tbody>{k.por_estado.map((e) => <tr key={e.estado}><td>{ESTADO_LABEL[e.estado] || e.estado}</td><td className="num">{num(e.operaciones)}</td><td className="num">{money(e.importe_cobrado)}</td></tr>)}</tbody></table>
      <h3>2. Plazos de cobro</h3>
      <table className="inf-t"><thead><tr><th>Plazo</th><th className="num">Operaciones</th><th className="num">Importe</th></tr></thead>
        <tbody>{k.buckets.map((b) => <tr key={b.bucket}><td>{BUCKETS[b.bucket]}</td><td className="num">{num(b.operaciones)}</td><td className="num">{money(b.importe_cobrado)}</td></tr>)}</tbody></table>
      <p className="note">Plazo promedio {k.plazo.promedio ?? '—'} días · máximo {k.plazo.maximo ?? '—'} días.</p>
      <h3>3. Liquidaciones y descuentos</h3>
      <table className="inf-t"><tbody>
        <tr><td>Bruto liquidado</td><td className="num">{money(lt.pagado)}</td><td>Liquidaciones</td><td className="num">{num(lt.liquidaciones)}</td></tr>
        <tr><td>Comisión / impret</td><td className="num">{money(lt.impret)}</td><td>Ingresos Brutos</td><td className="num">{money(lt.iibb)}</td></tr>
        <tr><td>Débitos y créditos</td><td className="num">{money(lt.imp_db_cr)}</td><td>Retenciones de IVA</td><td className="num">{money(lt.ret_iva)}</td></tr>
        <tr><td>Costo de cuotas</td><td className="num">{money(lt.costo_cuoemi)}</td><td>Percepciones</td><td className="num">{money(lt.percepciones)}</td></tr>
        <tr><td><b>Total descuentos</b></td><td className="num"><b>{money(lt.total_descuentos)}</b></td><td><b>Neto liquidado</b></td><td className="num"><b>{money(lt.neto)}</b></td></tr>
        <tr><td>Tasa efectiva</td><td className="num">{p(lt.ted)}</td><td>Liquidaciones sin cierre</td><td className="num">{num(lt.sin_cierre)}</td></tr>
      </tbody></table>
      <h3>4. Costo por medio de pago (estimado)</h3>
      <table className="inf-t"><thead><tr><th>Medio de pago</th><th className="num">Ventas</th><th className="num">Costo real</th><th className="num">Retenciones</th></tr></thead>
        <tbody>{c.filas.map((r, i) => <tr key={i}><td>{r.familia}{r.cuotas > 1 ? ` · ${r.cuotas} cuotas` : ''}</td><td className="num">{money(r.importe)}</td><td className="num">{p(r.tasa)}</td><td className="num">{p(r.tasa_retenciones)}</td></tr>)}</tbody></table>
      <h3>5. Auditoría de aranceles</h3>
      <p>{a.hallazgos.length ? `${a.hallazgos.length} hallazgos. Posible cobro de más en comisiones: ${money(a.exceso_total)}.` : 'Sin hallazgos.'}</p>
      {a.hallazgos.length > 0 && <table className="inf-t"><thead><tr><th>Liquidación</th><th>Tipo</th><th>Detalle</th><th className="num">Importe</th></tr></thead>
        <tbody>{a.hallazgos.slice(0, 25).map((h, i) => <tr key={i}><td>{h.nro_liq}</td><td>{h.tipo}</td><td>{h.detalle}</td><td className="num">{money(h.importe)}</td></tr>)}</tbody></table>}
      {a.hallazgos.length > 25 && <p className="note">Se muestran 25 de {a.hallazgos.length}; el detalle completo está en Aranceles y costos.</p>}
    </div>
  )
}
