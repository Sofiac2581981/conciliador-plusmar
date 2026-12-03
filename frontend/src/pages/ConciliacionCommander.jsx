import React, { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { CFG } from '../cfg.js'
import { fecha, money, num } from '../format.js'
import { BarRows, Cargando, ErrorBox, Kpi, LineChart, Maxi, Pager, useAsync } from '../components/ui.jsx'
import { leerArchivoCommander } from '../commander.js'

// v41: Conciliación Commander — venta de Plusmar contra los reportes del Commander. Módulo aparte de la conciliación de
// tarjetas (Payway): su propio período, sus reportes, su botón Conciliar, su resultado guardado y su historial.
export const CANAL = { comun: 'Común (VEB)', web: 'Web Plusmar', app: 'App Plusmar' }
const TIPO = { venta: 'Venta', anulacion: 'Anulación', devolucion: 'Devolución' }
const ESTADO = {
  CONCILIA: 'Conciliado', ANULADO_CMD: 'Vendido y anulado en el Commander', DESCUENTO: 'Descuento en el Commander', RETENCION: 'Retención en anulación o devolución',
  DIF_IMPORTE: 'Diferencia de importe', SOLO_COMMANDER: 'Solo en el Commander', SOLO_BASE: 'Solo en nuestra base', DUPLICADO: 'Duplicado'
}
const LEYENDA = {
  ANULADO_CMD: 'Vendido y anulado o devuelto en el Commander dentro del período; suma cero y no pasa por nuestra base',
  DESCUENTO: 'Venta con descuento: el Commander informa el importe ya descontado',
  RETENCION: 'El Commander devuelve menos que el importe del boleto (retención)',
  DIF_IMPORTE: 'Está en los dos con otro importe',
  SOLO_COMMANDER: 'Emitidos en el Commander, no están en nuestra base',
  SOLO_BASE: 'Están en nuestra base, no en el Commander',
  DUPLICADO: 'El boleto aparece más de una vez del mismo lado'
}
const claseEstado = (e) => ({ CONCILIA: 'ok', ANULADO_CMD: 'ok', DESCUENTO: 'ok', RETENCION: 'ok', DIF_IMPORTE: 'bad', SOLO_COMMANDER: 'c2', SOLO_BASE: 'warn', DUPLICADO: 'bad' }[e] || 'mu')
const iso = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
const hace = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return iso(d) }
const lunes = () => { const d = new Date(); const w = (d.getDay() + 6) % 7; d.setDate(d.getDate() - w); return iso(d) }
const dm = (f) => (f ? `${f.slice(8, 10)}/${f.slice(5, 7)}/${f.slice(0, 4)}` : '')
const textoPeriodo = (d, h) => (d === h ? `el ${dm(d)}` : `del ${dm(d)} al ${dm(h)}`)

export default function ConciliacionCommander({ user }) {
  const [tmp, setTmp] = useState({ desde: hace(1), hasta: hace(1) })
  const [per, setPer] = useState({ desde: hace(1), hasta: hace(1) })
  const [ver, setVer] = useState(0)
  const [concSel, setConcSel] = useState(null) // conciliación abierta desde el historial
  const opera = user.rol === 'admin' || user.rol === 'supervisor'
  const fijar = (r) => { setTmp(r); setPer(r); setConcSel(null) }
  const aplicar = () => { if (tmp.desde && tmp.hasta && tmp.desde <= tmp.hasta) fijar(tmp) }
  const est = useAsync(() => api.cmdPeriodo(per), [per.desde, per.hasta, ver])
  const hist = useAsync(() => api.cmdHistorial(), [ver])
  const refrescar = () => setVer(ver + 1)
  const conc = concSel || (est.data && est.data.ultima && est.data.ultima_con_detalle ? est.data.ultima : null)
  return (
    <>
      <div className="filters">
        <label>Desde<input className="inp" type="date" value={tmp.desde} max={tmp.hasta} onChange={(e) => setTmp({ ...tmp, desde: e.target.value })} /></label>
        <label>Hasta<input className="inp" type="date" value={tmp.hasta} min={tmp.desde} onChange={(e) => setTmp({ ...tmp, hasta: e.target.value })} /></label>
        <button className="btn sm" onClick={aplicar}>Aplicar</button>
        <button className="btn ghost sm" onClick={() => fijar({ desde: hace(1), hasta: hace(1) })}>Ayer</button>
        <button className="btn ghost sm" onClick={() => fijar({ desde: hace(2), hasta: hace(1) })}>Últimos 2 días</button>
        <button className="btn ghost sm" onClick={() => fijar({ desde: lunes(), hasta: hace(0) })}>Esta semana</button>
        <span className="note" style={{ margin: '0 0 8px' }}>El mismo período que exportaste del Commander</span>
      </div>
      {est.loading && !est.data ? <Cargando /> : est.error ? <ErrorBox msg={est.error} /> : (
        <>
          <Paso1 x={est.data} opera={opera} onCambio={refrescar} />
          <Paso2 x={est.data} opera={opera} onConciliado={() => { setConcSel(null); refrescar() }} />
        </>
      )}
      {hist.data && hist.data.historial.length > 0 && (
        <Historial filas={hist.data.historial} actual={conc && conc.id} retencion={hist.data.retencion_dias} esAdmin={user.rol === 'admin'}
          onBorrado={() => { setConcSel(null); refrescar() }}
          onAbrir={(h) => { setTmp({ desde: h.desde, hasta: h.hasta }); setPer({ desde: h.desde, hasta: h.hasta }); setConcSel(h) }} />
      )}
      {user.rol !== 'externo' && <Estadisticas ver={ver} />}
      {conc && <Resultado key={conc.id + '|' + ver} conc={conc} user={user} esUltima={!!(est.data && est.data.ultima && est.data.ultima.id === conc.id)} esperados={est.data ? est.data.esperados.length : 0} />}
    </>
  )
}

