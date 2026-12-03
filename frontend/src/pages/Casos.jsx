import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha, money, num } from '../format.js'
import { Cargando, ErrorBox, Kpi, Maxi } from '../components/ui.jsx'
import { CFG } from '../cfg.js'

const EST = ['Pendiente', 'En reclamo', 'Resuelto']
const clase = (e) => (e === 'Resuelto' ? 'ok' : e === 'En reclamo' ? 'c2' : 'warn')

export default function Casos({ rango, user, tabInicial }) {
  const [tab, setTab] = useState(tabInicial === 'revision' && !CFG.mod_contracargos ? 'casos' : (tabInicial || 'casos'))
  return (
    <>
      <div className="tabs">
        <button className={'btn sm ' + (tab === 'casos' ? '' : 'ghost')} onClick={() => setTab('casos')}>Casos</button>
        {CFG.mod_contracargos && <button className={'btn sm ' + (tab === 'revision' ? '' : 'ghost')} onClick={() => setTab('revision')}>Valores en revisión</button>}
        {user.rol !== 'consulta' && <button className={'btn sm ' + (tab === 'reclamo' ? '' : 'ghost')} onClick={() => setTab('reclamo')}>Reclamo a Payway</button>}
      </div>
      {tab === 'casos' && <ListaCasos user={user} />}
      {tab === 'revision' && CFG.mod_contracargos && <Revision user={user} onIrCasos={() => setTab('casos')} />}
      {tab === 'reclamo' && <Reclamo rango={rango} />}
    </>
  )
}

const CRUCE = { orden: ['ok', 'Por número de orden'], tid: ['ok', 'Por TID'], tarjeta: ['c2', 'Por tarjeta y autorización'], tarjeta_importe: ['c2', 'Por tarjeta, importe y fecha'], tarjeta_fecha: ['warn', 'Por tarjeta y fecha (verificar)'], sin_cruce: ['mu', 'Venta fuera del período guardado o no encontrada'] }

