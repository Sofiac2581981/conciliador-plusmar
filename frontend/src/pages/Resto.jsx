import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha, money, num, pct } from '../format.js'
import { BarRows, Cargando, ErrorBox, Kpi, LineChart, Maxi, Pager, useAsync } from '../components/ui.jsx'

const CANALES = ['Sitios PLUSMAR', 'Canales UNIBUS', 'Agencias y otros', 'Sin canal'] // v22: Ticket Online va dentro de Canales UNIBUS

export default function Resto({ rango, user }) {
  const [tab, setTab] = useState('resto')
  return (
    <>
      <div className="tabs">
        <button className={'btn sm ' + (tab === 'resto' ? '' : 'ghost')} onClick={() => setTab('resto')}>Resto de la venta</button>
        <button className={'btn sm ' + (tab === 'medios' ? '' : 'ghost')} onClick={() => setTab('medios')}>Medios de pago</button>
      </div>
      {tab === 'resto' ? <Venta rango={rango} user={user} /> : <Medios user={user} />}
    </>
  )
}

function Venta({ rango, user }) {
  const [f, setF] = useState({ alcance: 'resto', medio: '', estado: '', q: '', canal: '' })
  const [qTmp, setQTmp] = useState('')
  const [pagina, setPagina] = useState(1)
  const d = useAsync(() => api.resto({ ...rango, ...f, pagina, por_pagina: 50 }), [rango.desde, rango.hasta, f.alcance, f.medio, f.estado, f.q, f.canal, pagina])
  useEffect(() => setPagina(1), [rango.desde, rango.hasta, f.alcance, f.medio, f.estado, f.q, f.canal])
  if (d.loading && !d.data) return <Cargando />
  if (d.error) return <ErrorBox msg={d.error} />
  const t = d.data.totales
  const alcanceLbl = { resto: 'Resto (no conciliado)', todo: 'Toda la venta', conciliado: 'Solo conciliado' }
  return (
    <>
      <p className="note">Toda la venta de PLUSMAR del rango (por fecha de venta), separada en lo que pasa por la conciliación Payway y el <b>resto</b>: Mercado Pago, efectivo y otros medios. Qué medios se concilian se define en la solapa Medios de pago.</p>
      <div className="grid g4">
        <Kpi hero k="Venta total PLUSMAR" v={money(t.importe)} s={`${num(t.boletos)} boletos · ${num(t.ordenes)} órdenes`} />
        <Kpi k="Pasa por la conciliación" v={money(t.conciliado)} cls="ok" s={`${num(t.boletos_conciliado)} boletos`} />
        <Kpi k="Resto de la venta" v={money(t.resto)} cls="c2" s={`${num(t.boletos_resto)} boletos · ${pct(t.pct_resto)} del total`} />
        <Kpi k="Datos al" v={d.data.cargado_en ? fecha(d.data.cargado_en) : 'sin cargar'} s="se actualiza con la sincronización de las 04:00" />
      </div>
      <div className="card"><Maxi /><h2>Venta por canal</h2><p className="note">Por dónde se vendió el boleto. Clic en un canal para filtrar toda la pantalla{f.canal ? ` (filtrado: ${f.canal})` : ''}.</p>
        <BarRows items={d.data.por_canal} valueKey="importe" labelFn={(i) => i.canal}
          colorFn={(i) => (i.canal === f.canal ? 'f-ok' : 'f-c1')}
          onClick={(i) => setF({ ...f, canal: f.canal === i.canal ? '' : i.canal })} />
      </div>
      <div className="grid g2">
        <div className="card"><Maxi /><h2>Venta por medio de pago</h2><p className="note">Clic en un medio para filtrar la tabla.</p>
          <BarRows items={d.data.por_medio} valueKey="importe" labelFn={(i) => (i.visible === 0 ? `${i.medio} · fuera del alcance PLUSMAR` : i.medio)}
            colorFn={(i) => (i.conciliado ? 'f-ok' : 'f-c2')}
            onClick={(i) => setF({ ...f, medio: f.medio === i.medio ? '' : i.medio, alcance: 'todo' })} />
          <p className="note" style={{ marginTop: 10 }}><span style={{ color: 'var(--ok-t)' }}>●</span> se concilia &nbsp; <span style={{ color: 'var(--c2-hi)' }}>●</span> resto</p>
        </div>
        <div className="card"><Maxi /><h2>Conciliado y resto por día</h2>
          <LineChart series={[
            { name: 'Conciliado', color: 'var(--ok)', points: d.data.diario.map((x) => ({ x: x.fecha, y: x.conciliado })) },
            { name: 'Resto', color: 'var(--c2)', points: d.data.diario.map((x) => ({ x: x.fecha, y: x.resto })) }
          ]} />
        </div>
      </div>
      <div className="card"><Maxi />
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: 12 }}>
          <div className="filters" style={{ margin: 0, padding: 0, border: 0, background: 'none' }}>
            <label>Ver<select className="inp" value={f.alcance} onChange={(e) => setF({ ...f, alcance: e.target.value })}>
              {Object.entries(alcanceLbl).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
            <label>Canal<select className="inp" value={f.canal} onChange={(e) => setF({ ...f, canal: e.target.value })}>
              <option value="">Todos</option>{CANALES.map((c) => <option key={c}>{c}</option>)}</select></label>
            <label>Medio<select className="inp" value={f.medio} onChange={(e) => setF({ ...f, medio: e.target.value })}>
              <option value="">Todos</option>{d.data.por_medio.map((m) => <option key={m.medio} value={m.medio}>{m.medio}</option>)}</select></label>
            <label>Estado<select className="inp" value={f.estado} onChange={(e) => setF({ ...f, estado: e.target.value })}>
              <option value="">Todos</option><option>Venta</option><option>Devolucion</option><option>Anulacion</option></select></label>
            <label>Buscar<input className="inp" style={{ width: 240 }} placeholder="Localizador, orden, boleto, autorización" value={qTmp}
              onChange={(e) => setQTmp(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && setF({ ...f, q: qTmp })} /></label>
            <button className="btn ghost sm" onClick={() => setF({ ...f, q: qTmp })}>Buscar</button>
            {(f.medio || f.estado || f.q || f.canal || f.alcance !== 'resto') && <button className="btn ghost sm" onClick={() => { setF({ alcance: 'resto', medio: '', estado: '', q: '', canal: '' }); setQTmp('') }}>Limpiar filtros</button>}
          </div>
          {user.rol !== 'consulta' && <a className="btn sm" style={{ display: 'inline-flex', alignItems: 'center', textDecoration: 'none' }}
            href={api.restoUrl({ ...rango, ...f })}>Exportar a Excel (CSV)</a>}
        </div>
        <div className="grid g4" style={{ marginBottom: 12 }}>
          {d.data.por_estado.map((e) => <Kpi key={e.estado} k={`${e.estado} · ${alcanceLbl[f.alcance].toLowerCase()}`} v={money(e.importe)} s={`${num(e.boletos)} boletos`} />)}
        </div>
        <div className="tscroll">
          <table>
            <thead><tr><th>Fecha</th><th>Estado</th><th>Canal</th><th>Medio</th><th>Localizador</th><th>Boleto</th><th>Origen</th><th>Destino</th><th>Servicio</th>
              <th className="num">Original</th><th className="num">Descuento</th><th className="num">Service</th><th className="num">Cobrado</th><th>Tarjeta</th><th>Transp.</th></tr></thead>
            <tbody>{d.data.filas.map((r) => (
              <tr key={r.idUnicoAmph}>
                <td>{fecha(r.fechaVenta)}</td><td>{r.estadoTicket}</td><td title={r.entroPorDescripcion || ""}>{r.canal || "Sin canal"}</td><td><span className="tag mu">{r.medio}</span></td>
                <td className="mono">{r.localizador || r.orderIdgral}</td><td className="mono">{r.boleto}</td>
                <td>{r.denOrigen}</td><td>{r.denDestino}</td><td>{fecha(r.fechaServicio)}</td>
                <td className="num">{money(r.importeOrig)}</td><td className="num">{money(r.importeDescuento)}</td>
                <td className="num">{money(r.importeServiceCharge)}</td><td className="num">{money(r.importeCobrado)}</td>
                <td className="mono">{r.NroTarj || '—'}</td><td className="mono">{r.idTransportista}</td>
              </tr>))}</tbody>
          </table>
          {!d.data.filas.length && <div className="empty">No hay boletos con estos filtros</div>}
        </div>
        <Pager total={d.data.total} pagina={pagina} porPagina={50} onPage={setPagina} />
      </div>
    </>
  )
}

