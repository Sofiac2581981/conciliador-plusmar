import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha, money, num } from '../format.js'
import { BarRows, Cargando, ErrorBox, Kpi, Maxi, useAsync } from '../components/ui.jsx'

const p = (v, d = 2) => (v == null ? '—' : `${Number(v).toFixed(d).replace('.', ',')} %`)

export default function Aranceles({ rango, user }) {
  const [tab, setTab] = useState('auditoria')
  return (
    <>
      <div className="tabs">
        <button className={'btn sm ' + (tab === 'auditoria' ? '' : 'ghost')} onClick={() => setTab('auditoria')}>Auditoría de aranceles</button>
        <button className={'btn sm ' + (tab === 'costos' ? '' : 'ghost')} onClick={() => setTab('costos')}>Costo por medio de pago</button>
        <button className={'btn sm ' + (tab === 'tasas' ? '' : 'ghost')} onClick={() => setTab('tasas')}>Tasas pactadas</button>
      </div>
      {tab === 'auditoria' && <Auditoria rango={rango} />}
      {tab === 'costos' && <Costos rango={rango} />}
      {tab === 'tasas' && <Tasas user={user} />}
    </>
  )
}

function Auditoria({ rango }) {
  const a = useAsync(() => api.aranceles({ ...rango }), [rango.desde, rango.hasta])
  if (a.loading && !a.data) return <Cargando />
  if (a.error) return <ErrorBox msg={a.error} />
  const d = a.data
  const com = d.hallazgos.filter((h) => h.tipo.startsWith('Comisión'))
  const iibb = d.hallazgos.filter((h) => h.tipo.startsWith('Retención'))
  const cierre = d.hallazgos.filter((h) => h.tipo.startsWith('Liquidación'))
  return (
    <>
      <p className="note">Revisa cada liquidación del rango (por fecha de liquidación): la comisión contra la tasa pactada de esa tarjeta, que las retenciones de Ingresos Brutos no superen su alícuota y que la liquidación cierre.</p>
      {!d.hay_pactadas && <div className="card" style={{ marginBottom: 16, borderColor: 'color-mix(in srgb, var(--warn) 55%, transparent)' }}><p style={{ margin: 0 }}><span className="tag warn">Falta un dato</span> Para auditar las comisiones hay que cargar las tasas pactadas con Payway en la solapa <b>Tasas pactadas</b>. Mientras tanto se muestran las tasas observadas por tarjeta y se controlan retenciones y cierre.</p></div>}
      <div className="grid g4">
        <Kpi hero k="Posible cobro de más en comisiones" v={money(d.exceso_total)} cls={d.exceso_total ? 'bad' : 'ok'} s={d.hay_pactadas ? `${num(com.length)} liquidaciones sobre la tasa pactada` : 'requiere tasas pactadas'} />
        <Kpi k="Retenciones de IIBB de más" v={num(iibb.length)} cls={iibb.length ? 'bad' : 'ok'} s="mayores a bruto × alícuota" />
        <Kpi k="Liquidaciones que no cierran" v={num(cierre.length)} cls={cierre.length ? 'bad' : 'ok'} />
        <Kpi k="Liquidaciones revisadas" v={num(d.liquidaciones.length)} />
      </div>
      <div className="grid g2">
        <div className="card"><Maxi /><h2>Comisión por tipo de tarjeta</h2>
          <div className="tscroll"><table><thead><tr><th>Tarjeta</th><th className="num">Liquidaciones</th><th className="num">Habitual</th><th className="num">Mínima</th><th className="num">Máxima</th><th className="num">Pactada</th></tr></thead>
            <tbody>{d.resumen.map((r) => <tr key={r.familia}><td>{r.familia}</td><td className="num">{num(r.liquidaciones)}</td><td className="num">{p(r.tasa_habitual)}</td><td className="num">{p(r.tasa_minima)}</td><td className="num">{p(r.tasa_maxima)}</td><td className="num">{r.pactada != null ? p(r.pactada) : <span className="tag mu">sin cargar</span>}</td></tr>)}</tbody></table></div>
          <p className="note" style={{ marginTop: 10 }}>"Habitual" es la tasa más frecuente en el rango. Cargá las tasas pactadas con Payway en la solapa Tasas pactadas para auditar contra el contrato.</p>
        </div>
        <div className="card"><Maxi /><h2>Hallazgos</h2>
          <div className="tscroll" style={{ maxHeight: 420 }}><table><thead><tr><th>Liquidación</th><th>Tipo</th><th>Detalle</th><th className="num">Importe</th></tr></thead>
            <tbody>{d.hallazgos.map((h, i) => <tr key={i}><td className="mono">{h.nro_liq}</td><td><span className={'tag ' + (h.tipo.startsWith('Comisión') || h.tipo.startsWith('Liquidación') ? 'bad' : 'warn')}>{h.tipo}</span></td><td>{h.detalle}</td><td className="num">{money(h.importe)}</td></tr>)}</tbody></table>
            {!d.hallazgos.length && <div className="empty">Sin hallazgos en el rango</div>}</div>
        </div>
      </div>
    </>
  )
}

