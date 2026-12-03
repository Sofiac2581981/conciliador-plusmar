import React, { useState } from 'react'
import { api } from '../api.js'
import { fecha, money, num } from '../format.js'
import { Cargando, ErrorBox, Maxi, useAsync } from '../components/ui.jsx'

const NIVEL = { ok: 'ok', warn: 'warn', bad: 'bad', mu: 'mu' }
const TXT = { ok: 'OK', warn: 'Revisar', bad: 'Atención', mu: 'Pendiente' }

export default function Control({ rango, user }) {
  const [v, setV] = useState(0)
  const c = useAsync(() => api.control({ ...rango }), [rango.desde, rango.hasta, v])
  const [ver, setVer] = useState('fuera')
  if (c.loading && !c.data) return <Cargando />
  if (c.error) return <ErrorBox msg={c.error} />
  const d = c.data
  return (
    <>
      <p className="note">Controles automáticos de completitud entre la venta de PLUSMAR y la conciliación. Lo que aparece acá se revisa y, si corresponde, se informa a Ema. Los últimos 1 o 2 días pueden mostrar diferencias normales porque todavía se están procesando.</p>
      <div className="grid g3">
        {d.chequeos.map((ch) => (
          <div key={ch.id} className="kpi" style={{ cursor: ['fuera', 'sin_venta', 'dias', 'transp', 'medios'].includes(ch.id) ? 'pointer' : 'default' }}
            onClick={() => ['fuera', 'sin_venta', 'dias', 'transp', 'medios'].includes(ch.id) && setVer(ch.id)}>
            <Maxi />
            <div className="k" style={{ display: 'flex', gap: 8, alignItems: 'center' }}><span className={'tag ' + NIVEL[ch.nivel]}>{TXT[ch.nivel]}</span>{ch.titulo}</div>
            {ch.cantidad != null && <div className="v">{num(ch.cantidad)}{ch.importe != null ? <span style={{ fontSize: 15, marginLeft: 10 }}>{money(ch.importe)}</span> : null}</div>}
            <div className="s" style={{ fontFamily: 'var(--fb)', whiteSpace: 'normal', marginTop: 6 }}>{ch.explica}</div>
          </div>
        ))}
      </div>
      <div className="card"><Maxi />
        <div className="tabs">
          {[['fuera', 'Tarjeta fuera de la conciliación'], ['sin_venta', 'Conciliación sin venta'], ['dias', 'Venta por día'], ['transp', 'Transportistas'], ['medios', 'Medios nuevos']].map(([k, l]) => (
            <button key={k} className={'btn sm ' + (ver === k ? '' : 'ghost')} onClick={() => setVer(k)}>{l}</button>))}
        </div>
        <div className="tscroll" style={{ maxHeight: 520 }}>
          {ver === 'fuera' && <Tabla filas={d.fuera} cols={[['fecha_base', 'Fecha', fecha], ['localizador', 'Localizador'], ['orderIdgral', 'Orden'], ['boleto', 'Boleto'], ['estadoTicket', 'Estado'], ['medio', 'Medio'], ['importeCobrado', 'Importe', money, 1]]} />}
          {ver === 'sin_venta' && <Tabla filas={d.sin_venta} cols={[['fecha_base', 'Fecha', fecha], ['localizador', 'Localizador'], ['orderIdgral', 'Orden'], ['boleto', 'Boleto'], ['tipo_operacion', 'Tipo'], ['estado_conciliacion', 'Conciliación'], ['importeCobrado', 'Importe', money, 1]]} />}
          {ver === 'dias' && (
            <>
              {d.dias_faltantes.length > 0 && <p className="err" style={{ padding: 10 }}>Días sin venta cargada: {d.dias_faltantes.map(fecha).join(', ')}</p>}
              <Tabla filas={d.dias} cols={[['fecha', 'Fecha', fecha], ['boletos', 'Boletos', num, 1], ['boletos_conciliado', 'Con tarjeta (conciliables)', num, 1], ['importe', 'Importe', money, 1]]} />
            </>)}
          {ver === 'transp' && <Transportistas filas={d.transportistas} user={user} onCambio={() => setV(v + 1)} />}
          {ver === 'medios' && <Tabla filas={d.medios_nuevos} cols={[['medio', 'Medio'], ['primera_vez', 'Primera venta', fecha], ['conciliado', 'Estado', (v) => (v ? 'Se concilia' : 'Resto')]]} />}
        </div>
      </div>
    </>
  )
}