function Revision({ user, onIrCasos }) {
  const [por, setPor] = useState('presentacion')
  const [desde, setDesde] = useState(() => { const d = new Date(); d.setDate(d.getDate() - 179); return d.toISOString().slice(0, 10) })
  const [hasta, setHasta] = useState(() => new Date().toISOString().slice(0, 10))
  const [v, setV] = useState(0)
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { setD(null); api.valoresRevision({ desde, hasta, por }).then(setD).catch((e) => setErr(e.message)) }, [desde, hasta, por, v])
  const abrir = async (c) => {
    try {
      await api.crearCaso({ orderIdgral: c.orden_resuelta || ('PAYWAY-' + c.id_Presentadas), tipo_operacion: 'Venta', localizador: c.localizador || '',
        motivo: `Valor en revisión informado por Payway el ${fecha(c.fecha_pres)}`, importe: c.importe })
      setV(v + 1)
    } catch (e) { setErr(e.message) }
  }
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Cargando />
  const t = d.totales
  return (
    <>
      <p className="note">Valores en revisión que informa Payway para {CFG.empresa_nombre}: operaciones que el titular de la tarjeta desconoció ante su banco. Las devoluciones reales vienen aparte. Cada caso se cruza con la venta original por número de orden, por TID o por tarjeta y autorización.</p>
      <div className="filters">
        <label>Fecha según<select className="inp" value={por} onChange={(e) => setPor(e.target.value)}>
          <option value="presentacion">Fecha en que lo informó Payway</option><option value="compra">Fecha de la venta</option></select></label>
        <label>Desde<input className="inp" type="date" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
        <label>Hasta<input className="inp" type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} /></label>
        <span className="note" style={{ margin: '0 0 8px' }}>Datos de Payway del {fecha(d.datos.desde)} al {fecha(d.datos.hasta)}</span>
      </div>
      <div className="grid g4">
        <Kpi hero k="Valores en revisión" v={money(t.importe)} cls="warn" s={`${num(t.casos)} casos`} />
        <Kpi k="Con la venta identificada" v={num(t.con_venta)} cls="ok" />
        <Kpi k="Sin venta encontrada" v={num(t.sin_cruce)} cls={t.sin_cruce ? 'warn' : 'ok'} s="revisar con Payway" />
        <Kpi k="Último informado por Payway" v={fecha(d.datos.hasta)} s={d.por_mes.length ? `Por mes: ${d.por_mes.map((m) => `${m.mes.slice(5)}/${m.mes.slice(2, 4)} ${m.casos}`).join(' · ')}` : ''} />
      </div>
      <div className="card"><Maxi /><h2>Detalle de valores en revisión</h2>
        <div className="tscroll"><table><thead><tr><th>Informado</th><th>Venta</th><th>Localizador / orden</th><th>Tarjeta</th><th>Aut.</th><th className="num">Importe</th><th>Cruce</th><th>Caso</th></tr></thead>
          <tbody>{d.filas.map((c) => (
            <tr key={c.id_Presentadas}><td>{fecha(c.fecha_pres)}</td><td>{fecha(c.fecha_compra)}</td>
              <td className="mono">{c.localizador || c.orden_resuelta || '—'}</td><td className="mono">{c.tarjeta || '—'}</td><td className="mono">{c.autorizacion || '—'}</td>
              <td className="num">{money(c.importe)}</td><td><span className={'tag ' + CRUCE[c.cruce][0]}>{CRUCE[c.cruce][1]}</span></td>
              <td>{c.caso_id ? <button className="btn ghost sm" onClick={onIrCasos}>Caso #{c.caso_id}</button>
                : user.rol !== 'consulta' ? <button className="btn sm" onClick={() => abrir(c)}>Abrir caso</button> : '—'}</td></tr>))}</tbody></table>
          {!d.filas.length && <div className="empty">Sin valores en revisión en el rango</div>}</div>
      </div>
      {d.reintegros && d.reintegros.casos > 0 && (
        <div className="card"><Maxi /><h2>Reintegros por disputa ganada</h2>
          <p className="note">Payway devolvió el importe porque se ganó la disputa. No son valores en revisión y no suman al total de arriba. Total: <b>{money(d.reintegros.importe)}</b> · {num(d.reintegros.casos)} {d.reintegros.casos === 1 ? 'caso' : 'casos'}.</p>
          <div className="tscroll"><table><thead><tr><th>Informado</th><th>Venta</th><th>Localizador / orden</th><th>Tarjeta</th><th>Aut.</th><th className="num">Importe</th><th>Caso</th></tr></thead>
            <tbody>{d.reintegros.filas.map((c) => (
              <tr key={c.id_Presentadas}><td>{fecha(c.fecha_pres)}</td><td>{fecha(c.fecha_compra)}</td>
                <td className="mono">{c.localizador || c.orden_resuelta || '—'}</td><td className="mono">{c.tarjeta || '—'}</td><td className="mono">{c.autorizacion || '—'}</td>
                <td className="num">{money(c.importe)}</td>
                <td>{c.caso_id ? <button className="btn ghost sm" onClick={onIrCasos}>Caso #{c.caso_id}</button> : '—'}</td></tr>))}</tbody></table></div>
        </div>)}
    </>
  )
}

function ListaCasos({ user }) {
  const [filtro, setFiltro] = useState('')
  const [st, setSt] = useState({ loading: true })
  const [sel, setSel] = useState(null)
  const cargar = () => api.casos({ estado: filtro }).then((data) => setSt({ data })).catch((e) => setSt({ error: e.message }))
  useEffect(() => { cargar() }, [filtro])
  if (st.loading) return <Cargando />
  if (st.error) return <ErrorBox msg={st.error} />
  const c = Object.fromEntries(st.data.conteo.map((x) => [x.estado, x]))
  return (
    <>
      <div className="grid g4">
        {EST.map((e) => (
          <div key={e} onClick={() => setFiltro(filtro === e ? '' : e)} style={{ cursor: 'pointer' }}>
            <Kpi k={e + (filtro === e ? ' · filtrando' : '')} v={num(c[e]?.n || 0)} cls={clase(e) === 'ok' ? 'ok' : clase(e)} s={money(c[e]?.importe || 0)} hero={filtro === e} />
          </div>
        ))}
      </div>
      <div className="card"><Maxi /><h2>Casos {filtro && `· ${filtro}`}</h2>
        <p className="note">Los casos se abren desde el detalle de una operación en Conciliación (botón "Abrir caso"). Clic en un caso para ver su historial y actualizarlo.</p>
        <div className="tscroll"><table><thead><tr><th>#</th><th>Localizador</th><th>Tipo</th><th>Motivo</th><th className="num">Importe</th><th>Estado</th><th>Responsable</th><th>Actualizado</th></tr></thead>
          <tbody>{st.data.filas.map((r) => (
            <tr key={r.id} className="clk" onClick={() => setSel(r.id)}><td className="mono">{r.id}</td><td className="mono">{r.localizador || r.orderIdgral}</td><td>{r.tipo_operacion}</td>
              <td style={{ whiteSpace: 'normal', maxWidth: 280 }}>{r.motivo}</td><td className="num">{money(r.importe)}</td>
              <td><span className={'tag ' + clase(r.estado)}>{r.estado}</span></td><td>{r.responsable}</td><td>{fecha(r.actualizado_en)}</td></tr>))}</tbody></table>
          {!st.data.filas.length && <div className="empty">No hay casos {filtro && 'en este estado'}</div>}</div>
      </div>
      {sel && <CasoDrawer id={sel} user={user} onClose={() => { setSel(null); cargar() }} />}
    </>
  )
}

export function CasoPanel({ caso, notas, user, onCambio }) {
  const [estado, setEstado] = useState(caso.estado)
  const [resp, setResp] = useState(caso.responsable || '')
  const [nota, setNota] = useState('')
  const [msg, setMsg] = useState('')
  const [rpor, setRpor] = useState(caso.resuelto_por || '')
  const puede = user.rol !== 'consulta'
  const guardar = async () => {
    setMsg('')
    try { await api.editarCaso(caso.id, { estado, responsable: resp, nota, resuelto_por: estado === 'Resuelto' ? rpor : '' }); setNota(''); onCambio && onCambio() } catch (e) { setMsg(e.message) }
  }
  return (
    <>
      <div className="kv" style={{ marginBottom: 12 }}>
        <div>Caso</div><div className="mono">#{caso.id} · abierto {fecha(caso.creado_en)} por {caso.creado_por}</div>
        <div>Motivo</div><div>{caso.motivo || '—'}</div>
        <div>Importe</div><div className="mono">{money(caso.importe)}</div>
        {caso.resuelto_por && <><div>Resuelto por</div><div>{caso.resuelto_por}</div></>}
      </div>
      {puede && (
        <div style={{ display: 'grid', gap: 8, marginBottom: 12 }}>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <select className="inp" style={{ width: 170 }} value={estado} onChange={(e) => setEstado(e.target.value)}>{EST.map((e) => <option key={e}>{e}</option>)}</select>
            <input className="inp" style={{ flex: 1, minWidth: 140 }} placeholder="Responsable del seguimiento" value={resp} onChange={(e) => setResp(e.target.value)} />
            {estado === 'Resuelto' && (
              <select className="inp" style={{ width: 200 }} value={rpor} onChange={(e) => setRpor(e.target.value)} title="Quién decidió la resolución (no siempre es quien respondió)">
                <option value="">Resuelto por…</option>{(CFG.resueltos_por || []).map((x) => <option key={x}>{x}</option>)}</select>)}
          </div>
          <textarea className="inp" style={{ minHeight: 70, padding: 10 }} placeholder="Nota (qué se hizo, respuesta de Payway…)" value={nota} onChange={(e) => setNota(e.target.value)} />
          <button className="btn sm" style={{ justifySelf: 'start' }} onClick={guardar}>Guardar</button>
          <span className="err">{msg}</span>
        </div>
      )}
      <div className="tscroll"><table><thead><tr><th>Fecha</th><th>Usuario</th><th>Estado</th><th>Nota</th></tr></thead>
        <tbody>{notas.map((n) => <tr key={n.id}><td>{fecha(n.fecha)}</td><td>{n.usuario}</td><td><span className={'tag ' + clase(n.estado)}>{n.estado}</span></td><td style={{ whiteSpace: 'normal' }}>{n.texto}</td></tr>)}</tbody></table></div>
    </>
  )
}

function CasoDrawer({ id, user, onClose }) {
  const [d, setD] = useState(null)
  const cargar = () => api.caso(id).then(setD)
  useEffect(() => { cargar() }, [id])
  return (
    <>
      <div className="drawer-bg" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Caso">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <h2 style={{ margin: 0 }}>Caso {d ? (d.caso.localizador || d.caso.orderIdgral) : ''}</h2>
          <button className="btn ghost sm" onClick={onClose}>Cerrar</button>
        </div>
        {!d ? <Cargando /> : <CasoPanel caso={d.caso} notas={d.notas} user={user} onCambio={cargar} />}
      </aside>
    </>
  )
}

function Reclamo({ rango }) {
  const [tipo, setTipo] = useState('no_presentadas')
  const [dias, setDias] = useState(3)
  const [desde, setDesde] = useState(() => { const d = new Date(); d.setDate(d.getDate() - 179); return d.toISOString().slice(0, 10) })
  const [hasta, setHasta] = useState(rango.hasta)
  const [r, setR] = useState(null)
  const [err, setErr] = useState('')
  const [copiado, setCopiado] = useState(false)
  useEffect(() => { setR(null); setErr(''); api.reclamo({ tipo, dias_min: dias, desde, hasta }).then(setR).catch((e) => setErr(e.message)) }, [tipo, dias, desde, hasta])
  const copiar = async () => { try { await navigator.clipboard.writeText(r.texto); setCopiado(true); setTimeout(() => setCopiado(false), 2000) } catch { /* sin portapapeles */ } }
  return (
    <>
      <div className="filters">
        <label>Qué reclamar<select className="inp" value={tipo} onChange={(e) => setTipo(e.target.value)}>
          <option value="no_presentadas">Ventas no presentadas</option><option value="diferencias">Operaciones con diferencias</option></select></label>
        {tipo === 'no_presentadas' && <label>Con más de (días)<input className="inp" type="number" min="0" max="180" value={dias} onChange={(e) => setDias(Number(e.target.value) || 0)} style={{ width: 90 }} /></label>}
        <label>Desde<input className="inp" type="date" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
        <label>Hasta<input className="inp" type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} /></label>
      </div>
      {err ? <ErrorBox msg={err} /> : !r ? <Cargando /> : (
        <div className="grid g2">
          <div className="card"><Maxi /><h2>{num(r.operaciones)} operaciones · {money(r.total)}</h2>
            <p className="note">{num(r.boletos)} boletos. El archivo trae fecha, localizador, boleto, tarjeta enmascarada, autorización, cupón, terminal, cuotas e importe.</p>
            <a className="btn" style={{ display: 'inline-flex', alignItems: 'center', textDecoration: 'none' }} href={api.reclamoUrl({ tipo, dias_min: dias, desde, hasta })}>Descargar archivo para Payway (CSV)</a>
            <div className="tscroll" style={{ marginTop: 12, maxHeight: 320 }}><table><thead><tr><th>Fecha</th><th>Localizador</th><th>Aut.</th><th className="num">Importe</th><th className="num">Días</th></tr></thead>
              <tbody>{r.muestra.map((m, i) => <tr key={i}><td>{fecha(m.fecha_venta)}</td><td className="mono">{m.localizador}</td><td className="mono">{m.autorizacion || '—'}</td><td className="num">{money(m.importe)}</td><td className="num">{m.dias_sin_presentar}</td></tr>)}</tbody></table></div>
            {r.boletos > 20 && <p className="note">Se muestran los primeros 20; el archivo trae todos.</p>}
          </div>
          <div className="card"><Maxi /><h2>Texto del mail</h2>
            <textarea className="inp" readOnly value={r.texto} style={{ minHeight: 280, padding: 12, fontSize: 13 }} />
            <button className="btn ghost sm" style={{ marginTop: 10 }} onClick={copiar}>{copiado ? 'Copiado' : 'Copiar texto'}</button>
          </div>
        </div>
      )}
    </>
  )
}