function Costos({ rango }) {
  const c = useAsync(() => api.costos({ ...rango }), [rango.desde, rango.hasta])
  if (c.loading && !c.data) return <Cargando />
  if (c.error) return <ErrorBox msg={c.error} />
  const t = c.data.totales
  const lbl = (r) => `${r.familia}${r.cuotas > 1 ? ` · ${r.cuotas} cuotas` : ''}`
  return (
    <>
      <p className="note">Cuánto cuesta cobrar con cada tarjeta y plan de cuotas, sobre las ventas del rango ya liquidadas. Cada liquidación reparte sus descuentos entre sus operaciones: el costo de cuotas solo entre las ventas en cuotas. Es una estimación.</p>
      <div className="grid g4">
        <Kpi hero k="Costo real de cobro" v={p(t.tasa)} s={`${money(t.costo)}: comisión y costo de cuotas`} />
        <Kpi k="Retenciones e impuestos" v={p(t.tasa_retenciones)} cls="c2" s={`${money(t.retenciones)}: se toman a cuenta de impuestos`} />
        <Kpi k="Ventas analizadas" v={money(t.importe)} />
      </div>
      <div className="grid g2">
        <div className="card"><Maxi /><h2>Costo real por medio de pago</h2>
          <BarRows items={c.data.filas} valueKey="tasa" fmt={(v) => p(v)} labelFn={lbl}
            colorFn={(r) => (r.tasa > 5 ? 'f-bad' : r.tasa > 1.5 ? 'f-warn' : 'f-ok')} />
        </div>
        <div className="card"><Maxi /><h2>Detalle</h2>
          <div className="tscroll"><table><thead><tr><th>Medio de pago</th><th className="num">Operaciones</th><th className="num">Ventas</th><th className="num">Costo real</th><th className="num">Tasa</th><th className="num">Retenciones</th></tr></thead>
            <tbody>{c.data.filas.map((r, i) => <tr key={i}><td>{lbl(r)}</td><td className="num">{num(r.operaciones)}</td><td className="num">{money(r.importe)}</td><td className="num">{money(r.costo)}</td><td className="num">{p(r.tasa)}</td><td className="num">{p(r.tasa_retenciones)}</td></tr>)}</tbody></table></div>
        </div>
      </div>
    </>
  )
}

function Tasas({ user }) {
  const fams = ['Visa crédito', 'Visa débito', 'Mastercard crédito', 'Mastercard débito']
  const [vals, setVals] = useState(null)
  const [msg, setMsg] = useState('')
  const cargar = () => api.tasas().then((r) => { const m = {}; r.forEach((x) => { m[x.familia] = { comision: x.comision, tolerancia: x.tolerancia } }); setVals(m) }).catch((e) => setMsg(e.message))
  useEffect(() => { cargar() }, [])
  if (!vals) return <Cargando />
  const guardar = async (f) => {
    setMsg('')
    const v = vals[f] || {}
    const com = v.comision === '' || v.comision == null ? null : Number(String(v.comision).replace(',', '.'))
    try { await api.guardarTasa({ familia: f, comision: com, tolerancia: Number(String(v.tolerancia ?? 0.05).replace(',', '.')) }); setMsg(`Guardado: ${f}`); cargar() } catch (e) { setMsg(e.message) }
  }
  const editable = user.rol === 'admin'
  return (
    <div className="card"><Maxi /><h2>Tasas pactadas con Payway</h2>
      <p className="note">Comisión pactada (en %) por tipo de tarjeta y la tolerancia antes de marcarla como cobro de más. Si una tarjeta queda vacía, se audita contra la tasa habitual.</p>
      <div className="tscroll"><table><thead><tr><th>Tarjeta</th><th>Comisión pactada %</th><th>Tolerancia %</th><th></th></tr></thead>
        <tbody>{fams.map((f) => (
          <tr key={f}><td>{f}</td>
            <td><input className="inp" style={{ minHeight: 34, width: 120 }} disabled={!editable} value={vals[f]?.comision ?? ''} placeholder="sin cargar"
              onChange={(e) => setVals({ ...vals, [f]: { ...(vals[f] || {}), comision: e.target.value } })} /></td>
            <td><input className="inp" style={{ minHeight: 34, width: 100 }} disabled={!editable} value={vals[f]?.tolerancia ?? 0.05}
              onChange={(e) => setVals({ ...vals, [f]: { ...(vals[f] || {}), tolerancia: e.target.value } })} /></td>
            <td>{editable && <button className="btn ghost sm" onClick={() => guardar(f)}>Guardar</button>}</td></tr>))}</tbody></table></div>
      <p className="note" style={{ marginTop: 10 }}>{editable ? msg : 'Solo el Admin puede modificar las tasas.'}</p>
    </div>
  )
}