const EST_T = { aprobado: ['ok', 'Aprobado (es de PLUSMAR)'], pendiente: ['bad', 'Pendiente: no se muestra'], excluido: ['mu', 'Excluido: no es de PLUSMAR'] }

function Transportistas({ filas, user, onCambio }) {
  const [msg, setMsg] = useState('')
  const cambiar = async (t, estado) => {
    const txt = estado === 'aprobado' ? `¿Confirmás que el transportista ${t.idTransportista} es de PLUSMAR? Su venta se va a mostrar.`
      : `¿Excluir el transportista ${t.idTransportista}? Su venta no se va a mostrar.`
    if (!window.confirm(txt)) return
    try { await api.revisarTransportista({ idTransportista: t.idTransportista, estado }); onCambio() } catch (e) { setMsg(e.message) }
  }
  if (!filas.length) return <div className="empty">Sin transportistas detectados todavía</div>
  return (
    <>
      <p className="note" style={{ padding: '8px 10px 0' }}>Se detectan solos por su venta con el comercio PLUSMAR. Un transportista nuevo queda <b>pendiente</b> y su venta no aparece en ningún módulo hasta que el Admin confirme que es de PLUSMAR. El prefijo de AMPHORA ayuda a reconocerlo (PLU, PUL, PLP y PR7 son de PLUSMAR).</p>
      <table><thead><tr><th>Transportista</th><th>Prefijo AMPHORA</th><th>Ejemplo de tramo</th><th>Primera venta</th><th>Última venta</th><th className="num">Boletos</th><th className="num">Importe</th><th>Estado</th><th>Revisado</th><th></th></tr></thead>
        <tbody>{filas.map((t) => (
          <tr key={t.idTransportista}><td className="mono">{t.idTransportista}</td><td className="mono">{t.prefijos || '—'}</td><td>{t.ejemplo || '—'}</td>
            <td>{fecha(t.primera_vez)}</td><td>{fecha(t.ultima_vez)}</td><td className="num">{num(t.boletos)}</td><td className="num">{money(t.importe)}</td>
            <td><span className={'tag ' + EST_T[t.estado][0]}>{EST_T[t.estado][1]}</span></td>
            <td>{t.revisado_por ? `${t.revisado_por}${t.revisado_en ? ' · ' + fecha(t.revisado_en) : ''}` : '—'}</td>
            <td>{user.rol === 'admin' && (
              <span style={{ display: 'flex', gap: 6 }}>
                {t.estado !== 'aprobado' && <button className="btn sm" onClick={() => cambiar(t, 'aprobado')}>Es de PLUSMAR</button>}
                {t.estado !== 'excluido' && <button className="btn ghost sm" onClick={() => cambiar(t, 'excluido')}>Excluir</button>}
              </span>)}</td></tr>))}</tbody></table>
      <p className="err" style={{ padding: 8 }}>{msg}</p>
    </>
  )
}

function Tabla({ filas, cols }) {
  if (!filas.length) return <div className="empty">Sin casos en el rango</div>
  return (
    <table><thead><tr>{cols.map(([k, l, , n]) => <th key={k} className={n ? 'num' : ''}>{l}</th>)}</tr></thead>
      <tbody>{filas.map((r, i) => <tr key={i}>{cols.map(([k, , fmt, n]) => <td key={k} className={n ? 'num' : 'mono'}>{fmt ? fmt(r[k]) : (r[k] ?? '—')}</td>)}</tr>)}</tbody></table>
  )
}