// ---------------------------------------------------------------- paso 1: reportes del período
function Paso1({ x, opera, onCambio }) {
  const [msg, setMsg] = useState('')
  const borrar = async (r) => {
    if (!window.confirm(`¿Borrar el reporte ${r.empresa} · ${r.agencia} de este período? Los comentarios no se borran.`)) return
    try { await api.cmdReporteBorrar(r.id); onCambio() } catch (e) { setMsg(e.message) }
  }
  const cargados = x.esperados.filter((e) => e.cargado).length
  // v49: al abrir el período, los casilleros vacíos se completan solos desde la base (sin pisar lo subido por Excel).
  // Lo que la base no tiene queda marcado para subirlo por Excel hasta completar el 100%.
  const [auto, setAuto] = useState(null)
  const hecho = useRef('')
  const faltan = x.esperados.filter((e) => !e.cargado)
  useEffect(() => {
    const clave = x.desde + '|' + x.hasta
    if (!opera || !CFG.commander_tabla_base || !faltan.length || hecho.current === clave) return
    hecho.current = clave
    setAuto({ cargando: true })
    api.cmdTraerBase({ desde: x.desde, hasta: x.hasta, reemplazar_excel: false })
      .then((r) => { setAuto(r); if (r.cargados) onCambio() })
      .catch((e) => setAuto({ error: e.message }))
  }, [x.desde, x.hasta, faltan.length, opera])
  const deBase = x.esperados.filter((e) => e.cargado && e.cargado.origen === 'base').length
  const conError = (auto && auto.resultados ? auto.resultados.filter((r) => r.estado === 'error') : [])
  return (
    <div className="card"><Maxi />
      <h2><span className="paso">1</span> Reportes del Commander · {textoPeriodo(x.desde, x.hasta)} · {cargados} de {x.esperados.length}</h2>
      <div className="grid g5">
        {x.esperados.map((e) => (
          <div key={e.empresa + e.canal} className={'kpi' + (e.cargado ? '' : ' faltante')} title={e.cargado ? `Cargado por ${e.cargado.cargado_por} el ${fecha(e.cargado.cargado_en)} · ${e.cargado.archivo}` : 'Falta cargar'}>
            <div className="k"><span style={{ display: 'inline-block', width: 8, height: 8, borderRadius: '50%', marginRight: 6, background: e.cargado ? 'var(--ok)' : 'var(--warn)' }} />{e.empresa} · {CANAL[e.canal]}</div>
            <div className={'v ' + (e.cargado ? 'ok' : 'warn')} style={{ fontSize: 18 }}>{e.cargado ? `✓ ${money(e.cargado.pasajes)}` : 'Falta'}</div>
            {e.cargado && <div className="s">{e.cargado.origen === 'base' ? 'desde la base' : 'desde Excel'} · {num(e.cargado.lineas)} renglones · liq. {e.cargado.nro} · {e.cargado.agencia} · {fecha(e.cargado.cargado_en)}
              {opera && <> · <a href="#" onClick={(ev) => { ev.preventDefault(); borrar(e.cargado) }}>borrar</a></>}</div>}
          </div>))}
      </div>
      {auto && auto.cargando && <p className="note">Buscando en la base los reportes que faltan…</p>}
      {auto && auto.error && <p className="err">No se pudo leer la base: {auto.error}. Los reportes se pueden subir por Excel.</p>}
      {/* v50: semáforo del período. Verde: los 10 pools; amarillo: faltan (se concilian solo los completos); rojo: la base trajo datos que no pasan los controles */}
      {(() => {
        const color = conError.length ? 'var(--danger)' : faltan.length ? 'var(--warn)' : 'var(--ok)'
        return (
          <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start', margin: '10px 0', padding: '10px 12px', border: '1px solid ' + color, borderRadius: 10 }}>
            <span style={{ width: 16, height: 16, borderRadius: '50%', background: color, boxShadow: '0 0 10px ' + color, flex: '0 0 auto', marginTop: 2 }} />
            <div>
              {faltan.length === 0
                ? <><b>Completo: están los {x.esperados.length} reportes</b> ({deBase} desde la base y {x.esperados.length - deBase} desde Excel). Se concilian todos los pools.</>
                : <><b>Faltan {faltan.length} de {x.esperados.length} reportes:</b> {faltan.map((e) => `${e.empresa} · ${CANAL[e.canal]}`).join(' · ')}.
                    <div className="note" style={{ margin: '4px 0 0' }}>{CFG.commander_tabla_base ? 'No están en la base todavía: subilos por Excel (abajo). ' : 'Subilos por Excel (abajo). '}Si conciliás así, esos pools quedan afuera (no dan diferencias): se concilian solo los {x.esperados.length - faltan.length} completos.</div></>}
              {conError.length > 0 && <div style={{ marginTop: 4, color: 'var(--danger)' }}>En la base hay datos que no pasan los controles y no se cargaron: {conError.map((r) => `${r.empresa} · ${r.agencia}: ${r.detalle}`).join(' · ')}</div>}
            </div>
          </div>)
      })()}
      {x.otros_reportes.length > 0 && <p className="note">También hay reportes fuera de la lista esperada: {x.otros_reportes.map((r) => `${r.empresa} · ${r.agencia}`).join(', ')}.</p>}
      {msg && <p className="err">{msg}</p>}
      {opera && CFG.commander_tabla_base && <TraerBase desde={x.desde} hasta={x.hasta} onListo={onCambio} />}
      {opera && <Carga desde={x.desde} hasta={x.hasta} onListo={onCambio} />}
    </div>
  )
}

