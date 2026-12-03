import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha, num } from '../format.js'
import { Cargando, ErrorBox, Maxi } from '../components/ui.jsx'
import Alertas from './Alertas.jsx'
import InformeMail from './InformeMail.jsx'
import TarjetasPrueba from './TarjetasPrueba.jsx'
import { CFG } from '../cfg.js'

export default function Sincronizacion({ user }) {
  const [st, setSt] = useState({ loading: true, data: null, error: null })
  const [msg, setMsg] = useState('')
  const cargar = () => api.corridas().then((data) => setSt({ loading: false, data, error: null })).catch((e) => setSt({ loading: false, data: null, error: e.message }))
  useEffect(() => { cargar() }, [])
  useEffect(() => {
    if (!st.data || !st.data.en_curso) return
    const t = setInterval(cargar, 5000)
    return () => clearInterval(t)
  }, [st.data && st.data.en_curso])
  const lanzar = async (modo) => {
    if (modo === 'completa' && !window.confirm('La actualización completa recalcula 180 días y tarda unos 15 minutos. ¿Seguir?')) return
    setMsg('')
    try {
      await api.sincronizar(modo)
      setMsg(modo === 'completa' ? 'Actualización completa iniciada (unos 15 minutos).' : 'Actualización rápida iniciada (últimos 7 días, un par de minutos).')
      cargar()
    } catch (e) { setMsg(e.message) }
  }
  if (st.loading) return <Cargando />
  if (st.error) return <ErrorBox msg={st.error} />
  return (
    <>
      <div className="card" style={{ marginBottom: 16 }}><Maxi />
        <h2>Cómo se actualizan los datos</h2>
        <p className="note"><b>Completa:</b> todas las noches a las {CFG.hora_sync} se recalculan los últimos 180 días ({CFG.mod_ventas ? `conciliación y venta de ${CFG.empresa_nombre}` : 'conciliación y liquidaciones'}), porque pagos, devoluciones{CFG.mod_contracargos ? ' e valores en revisión' : ' y presentaciones'} cambian hasta 6 meses atrás. <b>Rápida:</b> {CFG.texto_rapida} se actualizan los últimos 7 días, para tener la venta y los cobros del día al día. Todo cambio queda registrado en Cambios.</p>
        {user.rol === 'admin' && (
          <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
            <button className="btn" disabled={st.data.en_curso} onClick={() => lanzar('rapida')}>{st.data.en_curso ? 'Sincronizando…' : 'Actualizar ahora (rápida, 7 días)'}</button>
            <button className="btn ghost sm" disabled={st.data.en_curso} onClick={() => lanzar('completa')}>Completa (180 días)</button>
            {st.data.en_curso && <span className="spinner" />}
            <span className="note" style={{ margin: 0 }}>{msg}</span>
          </div>
        )}
      </div>
      {user.rol === 'admin' && <Alertas />}
      {user.rol === 'admin' && <InformeMail />}
      {(user.rol === 'admin' || user.rol === 'supervisor') && <TarjetasPrueba user={user} />}
      <div className="card"><Maxi />
        <h2>Corridas</h2>
        <div className="tscroll"><table>
          <thead><tr><th>#</th><th>Inicio</th><th>Rango</th><th>Origen</th><th>Tipo</th><th>Estado</th><th className="num">Renglones</th><th className="num">Venta</th><th className="num">Tramos</th><th className="num">Cambios</th><th className="num">Liq. sin cierre</th><th className="num">Segundos</th><th>Mensaje</th></tr></thead>
          <tbody>{st.data.filas.map((r) => (
            <tr key={r.id}><td className="mono">{r.id}</td><td>{fecha(r.inicio)}</td><td>{fecha(r.desde)} → {fecha(r.hasta)}</td><td>{r.disparada_por}</td><td>{r.modo === 'rapida' ? 'Rápida' : 'Completa'}</td>
              <td><span className={'tag ' + (r.estado === 'ok' ? (r.mensaje_ventas ? 'warn' : 'ok') : r.estado === 'error' ? 'bad' : 'warn')}>{r.estado}</span></td>
              <td className="num">{num(r.filas)}</td><td className="num">{num(r.ventas)}</td><td className="num">{num(r.tramos)}</td><td className="num">{num(r.cambios)}</td>
              <td className="num">{num(r.liq_sin_cierre)}</td><td className="num">{num(r.segundos)}</td><td style={{ whiteSpace: 'normal', maxWidth: 360 }}>{[r.mensaje, r.mensaje_ventas].filter(Boolean).join(' · ')}</td></tr>
          ))}</tbody></table>
          {!st.data.filas.length && <div className="empty">Todavía no hubo sincronizaciones</div>}</div>
      </div>
    </>
  )
}