function Medios({ user }) {
  const [lista, setLista] = useState(null)
  const [msg, setMsg] = useState('')
  const cargar = () => api.medios().then(setLista).catch((e) => setMsg(e.message))
  useEffect(() => { cargar() }, [])
  const cambiar = async (m) => {
    if (!window.confirm(`${m.conciliado ? 'Sacar' : 'Pasar'} "${m.medio}" ${m.conciliado ? 'de la conciliación (va al resto)' : 'a la conciliación (sale del resto)'}?`)) return
    try { await api.guardarMedio({ medio: m.medio, conciliado: !m.conciliado }); cargar() } catch (e) { setMsg(e.message) }
  }
  if (!lista) return msg ? <ErrorBox msg={msg} /> : <Cargando />
  return (
    <div className="card"><Maxi /><h2>Medios de pago de la venta de PLUSMAR</h2>
      <p className="note">Cada medio es la combinación de comercio y forma de pago; en Decidir se separan Naranja, American Express y Cabal porque no las liquida Payway. La marca es <b>automática</b>: en cada sincronización se mide qué porcentaje de la venta de cada medio aparece de verdad en la conciliación (columna "En conciliación") y si es 50 % o más queda como conciliado. Si el Admin cambia una marca a mano, se respeta. Cuando se sume la conciliación de Mercado Pago, se marca "Sin comercio · MP PLU" como conciliado.</p>
      <div className="tscroll"><table><thead><tr><th>Medio</th><th>Comercio</th><th>Forma de pago</th><th className="num">Boletos</th><th className="num">En conciliación</th><th>Primera venta</th><th>Última venta</th><th>Estado</th><th></th></tr></thead>
        <tbody>{lista.map((m) => (
          <tr key={m.medio}><td>{m.medio}</td><td>{m.comercio || '—'}</td><td>{m.formaPago || '—'}</td><td className="num">{num(m.boletos)}</td>
            <td className="num">{m.cobertura == null ? '—' : `${String(m.cobertura).replace('.', ',')} %`}</td>
            <td>{fecha(m.primera_vez)}</td><td>{fecha(m.ultima_venta)}</td>
            <td><span className={'tag ' + (m.conciliado ? 'ok' : 'c2')}>{m.conciliado ? 'Se concilia' : 'Resto'}</span>{m.actualizado_por && m.actualizado_por !== 'automatico' ? <span className="note" style={{ marginLeft: 6 }}>manual</span> : null}</td>
            <td>{user.rol === 'admin' && <button className="btn ghost sm" onClick={() => cambiar(m)}>{m.conciliado ? 'Pasar al resto' : 'Marcar conciliado'}</button>}</td></tr>))}</tbody></table>
        {!lista.length && <div className="empty">Todavía no se cargó la venta. Se carga en la próxima sincronización.</div>}</div>
      <p className="note" style={{ marginTop: 10 }}>{user.rol === 'admin' ? msg : 'Solo el Admin puede cambiar esta configuración.'}</p>
    </div>
  )
}