// v45: traer los reportes del período desde la base (tabla del Commander). Convive con la carga de Excel: lo que no esté en la
// base se sigue subiendo con Excel, y un reporte subido desde Excel no se reemplaza salvo que se marque la opción.
function TraerBase({ desde, hasta, onListo }) {
  const [busy, setBusy] = useState(false)
  const [reemplazar, setReemplazar] = useState(false)
  const [res, setRes] = useState(null)
  const [msg, setMsg] = useState('')
  const traer = async () => {
    setBusy(true); setMsg(''); setRes(null)
    try {
      const r = await api.cmdTraerBase({ desde, hasta, reemplazar_excel: reemplazar })
      setRes(r)
      if (r.cargados) onListo()
    } catch (e) { setMsg(e.message) } finally { setBusy(false) }
  }
  const TXT = { cargado: 'Cargado', omitido: 'Se dejó el del Excel', error: 'No se cargó' }
  return (
    <div className="card" style={{ marginTop: 12 }}>
      <h3 style={{ margin: '0 0 6px' }}>Traer de la base</h3>
      <p className="note">Busca en la base ({CFG.commander_tabla_base}) los reportes del Commander de este período y los carga en los casilleros, con los mismos controles que el Excel (que los renglones sumen el Total Liquidación y que las fechas caigan en el período). Lo que no esté en la base se sigue subiendo con Excel.</p>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
        <button className="btn sm" disabled={busy} onClick={traer}>{busy ? 'Leyendo la base…' : 'Traer de la base'}</button>
        <label className="note" style={{ margin: 0 }}><input type="checkbox" checked={reemplazar} onChange={(e) => setReemplazar(e.target.checked)} /> Reemplazar también los que ya están cargados desde Excel</label>
      </div>
      {msg && <p className="err">{msg}</p>}
      {res && (res.resultados.length === 0 ? <p className="note">{res.mensaje}</p> : (
        <div className="tscroll" style={{ marginTop: 8 }}><table>
          <thead><tr><th>Empresa</th><th>Agencia</th><th>Canal</th><th>Liquidación</th><th className="right">Renglones</th><th className="right">Pasajes</th><th className="right">Total</th><th>Resultado</th></tr></thead>
          <tbody>{res.resultados.map((r) => (
            <tr key={r.empresa + r.agencia}><td>{r.empresa}</td><td>{r.agencia}</td><td>{CANAL[r.canal] || r.canal || '—'}</td><td className="mono">{(r.liquidaciones || []).join(', ')}</td>
              <td className="right mono">{num(r.renglones)}</td><td className="right mono">{r.pasajes != null ? money(r.pasajes) : '—'}</td><td className="right mono">{r.total != null ? money(r.total) : '—'}</td>
              <td><span className={'tag ' + (r.estado === 'cargado' ? 'ok' : r.estado === 'omitido' ? 'c1' : 'bad')}>{TXT[r.estado] || r.estado}</span> <span className="note" style={{ margin: 0 }}>{r.detalle}</span></td></tr>))}</tbody></table></div>))}
    </div>
  )
}

function Carga({ desde, hasta, onListo }) {
  const [reportes, setReportes] = useState(null)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [avance, setAvance] = useState('')
  const input = useRef(null)
  const limpiar = () => { setReportes(null); if (input.current) input.current.value = '' }
  const leer = async (files) => {
    setMsg(''); setReportes(null)
    const todos = []
    try {
      for (const f of files) {
        if (f.size > 40 * 1024 * 1024) throw new Error(`${f.name}: el archivo es demasiado grande`)
        const reps = await leerArchivoCommander(await f.arrayBuffer())
        reps.forEach((r) => todos.push({ ...r, archivo: f.name }))
      }
      if (!todos.length) throw new Error('No encontré ningún "Detalle de Liquidación" del Commander en lo que elegiste')
      setReportes(todos)
    } catch (e) { setMsg(e.message) }
  }
  const okPie = (r) => r.pie.total_liquidacion !== null && Math.abs(r.control.total_lineas - r.pie.total_liquidacion) < 0.05
  const okFechas = (r) => (!r.control.desde || r.control.desde >= desde) && (!r.control.hasta || r.control.hasta <= hasta)
  const ok = (r) => okPie(r) && okFechas(r) && (CFG.commander_agencias || {})[r.agencia]
  const subir = async () => {
    setBusy(true); setMsg('')
    let n = 0
    try {
      for (const r of reportes) {
        setAvance(`Cargando ${r.empresa} · ${r.agencia} (${num(r.lineas.length)} renglones)…`)
        const ini = await api.cmdCargaIniciar({
          desde, hasta, archivo: r.archivo, hoja: r.hoja, empresa: r.empresa, agencia: r.agencia, nro: r.nro, ref: r.ref, cierre: r.cierre,
          lineas_esperadas: r.lineas.length, total_pie: r.pie.total_liquidacion, total_lineas: r.control.total_lineas,
          pasajes: r.control.pasajes, tasas: r.control.tasas, emisiones_pie: r.pie.emisiones, devoluciones_pie: r.pie.devoluciones,
          desde_lineas: r.control.desde, hasta_lineas: r.control.hasta
        })
        for (let i = 0; i < r.lineas.length; i += 2000) await api.cmdCargaLineas(ini.id, { lineas: r.lineas.slice(i, i + 2000) })
        await api.cmdCargaCerrar(ini.id)
        n++
      }
      setMsg(`Listo: ${n} reporte${n === 1 ? '' : 's'} cargado${n === 1 ? '' : 's'}. Ahora tocá Conciliar.`)
      limpiar(); onListo()
    } catch (e) { setMsg(`Se cargaron ${n} de ${reportes.length}. ${e.message}`); if (n) onListo() } finally { setBusy(false); setAvance('') }
  }
  return (
    <div style={{ marginTop: 14 }}>
      <p className="note">Subí los "Detalle de Liquidación" del Commander de <b>{textoPeriodo(desde, hasta)}</b>: el libro con todas las hojas o los archivos sueltos (.xlsx). Se reconocen solos por el encabezado. Volver a subir un reporte del mismo período lo reemplaza.</p>
      <input ref={input} className="inp" type="file" accept=".xlsx" multiple onChange={(e) => leer([...e.target.files])} disabled={busy} />
      {reportes && (
        <>
          <div className="tscroll" style={{ marginTop: 12 }}><table>
            <thead><tr><th>Hoja</th><th>Empresa</th><th>Agencia</th><th>Canal</th><th>Movimientos</th><th className="right">Renglones</th><th className="right">Pasajes</th><th className="right">Tasa de embarque</th><th>Control</th></tr></thead>
            <tbody>{reportes.map((r, i) => (
              <tr key={i}><td>{r.hoja}</td><td className="mono">{r.empresa}</td><td className="mono">{r.agencia}</td>
                <td>{CANAL[(CFG.commander_agencias || {})[r.agencia]] || '—'}</td>
                <td>{r.control.desde ? textoPeriodo(r.control.desde, r.control.hasta) : '—'}</td>
                <td className="right mono">{num(r.lineas.length)}</td><td className="right mono">{money(r.control.pasajes)}</td>
                <td className="right mono">{money(r.control.tasas)}</td>
                <td>{!okPie(r) ? <span className="tag bad">✗ no da el Total Liquidación</span>
                  : !okFechas(r) ? <span className="tag bad">✗ fechas fuera del período</span>
                    : !(CFG.commander_agencias || {})[r.agencia] ? <span className="tag bad">✗ agencia no configurada</span>
                      : <span className="tag ok">✓ suma {money(r.control.total_lineas)}</span>}</td></tr>))}
            </tbody></table></div>
          {!reportes.every(okFechas) && <p className="err">Hay reportes con movimientos fuera del período elegido ({textoPeriodo(desde, hasta)}). Revisá el período arriba o el archivo exportado.</p>}
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 12, flexWrap: 'wrap' }}>
            <button className="btn sm" disabled={busy || !reportes.every(ok)} onClick={subir}>{busy ? 'Cargando…' : `Cargar ${reportes.length} reporte${reportes.length === 1 ? '' : 's'}`}</button>
            <button className="btn ghost sm" disabled={busy} onClick={limpiar}>Cancelar</button>
            <span className="note" style={{ margin: 0 }}>{avance}</span>
          </div>
        </>
      )}
      {msg && <p className="note" style={{ marginTop: 10 }}><b>{msg}</b></p>}
    </div>
  )
}

