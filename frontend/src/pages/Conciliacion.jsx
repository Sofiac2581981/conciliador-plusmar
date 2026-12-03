import React, { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { BUCKETS, ESTADO_LABEL, estadoClase, fecha, money, num, pct, visible } from '../format.js'
import { BarRows, Cargando, ErrorBox, Kpi, LineChart, Pager, useAsync, Maxi } from '../components/ui.jsx'
import { CasoPanel } from './Casos.jsx'
import { CFG } from '../cfg.js'
import ContactModal from '../components/ContactModal.jsx'

const colorEstado = (e) => ({ ok: 'f-ok', warn: 'f-warn', bad: 'f-bad', c2: 'f-c2' }[estadoClase(e)] || 'f-mu')
const colorPago = (e) => (e === 'Pagado' ? 'f-ok' : e === 'Pendiente de pago' ? 'f-warn' : 'f-bad')

const CANALES = ['Sitios PLUSMAR', 'Canales UNIBUS', 'Agencias y otros', 'Sin canal'] // v22: Ticket Online va dentro de Canales UNIBUS

// v36: leyenda de las tarjetas de la justificación que separan devoluciones de ventas
const MOTIVO_LEYENDA = {
  SOLO_VENTA: 'Ventas en el sistema que Payway no informó',
  DEVOL_PEND_PAYWAY: 'Devueltas en ventas, Payway todavía no las procesó',
  SOLO_PAYWAY: 'Cobros de Payway sin venta en el sistema',
  DEVOL_SIN_VENTA: 'Devueltas por Payway, no figuran en ventas',
  TEMPORAL: 'Se compensan con movimientos de otras fechas',
  PEND_PRESENTACION: 'Payway todavía no la presentó; está dentro del plazo normal',
  DEVOL_EN_PLAZO: 'Devueltas en ventas hace poco; Payway todavía no las procesó',
}

export default function Conciliacion({ rango, user, irA, irFecha }) {
  const [f, setF] = useState({ estado: '', estado_pago: '', tipo: '', q: '', ticket: '', motivo: '' })
  const [qTmp, setQTmp] = useState('')
  const [pagina, setPagina] = useState(1)
  const [sel, setSel] = useState(null)
  const [canal, setCanal] = useState('')
  const [contact, setContact] = useState(null) // v37: revisión para Contact Center
  const tablaRef = useRef(null)
  const aTabla = () => setTimeout(() => tablaRef.current && tablaRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' }), 80)
  // aplica un filtro a la tabla y baja hasta ella, así el clic se ve
  const filtrar = (cambios) => { setF({ ...f, ...cambios }); setPagina(1); aTabla() }
  // v39: el clic en una tarjeta de la justificación deja SOLO ese filtro (sin búsqueda, tipo ni estado previos) y vuelve
  // a la página 1, así la tabla muestra exactamente las operaciones que suman el importe de la tarjeta
  const filtrarMotivo = (m) => { setF({ estado: '', estado_pago: '', tipo: '', q: '', ticket: '', motivo: f.motivo === m ? '' : m }); setQTmp(''); setPagina(1); aTabla() }
  const limpiar = () => { setF({ estado: '', estado_pago: '', tipo: '', q: '', ticket: '', motivo: '' }); setQTmp('') }
  const k = useAsync(() => api.kpis({ ...rango, canal }), [rango.desde, rango.hasta, canal])
  const d = useAsync(() => api.detalle({ ...rango, ...f, canal, pagina, por_pagina: 50 }), [rango.desde, rango.hasta, f.estado, f.estado_pago, f.tipo, f.q, f.ticket, f.motivo, canal, pagina])
  useEffect(() => setPagina(1), [rango.desde, rango.hasta, f.estado, f.estado_pago, f.tipo, f.q, f.ticket, f.motivo, canal])
  const puedeExportar = user.rol !== 'consulta'
  const [expTodas, setExpTodas] = useState(false)   // v48: exportación con todas las columnas o solo las esenciales
  const t = k.data && k.data.totales

  return (
    <>
      {CFG.mod_ventas && (
      <div className="canalbar">
        <span className="note" style={{ margin: 0 }}>Canal de venta</span>
        {['', ...CANALES].map((c) => (
          <button key={c || 'todos'} type="button" className={'chip' + (canal === c ? ' on' : '')} onClick={() => setCanal(c)}>{c || 'Todos'}</button>))}
        {canal && <span className="note" style={{ margin: 0 }}>Indicadores, gráficos, tabla y exportación muestran solo las órdenes vendidas por {canal}.</span>}
      </div>)}
      {k.loading && !k.data ? <Cargando /> : k.error ? <ErrorBox msg={k.error} /> : t && (
        <div className={k.loading ? 'recargando' : ''}>
          {k.loading && <div className="recargando-aviso"><span className="spinner" /> Actualizando{canal ? ` para ${canal}` : ''}…</div>}
          {/* v31 (pedido del contador): venta vs Payway, diferencia neta justificada y apertura del Importe Payway */}
          <div className="grid g2">
            <Kpi hero k="Venta bruta" v={money(t.venta_bruta)} s={`${num(t.operaciones)} operaciones · ${num(t.boletos)} boletos`}
              onClick={() => { limpiar(); aTabla() }} ayuda="Ver todas las operaciones en la tabla" />
            <Kpi k="Importe Payway" v={money(t.importe_payway)} s="lo que Payway informó para estas operaciones (cobrado + pendiente)" />
          </div>
          <div className="grid g2">
            <Kpi k="Diferencia neta" v={money(t.diferencia_neta)} cls={Math.abs(t.diferencia_neta || 0) < 0.005 ? 'ok' : 'c2'}
              s={`Importe Payway − Venta bruta${Math.abs(t.diferencia_explicada || 0) >= 0.005 ? ` · explicada ${money(t.diferencia_explicada)} · a analizar ${money(t.diferencia_a_analizar)}` : ''}`} />
            <div className="card"><Maxi />
              <h2>Justificación de la diferencia neta</h2>
              <p className="note">Suma total: <b>{money(t.justificacion_suma)}</b>{Math.abs((t.justificacion_suma || 0) - (t.diferencia_neta || 0)) < 0.005 ? ' · igual a la diferencia neta' : ' · no cierra, revisar'}. Clic para ver las operaciones.</p>
              {(t.justificacion || []).length === 0 ? <div className="empty">Sin diferencia: la venta y Payway coinciden</div> : (
                <div className="grid g2" style={{ gap: 10 }}>
                  {t.justificacion.map((j) => (
                    <div key={j.motivo} className="justif">
                      <Kpi k={j.concepto + (j.explicado ? ' ✓' : '')} v={money(j.importe)}
                        cls={j.explicado ? 'ok' : (j.motivo === 'SIN_DATOS_PAYWAY' ? 'warn' : '')}
                        s={`${num(j.operaciones)} operaciones · ${j.explicado ? (['TEMPORAL', 'PEND_PRESENTACION', 'DEVOL_EN_PLAZO'].includes(j.motivo) ? MOTIVO_LEYENDA[j.motivo] : 'explicada, no se analiza') : (MOTIVO_LEYENDA[j.motivo] || ESTADO_LABEL[j.estado] || (j.motivo === 'SIN_DATOS_PAYWAY' ? 'Payway no informa esta tarjeta: controlar por otra vía' : j.motivo))}`}
                        onClick={() => filtrarMotivo(j.motivo)} activo={f.motivo === j.motivo}
                        ayuda="Ver estas operaciones en la tabla" />
                      {j.motivo === 'SOLO_PAYWAY' && user.rol !== 'consulta' && (
                        <button className="btn ghost sm" style={{ marginTop: 6 }} title="Enviar estas operaciones a Contact Center para que las revisen"
                          onClick={(e) => { e.stopPropagation(); setContact({ desde: rango.desde, hasta: rango.hasta, canal }) }}>Revisión para Contact</button>)}
                      {(j.fechas || []).length > 0 && irFecha && (
                        <div className="justif-fechas">{j.motivo === 'VENTA_OTRA_FECHA' ? 'La venta está el' : 'La devolución está el'}{' '}
                          {j.fechas.map((x) => <button key={x} className="btn sm" onClick={() => irFecha(x)} title="Ir a esa fecha">{fecha(x)}</button>)}
                        </div>)}
                    </div>))}
                </div>)}
            </div>
          </div>
          <div className="card"><Maxi />
            <h2>Apertura de Importe Payway</h2>
            <p className="note">Suma: <b>{money((t.cobrado || 0) + (t.pendiente || 0) + (t.payway_otros || 0))}</b> · igual al Importe Payway.</p>
            <div className={'grid ' + (Math.abs(t.payway_otros || 0) >= 0.005 ? 'g3' : 'g2')} style={{ gap: 10 }}>
              <Kpi k="Cobrado (pagado por Payway)" v={money(t.cobrado)} cls="ok" s={pct(t.pct_cobrado) + ' del Importe Payway'}
                onClick={() => filtrar({ estado_pago: f.estado_pago === 'Pagado' ? '' : 'Pagado' })} activo={f.estado_pago === 'Pagado'} ayuda="Ver lo cobrado" />
              <Kpi k="Pendiente de pago" v={money(t.pendiente)} cls="warn" s={pct(t.pct_pendiente) + ' del Importe Payway'}
                onClick={() => filtrar({ estado_pago: f.estado_pago === 'Pendiente de pago' ? '' : 'Pendiente de pago' })} activo={f.estado_pago === 'Pendiente de pago'} ayuda="Ver lo pendiente de pago" />
              {Math.abs(t.payway_otros || 0) >= 0.005 && <Kpi k="Otros estados de pago" v={money(t.payway_otros)}
                s={(t.payway_otros_detalle || []).map((x) => `${x.estado} ${money(x.importe)}`).join(' · ')} />}
            </div>
          </div>
          <div className="grid g4">
            <Kpi k="Conciliado" v={pct(t.pct_conciliado, 2)} cls="ok"
              s={`${num(t.ops_conciliadas)} de ${num(t.operaciones)} operaciones (${pct(t.pct_operaciones_conciliadas, 1)}) · ${money(t.conciliado)}`}
              onClick={() => filtrar({ estado: f.estado === 'CONCILIA' ? '' : 'CONCILIA' })} activo={f.estado === 'CONCILIA'} ayuda="Ver las operaciones conciliadas" />
            <Kpi k="Sin presentación" v={money(t.sin_presentacion)} cls="bad" s="venta que Payway todavía no presentó"
              onClick={() => filtrar({ estado_pago: f.estado_pago === 'Sin presentación' ? '' : 'Sin presentación' })} activo={f.estado_pago === 'Sin presentación'} ayuda="Ver las ventas que Payway todavía no presentó" />
            {CFG.mod_contracargos && <Kpi k="Valores en revisión" v={money(t.en_revision || 0)} cls="warn" s={`${num(t.en_revision_casos || 0)} informados por Payway en el rango · ver detalle`}
              onClick={irA ? () => irA('casos', 'revision') : undefined} ayuda="Abrir el detalle en Casos y reclamos" />}
            <Kpi k="Plazo de cobro" v={k.data.plazo.promedio != null ? `${String(k.data.plazo.promedio).replace('.', ',')} días` : '—'} s={k.data.plazo.maximo != null ? `máximo ${num(k.data.plazo.maximo)} días` : ''} />
          </div>
          <div className="grid g2">
            {CFG.mod_ventas && <div className="card"><Maxi /><h2>Venta por canal</h2><p className="note">Clic en un canal para filtrar toda la pantalla.</p>
              <BarRows items={k.data.por_canal || []} valueKey="venta" labelFn={(i) => i.canal}
                colorFn={(i) => (i.canal === canal ? 'f-ok' : 'f-c1')}
                onClick={(i) => setCanal(canal === i.canal ? '' : i.canal)} />
            </div>}
            <div className="card"><Maxi /><h2>Venta e importe Payway por día</h2>
              <LineChart height={220} series={[
                { name: 'Venta', color: 'var(--c1)', points: k.data.diario.map((x) => ({ x: x.fecha, y: x.venta })) },
                { name: 'Payway', color: 'var(--ok)', points: k.data.diario.map((x) => ({ x: x.fecha, y: x.payway })) }
              ]} />
            </div>
          </div>
          <div className="grid g3">
            <div className="card"><Maxi /><h2>Estado de conciliación</h2><p className="note">Clic para filtrar la tabla</p>
              <BarRows items={k.data.por_estado} valueKey="operaciones" fmt={num}
                labelFn={(i) => ESTADO_LABEL[i.estado] || i.estado} colorFn={(i) => colorEstado(i.estado)}
                onClick={(i) => filtrar({ estado: f.estado === i.estado ? '' : i.estado })} />
            </div>
            <div className="card"><Maxi /><h2>Estado de pago</h2><p className="note">Importe Payway de cada estado (en “Sin presentación”, la venta). Clic para filtrar la tabla</p>
              <BarRows items={k.data.por_pago.map((i) => ({ ...i, valor: i.estado === 'Sin presentación' ? i.importe_cobrado : i.importe_payway }))} valueKey="valor"
                labelFn={(i) => (i.estado || '(sin dato)') + (i.estado === 'Sin presentación' ? ' (venta)' : '')} colorFn={(i) => colorPago(i.estado)}
                onClick={(i) => filtrar({ estado_pago: f.estado_pago === i.estado ? '' : i.estado })} />
            </div>
            <div className="card"><Maxi /><h2>Estado del ticket</h2><p className="note">Clic para filtrar la tabla</p>
              <BarRows items={k.data.por_ticket} valueKey="operaciones" fmt={num} labelFn={(i) => visible(i.estado)}
                colorFn={(i) => (/contracargo/i.test(i.estado) ? 'f-warn' : /devol/i.test(i.estado) ? 'f-c2' : 'f-c1')}
                onClick={(i) => i.estado && filtrar({ ticket: f.ticket === i.estado ? '' : i.estado })} />
            </div>
          </div>
        </div>
      )}

      <div className="card" ref={tablaRef} style={{ scrollMarginTop: 16 }}><Maxi />
        {(f.estado || f.estado_pago || f.ticket || f.tipo || f.q || f.motivo || canal) && (
          <div className="filtro-activo">
            <b>Filtrando la tabla:</b>
            {canal && <span className="chip on" onClick={() => setCanal('')}>Canal: {canal} ✕</span>}
            {f.estado && <span className="chip on" onClick={() => setF({ ...f, estado: '' })}>Conciliación: {ESTADO_LABEL[f.estado] || f.estado} ✕</span>}
            {f.motivo && <span className="chip on" onClick={() => setF({ ...f, motivo: '' })}>Justificación: {((t && t.justificacion) || []).find((j) => j.motivo === f.motivo)?.concepto || f.motivo} ✕</span>}
            {f.estado_pago && <span className="chip on" onClick={() => setF({ ...f, estado_pago: '' })}>Pago: {f.estado_pago} ✕</span>}
            {f.ticket && <span className="chip on" onClick={() => setF({ ...f, ticket: '' })}>Ticket: {visible(f.ticket)} ✕</span>}
            {f.tipo && <span className="chip on" onClick={() => setF({ ...f, tipo: '' })}>Tipo: {f.tipo} ✕</span>}
            {f.q && <span className="chip on" onClick={() => { setF({ ...f, q: '' }); setQTmp('') }}>Búsqueda: {f.q} ✕</span>}
            {d.loading ? <span className="note" style={{ margin: 0 }}><span className="spinner" /> Filtrando…</span>
              : d.data && <span className="note" style={{ margin: 0 }}>{num(d.data.total)} renglones</span>}
            {f.motivo && !d.loading && d.data && d.data.totales && (() => {
              const j = ((t && t.justificacion) || []).find((x) => x.motivo === f.motivo)
              const dif = d.data.totales.diferencia
              const igual = j && Math.abs((dif || 0) - (j.importe || 0)) < 0.01
              return <span className={'tag ' + (igual ? 'ok' : 'warn')} style={{ whiteSpace: 'normal' }}>Payway − venta de estos renglones: {money(dif)}{j ? (igual ? ' · igual a la tarjeta' : ` · la tarjeta dice ${money(j.importe)}`) : ''}</span>
            })()}
          </div>)}
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: 12 }}>
          <div className="filters" style={{ margin: 0, padding: 0, border: 0, background: 'none' }}>
            <label>Buscar<input className="inp" placeholder="Localizador, orden, boleto, autorización, liquidación" value={qTmp}
              onChange={(e) => setQTmp(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && setF({ ...f, q: qTmp })} style={{ width: 320 }} /></label>
            <label>Conciliación<select className="inp" value={f.estado} onChange={(e) => setF({ ...f, estado: e.target.value })}>
              <option value="">Todos</option>{Object.entries(ESTADO_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
            <label>Pago<select className="inp" value={f.estado_pago} onChange={(e) => setF({ ...f, estado_pago: e.target.value })}>
              <option value="">Todos</option><option>Pagado</option><option>Pendiente de pago</option><option>Sin presentación</option></select></label>
            <label>Tipo<select className="inp" value={f.tipo} onChange={(e) => setF({ ...f, tipo: e.target.value })}>
              <option value="">Todos</option><option>Venta</option><option>Devolucion</option></select></label>
            <button className="btn ghost sm" onClick={() => setF({ ...f, q: qTmp })}>Buscar</button>
            {(f.estado || f.estado_pago || f.tipo || f.q || f.ticket || f.motivo) && <button className="btn ghost sm" onClick={limpiar}>Limpiar filtros</button>}
          </div>
          {puedeExportar && <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <a className="btn sm" style={{ display: 'inline-flex', alignItems: 'center', textDecoration: 'none' }}
              href={api.exportarUrl({ ...rango, ...f, canal, ...(expTodas ? { columnas: 'todas' } : {}) })}>Exportar a Excel (CSV)</a>
            <label className="note" style={{ margin: 0 }} title="Sin marcar: solo las columnas esenciales"><input type="checkbox" checked={expTodas} onChange={(e) => setExpTodas(e.target.checked)} /> Todas las columnas</label>
          </span>}
        </div>
        {d.loading && !d.data ? <Cargando /> : d.error ? <ErrorBox msg={d.error} /> : d.data && (
          <>
            <div className="tscroll" style={d.loading ? { opacity: 0.4, pointerEvents: 'none', transition: 'opacity .15s' } : { transition: 'opacity .15s' }} aria-busy={d.loading}>
              <table>
                <thead><tr>
                  <th>Fecha</th><th>Tipo</th><th>Localizador</th><th>Boleto</th><th>Tarjeta</th><th>Aut.</th>
                  <th className="num">Cobrado</th><th className="num">Payway</th><th className="num" title="Importe Payway − venta de la operación (en su primera fila)">Payway − venta</th>
                  <th>Conciliación</th><th>Pago</th><th>Fecha pago</th><th>Liquidación</th><th>Plazo</th>
                </tr></thead>
                <tbody>
                  {d.data.filas.map((r) => (
                    <tr key={r.id_conciliacion} className="clk" onClick={() => setSel(r)}>
                      <td>{fecha(r.fechaVenta || r.fecha_compra_payway)}</td>
                      <td>{r.tipo_operacion}</td>
                      <td className="mono">{r.localizador || r.orderIdgral}</td>
                      <td className="mono">{r.Boletos || '—'}</td>
                      <td className="mono">{r.NroTarj || r.tarjeta_payway || '—'}</td>
                      <td className="mono">{r.autTarj || r.autorizacion_payway || '—'}</td>
                      <td className="num">{money(r.importeCobrado)}</td>
                      <td className="num">{money(r.importe_payway)}</td>
                      <td className="num">{r.dif_operacion == null ? '' : money(r.dif_operacion)}</td>
                      <td><span className={'tag ' + estadoClase(r.estado_conciliacion)}>{ESTADO_LABEL[r.estado_conciliacion] || r.estado_conciliacion}</span></td>
                      <td><span className={'tag ' + (r.estado_pago === 'Pagado' ? 'ok' : r.estado_pago === 'Pendiente de pago' ? 'warn' : 'bad')}>{r.estado_pago || '—'}</span></td>
                      <td>{fecha(r.fecha_de_pago)}</td>
                      <td className="mono">{r.nro_liq || '—'}</td>
                      <td>{BUCKETS[r.bucket_cobro] || '—'}</td>
                    </tr>
                  ))}
                </tbody>
                {d.data.totales && d.data.filas.length > 0 && (
                  <tfoot><tr className="totales">
                    <td colSpan={6}><b>Total</b> · {num(d.data.totales.filas)} renglones · {num(d.data.totales.operaciones)} operaciones{d.data.total > d.data.filas.length ? ' (todas las páginas)' : ''}</td>
                    <td className="num"><b>{money(d.data.totales.cobrado)}</b></td>
                    <td className="num"><b>{money(d.data.totales.payway)}</b></td>
                    <td className="num"><b>{money(d.data.totales.diferencia)}</b></td>
                    <td colSpan={5} />
                  </tr></tfoot>)}
              </table>
              {!d.data.filas.length && <div className="empty">No hay renglones con estos filtros</div>}
            </div>
            <Pager total={d.data.total} pagina={pagina} porPagina={50} onPage={setPagina} />
          </>
        )}
      </div>
      {sel && <Detalle fila={sel} user={user} onClose={() => setSel(null)} />}
      {contact && <ContactModal params={contact} onClose={() => setContact(null)} />}
    </>
  )
}

function Detalle({ fila, user, onClose }) {
  const key = `${fila.orderIdgral}|${fila.tipo_operacion || ''}|${fila.Boletos || 'P'}`
  const h = useAsync(() => api.historial(key), [key])
  const [cv, setCv] = useState(0)
  const caso = useAsync(() => api.casoPorOperacion(fila.orderIdgral, fila.tipo_operacion || ''), [key, cv])
  const [motivo, setMotivo] = useState(ESTADO_LABEL[fila.estado_conciliacion] || fila.estado_conciliacion || '')
  const [err, setErr] = useState('')
  const abrir = async () => {
    setErr('')
    try {
      await api.crearCaso({ orderIdgral: fila.orderIdgral, tipo_operacion: fila.tipo_operacion || '', localizador: fila.localizador || '', motivo, importe: fila.importeCobrado ?? fila.importe_payway })
      setCv(cv + 1)
    } catch (e) { setErr(e.message) }
  }
  const [contact, setContact] = useState(false) // v37
  const paraContact = fila.estado_conciliacion === 'SOLO_PAYWAY' && fila.tipo_operacion === 'Venta' && user.rol !== 'consulta'
  const campos = Object.entries(fila).filter(([, v]) => v !== null && v !== '')
  return (
    <>
      <div className="drawer-bg" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Detalle de la operación">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <h2 style={{ margin: 0 }}>Operación {fila.localizador || fila.orderIdgral}</h2>
          <button className="btn ghost sm" onClick={onClose}>Cerrar</button>
        </div>
        <div className="card" style={{ marginBottom: 16 }}>
          <h2>Caso de seguimiento</h2>
          {caso.loading ? <Cargando /> : caso.data && caso.data.caso
            ? <CasoPanel caso={caso.data.caso} notas={caso.data.notas} user={user} onCambio={() => setCv(cv + 1)} />
            : user.rol === 'consulta' ? <p className="note">Esta operación no tiene caso abierto.</p> : (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <input className="inp" style={{ flex: 1, minWidth: 200 }} value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Motivo" />
                <button className="btn sm" onClick={abrir}>Abrir caso</button>
                <span className="err">{err}</span>
              </div>)}
        </div>
        {paraContact && (
          <div className="card" style={{ marginBottom: 16 }}>
            <h2>Revisión para Contact Center</h2>
            <p className="note">Payway cobró esta operación y no hay venta en el sistema. Se puede enviar a Contact Center para que la revisen; queda registrado en el caso.</p>
            <button className="btn sm" onClick={() => setContact(true)}>Revisión para Contact</button>
          </div>)}
        {contact && <ContactModal params={{ orderIdgral: fila.orderIdgral }} onClose={() => { setContact(false); setCv(cv + 1) }} />}
        <div className="kv">{campos.map(([k, v]) => <React.Fragment key={k}><div>{visible(k)}</div><div className="mono">{String(visible(v))}</div></React.Fragment>)}</div>
        <h2 style={{ marginTop: 22 }}>Historial de cambios</h2>
        {h.loading ? <Cargando /> : h.data && h.data.length ? (
          <div className="tscroll"><table><thead><tr><th>Detectado</th><th>Campo</th><th>Antes</th><th>Ahora</th></tr></thead>
            <tbody>{h.data.map((c) => <tr key={c.id}><td>{fecha(c.detectado_en)}</td><td>{c.campo}</td><td>{visible(c.valor_anterior) || '—'}</td><td>{visible(c.valor_nuevo) || '—'}</td></tr>)}</tbody></table></div>
        ) : <p className="note">Sin cambios registrados desde que se guarda el historial.</p>}
      </aside>
    </>
  )
}