// ---------------------------------------------------------------- paso 2: conciliar
function Paso2({ x, opera, onConciliado }) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const u = x.ultima
  const conciliar = async () => {
    setBusy(true); setMsg('')
    try { await api.cmdConciliar({ desde: x.desde, hasta: x.hasta }); onConciliado() } catch (e) { setMsg(e.message) } finally { setBusy(false) }
  }
  const hayReportes = x.reportes.length > 0
  const sinReporte = (x.esperados || []).filter((e) => !e.cargado)   // v50
  return (
    <div className="card"><Maxi />
      <h2><span className="paso">2</span> Conciliar · {textoPeriodo(x.desde, x.hasta)}</h2>
      <p className="note">Busca en nuestra base la venta de ese mismo período ({num(x.base_boletos_periodo)} boletos de las empresas configuradas) y la cruza contra los reportes cargados. El resultado queda guardado.</p>
      {x.base_incompleta && <p className="err">La venta guardada llega hasta el {dm(x.base_hasta)}: el período termina después y la venta todavía no está completa. Conviene conciliar después de la sincronización de la madrugada.</p>}
      {u ? (
        <div className={'ultima-conc' + (x.cambios.length ? ' cambios' : '')}>
          <div><b>Última conciliación:</b> {textoPeriodo(u.desde, u.hasta)} · conciliado el {fecha(u.fecha)} por {u.nombre || u.usuario} · {u.reportes} reportes · diferencia neta <b className="mono">{money(u.diferencia_neta)}</b></div>
          {x.cambios.length > 0 && <div style={{ marginTop: 6 }}><b>Hay cambios desde la última conciliación:</b> {x.cambios.join(' · ')}. Volvé a conciliar para ver el resultado actualizado.</div>}
        </div>
      ) : <p className="note">Este período todavía no se concilió.</p>}
      {x.reportes_eliminados && <p className="note">Los reportes de este período se borraron por antigüedad (más de {x.retencion_dias} días). La última conciliación se conserva; para volver a conciliarlo hay que cargar los reportes de nuevo.</p>}
      {opera && (
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 12, flexWrap: 'wrap' }}>
          <button className="btn" disabled={busy || !hayReportes} onClick={conciliar}>{busy ? 'Conciliando…' : u ? 'Volver a conciliar' : 'Conciliar'}</button>
          {!hayReportes && <span className="note" style={{ margin: 0 }}>Primero cargá los reportes del período.</span>}
          {hayReportes && sinReporte.length > 0 && <span className="note" style={{ margin: 0 }}>Se concilian solo los {x.esperados.length - sinReporte.length} pools con reporte. Quedan afuera, sin diferencias: {sinReporte.map((e) => `${e.empresa} · ${CANAL[e.canal]}`).join(' · ')}.</span>}
          {msg && <span className="err">{msg}</span>}
        </div>
      )}
    </div>
  )
}

function Historial({ filas, actual, onAbrir, retencion, esAdmin, onBorrado }) {
  const [abierto, setAbierto] = useState(false)
  const [msg, setMsg] = useState('')
  const lista = abierto ? filas : filas.slice(0, 5)
  const borrar = async (h, e) => {
    e.stopPropagation()
    if (!window.confirm(`¿Borrar la conciliación ${textoPeriodo(h.desde, h.hasta)} del ${fecha(h.fecha)}? Se borra su detalle y su resumen; los comentarios de los boletos no se tocan.`)) return
    setMsg('')
    try { await api.cmdConciliacionBorrar(h.id); onBorrado() } catch (err) { setMsg(err.message) }
  }
  return (
    <div className="card"><Maxi />
      <h2>Historial de conciliaciones</h2>
      <p className="note">Se guarda {retencion || 90} días: después se borran solas, salvo la última de cada período. El resumen de cada una queda en Estadísticas.{esAdmin ? ' El Admin puede borrar una anterior con el botón Borrar.' : ''}</p>
      {msg && <p className="err">{msg}</p>}
      <div className="tscroll"><table>
        <thead><tr><th>Período</th><th>Conciliado el</th><th>Por</th><th className="right">Reportes</th><th className="right">Boletos</th><th className="right">Con diferencia</th><th className="right">Diferencia neta</th><th /></tr></thead>
        <tbody>{lista.map((h) => (
          <tr key={h.id} className={h.con_detalle ? 'click' : ''} onClick={() => h.con_detalle && onAbrir(h)} style={h.id === actual ? { outline: '1px solid var(--c1)' } : null}>
            <td>{textoPeriodo(h.desde, h.hasta)}</td><td>{fecha(h.fecha)}</td><td>{h.nombre || h.usuario}</td>
            <td className="right mono">{h.reportes}</td><td className="right mono">{num(h.boletos)}</td><td className="right mono">{num(h.con_diferencia)}</td>
            <td className="right mono">{money(h.diferencia_neta)}</td>
            <td>{h.id === actual ? <span className="tag c1">viendo</span> : h.con_detalle ? <span className="note" style={{ margin: 0 }}>abrir</span> : <span className="note" style={{ margin: 0 }}>sin detalle</span>}
              {esAdmin && !h.es_ultima && <button type="button" className="btn ghost sm" style={{ marginLeft: 8 }} onClick={(e) => borrar(h, e)}>Borrar</button>}</td>
          </tr>))}</tbody></table></div>
      {filas.length > 5 && <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={() => setAbierto(!abierto)}>{abierto ? 'Ver menos' : `Ver las ${filas.length}`}</button>}
    </div>
  )
}

// ---------------------------------------------------------------- v44: estadísticas (trazabilidad)
const COLOR_POOL = ['#22d3ee', '#a78bfa', '#f472b6', '#34d399', '#fbbf24', '#60a5fa']
function Estadisticas({ ver }) {
  const d = useAsync(() => api.cmdEstadisticas(), [ver])
  if (d.loading && !d.data) return <Cargando />
  if (d.error) return <ErrorBox msg={d.error} />
  const x = d.data
  if (!x.total_conciliaciones) return null
  const ult = x.conciliaciones[0]
  return (
    <div className="card"><Maxi />
      <h2>Estadísticas de conciliación</h2>
      <p className="note">Resumen guardado de cada conciliación (se conserva aunque el detalle se borre a los {x.retencion_dias} días). Por pool se toma la conciliación vigente de cada período.</p>
      <div className="grid g3">
        <Kpi k="Conciliaciones hechas" v={num(x.total_conciliaciones)} s={ult ? `última: ${fecha(ult.fecha)} por ${ult.nombre || ult.usuario}` : ''} />
        <Kpi k="Cada cuánto se concilia" v={x.promedio_dias_entre == null ? '—' : `${String(x.promedio_dias_entre).replace('.', ',')} días`} s="promedio entre una conciliación y la siguiente" />
        <Kpi k="Pool con más diferencias" v={x.por_pool[0] ? x.por_pool[0].empresa : '—'} s={x.por_pool[0] ? `${String(x.por_pool[0].pct_diferencia).replace('.', ',')} % de movimientos con diferencia` : ''} />
      </div>
      <h3 style={{ margin: '16px 0 6px' }}>% de movimientos con diferencia por pool</h3>
      <BarRows items={x.por_pool} valueKey="pct_diferencia" labelFn={(p) => `${p.empresa} · ${num(p.con_diferencia)} de ${num(p.movimientos)}`}
        fmt={(v) => `${String(v).replace('.', ',')} %`} colorFn={(p) => (p.pct_diferencia >= 5 ? 'f-bad' : p.pct_diferencia >= 1 ? 'f-warn' : 'f-c1')} />
      <h3 style={{ margin: '16px 0 6px' }}>Importe a analizar por pool (fin de cada período)</h3>
      <LineChart series={x.serie.map((s, i) => ({ name: s.empresa, color: COLOR_POOL[i % COLOR_POOL.length], points: s.puntos }))} height={220} />
      <h3 style={{ margin: '16px 0 6px' }}>Conciliaciones</h3>
      <div className="tscroll"><table>
        <thead><tr><th>Conciliado el</th><th>Por</th><th>Período</th><th className="right">Días desde la anterior</th><th className="right">Con diferencia</th><th className="right">A analizar</th><th>Reglas</th></tr></thead>
        <tbody>{x.conciliaciones.map((c) => (
          <tr key={c.id}><td>{fecha(c.fecha)}</td><td>{c.nombre || c.usuario}</td><td>{textoPeriodo(c.desde, c.hasta)}</td>
            <td className="right mono">{c.dias_desde_anterior == null ? '—' : String(c.dias_desde_anterior).replace('.', ',')}</td>
            <td className="right mono">{num(c.con_diferencia)}</td><td className="right mono">{money(c.a_analizar)}</td><td className="mono">{c.reglas}</td></tr>))}</tbody></table></div>
    </div>
  )
}

// ---------------------------------------------------------------- paso 3: resultado guardado
function Resultado({ conc, user, esUltima, esperados }) {
  const vacio = { empresa: '', canal: '', tipo: '', estado: 'DIFERENCIAS', q: '', comentarios: '' }
  const [f, setF] = useState(vacio)
  const [qTmp, setQTmp] = useState('')
  const [pagina, setPagina] = useState(1)
  const [sel, setSel] = useState(null)
  const [ver, setVer] = useState(0)
  const tablaRef = useRef(null)
  const d = useAsync(() => api.cmdResultado({ id: conc.id, ...f, pagina, por_pagina: 50 }), [conc.id, f.empresa, f.canal, f.tipo, f.estado, f.q, f.comentarios, pagina, ver])
  const aTabla = () => setTimeout(() => tablaRef.current && tablaRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' }), 80)
  const filtrar = (c) => { setF({ ...f, ...c }); setPagina(1); aTabla() }
  const tarjeta = (estado) => { setF({ ...vacio, empresa: f.empresa, canal: f.canal, tipo: f.tipo, estado: f.estado === estado ? 'DIFERENCIAS' : estado }); setQTmp(''); setPagina(1); aTabla() }
  if (d.loading && !d.data) return <Cargando />
  if (d.error) return <ErrorBox msg={d.error} />
  const t = d.data.totales, det = d.data.detalle
  const opera = user.rol === 'admin' || user.rol === 'supervisor'
  const tj = t.justificacion.find((j) => j.estado === f.estado)
  return (
    <div className={d.loading ? 'recargando' : ''}>
      {d.loading && <div className="recargando-aviso"><span className="spinner" /> Actualizando…</div>}
      <div className="card"><Maxi />
        <h2><span className="paso">3</span> Resultado · {textoPeriodo(conc.desde, conc.hasta)}</h2>
        <p className="note">Conciliado el {fecha(conc.fecha)} por {conc.nombre || conc.usuario}{esUltima ? '' : ' · es una conciliación anterior del historial'}. {esperados > 0 && conc.reportes < esperados ? <b style={{ color: 'var(--warn)' }}>Conciliado con {conc.reportes} de {esperados} reportes: los pools sin reporte quedaron afuera.</b> : null} Commander: columna <b>a Caja</b> · nuestra base: <b>importe neto</b> (importeOrig − descuento en las ventas; importeOrig en anulaciones y devoluciones) · por empresa, boleto y tipo.</p>
        <div className="canalbar">
          <span className="note" style={{ margin: 0 }}>Empresa</span>
          {['', ...new Set((CFG.commander_esperados || []).map((e) => e.empresa))].map((e) => <button key={e || 't'} type="button" className={'chip' + (f.empresa === e ? ' on' : '')} onClick={() => filtrar({ empresa: e })}>{e || 'Todas'}</button>)}
          <span className="note" style={{ margin: '0 0 0 12px' }}>Canal</span>
          {['', 'comun', 'web', 'app'].map((c) => <button key={c || 't'} type="button" className={'chip' + (f.canal === c ? ' on' : '')} onClick={() => filtrar({ canal: c })}>{CANAL[c] || 'Todos'}</button>)}
          <span className="note" style={{ margin: '0 0 0 12px' }}>Tipo</span>
          {['', 'venta', 'anulacion', 'devolucion'].map((c) => <button key={c || 't'} type="button" className={'chip' + (f.tipo === c ? ' on' : '')} onClick={() => filtrar({ tipo: c })}>{TIPO[c] || 'Todos'}</button>)}
        </div>
      </div>
      <div className="grid g3">
        <Kpi hero k="Commander (a Caja)" v={money(t.commander)} s={`${num(t.boletos)} boletos del período`} />
        <Kpi hero k="Nuestra base (neto)" v={money(t.base)} s={`${num(t.conciliados)} conciliados · ${num(t.con_diferencia)} con diferencia${t.anulados_movimientos ? ` · ${num(t.anulados_movimientos)} vendidos y anulados en el Commander` : ''}`} />
        <Kpi hero k="Diferencia neta" v={money(t.diferencia_neta)} cls={Math.abs(t.diferencia_neta) < 0.01 ? 'ok' : 'bad'}
          s={`Commander − base · explicado ${money(t.explicado)} · a analizar ${money(t.diferencia_neta - t.explicado)}`} />
      </div>
      <div className="card"><Maxi />
        <h2>Justificación de la diferencia neta</h2>
        <p className="note">Suma total: <b>{money(t.justificacion_suma)}</b>{Math.abs(t.justificacion_suma - t.diferencia_neta) < 0.01 ? ' · igual a la diferencia neta' : ''}. Clic en una tarjeta para ver solo esos boletos; otro clic la saca.</p>
        <div className="grid g3">
          {t.justificacion.map((j) => (
            <Kpi key={j.estado} k={j.concepto + (j.explicado ? ' ✓' : '')} v={money(j.importe)} cls={j.explicado ? 'ok' : ''}
              s={`${num(j.boletos)} boletos${j.movimientos && j.movimientos !== j.boletos ? ` (${num(j.movimientos)} movimientos)` : ''} · ${LEYENDA[j.estado] || ''}`} onClick={() => tarjeta(j.estado)} activo={f.estado === j.estado} />))}
          {!t.justificacion.length && <div className="empty">Sin diferencias: todo conciliado.</div>}
        </div>
        {t.anulados_boletos > 0 && (
          <p className="note" style={{ marginTop: 10 }}>
            <b>No son diferencia:</b> {num(t.anulados_boletos)} boletos vendidos y anulados (o devueltos por el total) en el Commander dentro del período: suman cero y no pasan por nuestra base.{' '}
            <button type="button" className="btn ghost sm" onClick={() => tarjeta('ANULADO_CMD')}>{f.estado === 'ANULADO_CMD' ? 'Ocultar' : 'Ver'}</button>
          </p>)}
        <p className="note" style={{ marginTop: 10 }}>Tasa de embarque (aparte, no suma a la diferencia): Commander {money(t.tasa_commander)} · nuestra base {money(t.tasa_base)} · diferencia {money((t.tasa_commander || 0) - (t.tasa_base || 0))}</p>
      </div>
      <div className="card" ref={tablaRef}><Maxi />
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', justifyContent: 'space-between' }}>
          <h2 style={{ margin: 0 }}>Boletos {f.estado === 'DIFERENCIAS' ? 'con diferencia' : f.estado ? `· ${ESTADO[f.estado]}` : '· todos'}</h2>
          <span style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <select className="inp" value={f.estado} onChange={(e) => filtrar({ estado: e.target.value })}>
              <option value="DIFERENCIAS">Con diferencia</option><option value="">Todos</option>
              {Object.entries(ESTADO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            <select className="inp" value={f.comentarios} onChange={(e) => filtrar({ comentarios: e.target.value })}>
              <option value="">Con y sin comentarios</option><option value="con">Con comentarios</option><option value="abiertos">Comentarios abiertos</option>
            </select>
            <form onSubmit={(e) => { e.preventDefault(); filtrar({ q: qTmp }) }} style={{ display: 'flex', gap: 6 }}>
              <input className="inp" placeholder="Boleto, orden o localizador" value={qTmp} onChange={(e) => setQTmp(e.target.value)} />
              <button className="btn sm" type="submit">Buscar</button>
            </form>
            {opera && <a className="btn ghost sm" href={api.cmdExportarUrl({ id: conc.id, ...f })}>Exportar CSV</a>}
          </span>
        </div>
        <p className="note">{num(det.total)} boletos · Commander {money(det.suma_commander)} · base {money(det.suma_base)} · <b>Commander − base de estos renglones: {money(det.suma_dif)}</b>
          {tj && !f.q && !f.comentarios && Math.abs(det.suma_dif - tj.importe) < 0.01 ? ' · igual a la tarjeta' : ''}</p>
        <div className="tscroll"><table>
          <thead><tr><th>Empresa</th><th>Canal</th><th>Tipo</th><th>Boleto</th><th>Fecha</th><th>Medio</th><th className="right">a Caja</th><th className="right">Base (neto)</th><th className="right">Commander − base</th><th>Estado</th><th>Comentarios</th></tr></thead>
          <tbody>
            {det.filas.map((r) => (
              <tr key={r.empresa + r.boleto + r.tipo} className="click" onClick={() => setSel(r)}>
                <td className="mono">{r.empresa}</td><td>{CANAL[r.canal]}{r.canal_base && r.canal_commander && r.canal_base !== r.canal_commander ? <span className="tag warn" title={`En nuestra base es ${CANAL[r.canal_base]}`}>canal distinto</span> : null}</td>
                <td>{TIPO[r.tipo]}</td><td className="mono">{r.boleto}</td><td>{fecha(r.fecha)}</td><td className="mono">{r.medio || '—'}</td>
                <td className="right mono">{money(r.a_caja)}</td><td className="right mono">{money(r.importe_orig)}</td>
                <td className={'right mono ' + (Math.abs(r.dif) >= 0.005 ? 'bad' : '')}>{money(r.dif)}</td>
                <td><span className={'tag ' + claseEstado(r.estado)}>{ESTADO[r.estado]}</span></td>
                <td>{r.comentarios ? <span className={'tag ' + (r.hilo_estado === 'resuelto' ? 'ok' : 'warn')}>{r.comentarios} · {r.hilo_estado === 'resuelto' ? `resuelto${r.resuelto_por ? ' (' + r.resuelto_por + ')' : ''}` : 'abierto'}</span> : '—'}</td>
              </tr>))}
            {!det.filas.length && <tr><td colSpan={11}><div className="empty">Sin boletos para estos filtros</div></td></tr>}
          </tbody>
          {det.total > 0 && <tfoot><tr><td colSpan={6}><b>Total de lo filtrado ({num(det.total)} boletos, todas las páginas)</b></td>
            <td className="right mono"><b>{money(det.suma_commander)}</b></td><td className="right mono"><b>{money(det.suma_base)}</b></td>
            <td className="right mono"><b>{money(det.suma_dif)}</b></td><td colSpan={2} /></tr></tfoot>}
        </table></div>
        <Pager total={det.total} pagina={pagina} porPagina={det.por_pagina} onPage={setPagina} />
      </div>
      {sel && <Panel conc={conc} fila={sel} user={user} onClose={() => setSel(null)} onCambio={() => setVer(ver + 1)} />}
    </div>
  )
}

function Panel({ conc, fila, user, onClose, onCambio }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const [texto, setTexto] = useState('')
  const [rpor, setRpor] = useState('')
  const [busy, setBusy] = useState(false)
  const clave = { empresa: fila.empresa, boleto: fila.boleto, tipo: fila.tipo }
  const cargar = () => api.cmdBoleto({ id: conc.id, ...clave }).then(setD).catch((e) => setErr(e.message))
  useEffect(() => { cargar() }, [])
  useEffect(() => { const t = (e) => { if (e.key === 'Escape') onClose() }; window.addEventListener('keydown', t); return () => window.removeEventListener('keydown', t) }, [])
  const puedeComentar = ['admin', 'supervisor', 'externo'].includes(user.rol)
  const puedeResolver = ['admin', 'supervisor'].includes(user.rol)
  const comentar = async () => {
    if (!texto.trim()) return
    setBusy(true); setErr('')
    try { await api.cmdComentar({ ...clave, texto }); setTexto(''); await cargar(); onCambio() } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  const estado = async (est) => {
    setBusy(true); setErr('')
    try { await api.cmdHilo({ ...clave, estado: est, resuelto_por: rpor }); await cargar(); onCambio() } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <>
      <div className="drawer-bg" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label={`Boleto ${fila.boleto}`}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h2 style={{ margin: 0 }}>Boleto {fila.boleto}</h2><button className="btn ghost sm" onClick={onClose}>Cerrar</button>
        </div>
        <div className="kv" style={{ margin: '12px 0' }}>
          <div>Empresa · canal</div><div>{fila.empresa} · {CANAL[fila.canal]}</div>
          <div>Tipo</div><div>{TIPO[fila.tipo]}</div>
          <div>Estado</div><div><span className={'tag ' + claseEstado(fila.estado)}>{ESTADO[fila.estado]}</span></div>
          <div>a Caja (Commander)</div><div className="mono">{money(fila.a_caja)}</div>
          <div>Base (neto)</div><div className="mono">{money(fila.importe_orig)}</div>
          {fila.descuento ? <><div>Descuento en la base</div><div className="mono">{money(fila.descuento)}</div></> : null}
          <div>Commander − base</div><div className="mono"><b>{money(fila.dif)}</b></div>
        </div>
        {!d ? (err ? <p className="err">{err}</p> : <Cargando />) : (
          <>
            <h3>En el Commander</h3>
            {d.commander.length ? <div className="tscroll"><table><thead><tr><th>Concepto</th><th>Agencia</th><th>Medio</th><th className="right">Importe</th><th className="right">a Caja</th><th>Fecha</th><th>Doc.</th></tr></thead>
              <tbody>{d.commander.map((l, i) => <tr key={i}><td>{l.concepto === 'tasa' ? 'Tasa de embarque' : 'Pasaje'}</td><td className="mono">{l.agencia}</td><td className="mono">{l.medio || l.forma}</td>
                <td className="right mono">{money(l.importe)}</td><td className="right mono">{money(l.a_caja)}</td><td>{fecha(l.fecha)}</td><td className="mono">{l.doc}</td></tr>)}</tbody></table></div>
              : <p className="note">No está en los reportes cargados del período.</p>}
            <h3>En nuestra base</h3>
            {d.base.length ? <div className="tscroll"><table><thead><tr><th>Fecha</th><th>Canal</th><th>Orden</th><th className="right">importeOrig</th><th className="right">Descuento</th><th className="right">Tasa</th><th>Tramo</th></tr></thead>
              <tbody>{d.base.map((v, i) => <tr key={i}><td>{fecha(v.fechaVenta)}</td><td>{CANAL[v.canal]}</td><td className="mono">{v.orderIdgral || v.localizador || '—'}</td>
                <td className="right mono">{money(v.importeOrig)}</td><td className="right mono">{money(v.importeDescuento)}</td><td className="right mono">{money(v.importeImpuestos)}</td>
                <td>{v.denOrigen} → {v.denDestino}</td></tr>)}</tbody></table></div>
              : <p className="note">No está en nuestra base para el período.</p>}
            <h3>Comentarios {d.hilo && d.comentarios.length ? <span className={'tag ' + (d.hilo.estado === 'resuelto' ? 'ok' : 'warn')}>{d.hilo.estado === 'resuelto' ? `resuelto${d.hilo.resuelto_por ? ' por ' + d.hilo.resuelto_por : ''}` : 'abierto'}</span> : null}</h3>
            <p className="note">Los comentarios quedan con el boleto: se ven en cualquier conciliación donde aparezca.</p>
            <div style={{ display: 'grid', gap: 8 }}>
              {d.comentarios.map((c, i) => (
                <div key={i} className={'comentario' + (c.rol === 'externo' ? ' externo' : '')}>
                  <div className="note" style={{ margin: 0 }}><b>{c.nombre}</b>{c.rol === 'externo' ? ` · ${CFG.empresa_nombre}` : ''} · {fecha(c.fecha)}</div>
                  <div style={{ whiteSpace: 'pre-wrap' }}>{c.texto}</div>
                </div>))}
              {!d.comentarios.length && <p className="note">Todavía no hay comentarios.</p>}
            </div>
            {puedeComentar && (
              <div style={{ display: 'grid', gap: 8, marginTop: 12 }}>
                <textarea className="inp" style={{ minHeight: 80, padding: 10 }} maxLength={2000} placeholder="Escribí tu comentario o respuesta" value={texto} onChange={(e) => setTexto(e.target.value)} />
                <button className="btn sm" style={{ justifySelf: 'start' }} disabled={busy || !texto.trim()} onClick={comentar}>Enviar comentario</button>
              </div>)}
            {puedeResolver && d.hilo && d.comentarios.length > 0 && (
              <div style={{ display: 'flex', gap: 8, marginTop: 12, flexWrap: 'wrap', alignItems: 'center' }}>
                {d.hilo.estado === 'abierto' ? (
                  <>
                    <select className="inp" style={{ width: 200 }} value={rpor} onChange={(e) => setRpor(e.target.value)} title="Quién decidió la resolución">
                      <option value="">Resuelto por…</option>{(CFG.commander_resuelto_por || []).map((r) => <option key={r}>{r}</option>)}
                    </select>
                    <button className="btn sm" disabled={busy || !rpor} onClick={() => estado('resuelto')}>Marcar resuelto</button>
                  </>
                ) : <button className="btn ghost sm" disabled={busy} onClick={() => estado('abierto')}>Reabrir</button>}
              </div>)}
            {err && <p className="err">{err}</p>}
          </>
        )}
      </aside>
    </>
  )
}
