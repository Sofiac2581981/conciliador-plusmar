import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha } from '../format.js'
import { Cargando, Maxi } from '../components/ui.jsx'
import { CFG } from '../cfg.js'

// v37: mail de Contact Center para la "Revisión para Contact" y registro de envíos (trazabilidad)
function ContactCfg() {
  const [d, setD] = useState(null)
  const [dest, setDest] = useState('')
  const [env, setEnv] = useState([])
  const [msg, setMsg] = useState('')
  const cargar = () => {
    api.contactConfig().then((r) => { setD(r); setDest(r.destinatarios) }).catch((e) => setMsg(e.message))
    api.contactEnvios().then((r) => setEnv(r.envios)).catch(() => setEnv([]))
  }
  useEffect(() => { cargar() }, [])
  const guardar = async () => { setMsg(''); try { await api.guardarContactConfig({ destinatarios: dest }); setMsg('Guardado.'); cargar() } catch (e) { setMsg(e.message) } }
  if (!d) return <div className="card">{msg ? <p className="err">{msg}</p> : <Cargando />}</div>
  return (
    <div className="card"><Maxi /><h2>Revisión para Contact Center</h2>
      <p className="note">Mail al que se envían las operaciones de "Cobro sin venta" desde Conciliación (botón "Revisión para Contact"). Cada envío abre un caso por operación para el seguimiento.</p>
      <div style={{ display: 'grid', gap: 10 }}>
        <label className="lbl">Mail de Contact Center (separados por coma)<input className="inp" value={dest} onChange={(e) => setDest(e.target.value)} placeholder="contact@empresa.com" /></label>
        <div><button className="btn sm" onClick={guardar}>Guardar</button></div>
        <p className="note" style={{ margin: 0 }}>{msg}</p>
      </div>
      <h3 style={{ margin: '14px 0 6px' }}>Envíos registrados</h3>
      <div className="tscroll"><table><thead><tr><th>#</th><th>Fecha</th><th>Usuario</th><th>Para</th><th className="num">Operaciones</th></tr></thead>
        <tbody>{env.map((e) => <tr key={e.id}><td className="mono">{e.id}</td><td>{fecha(e.fecha)}</td><td>{e.usuario}</td><td>{e.destinatarios}</td><td className="num">{e.operaciones}</td></tr>)}</tbody></table>
        {!env.length && <div className="empty">Todavía no hay envíos</div>}</div>
    </div>
  )
}

export default function Alertas() {
  const [d, setD] = useState(null)
  const [dest, setDest] = useState('')
  const [activo, setActivo] = useState(true)
  const [msg, setMsg] = useState('')
  const cargar = () => api.alertas().then((r) => { setD(r); setDest(r.destinatarios); setActivo(r.activo) }).catch((e) => setMsg(e.message))
  useEffect(() => { cargar() }, [])
  const guardar = async () => { setMsg(''); try { await api.guardarAlertas({ destinatarios: dest, activo }); setMsg('Guardado.'); cargar() } catch (e) { setMsg(e.message) } }
  const probar = async () => { setMsg('Enviando…'); try { const r = await api.probarAlertas(); setMsg('Enviado a ' + r.enviado_a.join(', ')) } catch (e) { setMsg(e.message) } }
  if (!d) return <div className="card" style={{ marginBottom: 16 }}>{msg ? <p className="err">{msg}</p> : <Cargando />}</div>
  return (
    <div className="grid g2">
      <div className="card"><Maxi /><h2>Alertas diarias por mail</h2>
        <p className="note">Todos los días a las {CFG.hora_alerta} se envía un resumen: lo cobrado ayer, ventas sin presentar, diferencias, liquidaciones que no cierran{CFG.mod_contracargos ? ', valores en revisión nuevos' : ''} y casos abiertos.{CFG.selector_comercio ? ' Sale siempre con todos los números de comercio.' : ''}</p>
        {!d.smtp_configurado && <p className="tag warn" style={{ whiteSpace: 'normal' }}>Falta configurar el correo saliente (datos SMTP en el servidor). Mientras tanto no se envían mails.</p>}
        <div style={{ display: 'grid', gap: 10, marginTop: 10 }}>
          <label className="lbl">Destinatarios (separados por coma)<input className="inp" value={dest} onChange={(e) => setDest(e.target.value)} placeholder={`admin@${CFG.empresa}.com, tesoreria@${CFG.empresa}.com`} /></label>
          <label className="lbl" style={{ display: 'flex', gap: 8, alignItems: 'center' }}><input type="checkbox" checked={activo} onChange={(e) => setActivo(e.target.checked)} /> Envío diario activo</label>
          <div style={{ display: 'flex', gap: 8 }}><button className="btn sm" onClick={guardar}>Guardar</button><button className="btn ghost sm" disabled={!d.smtp_configurado} onClick={probar}>Enviar prueba ahora</button></div>
          <p className="note" style={{ margin: 0 }}>{msg}</p>
          <p className="note" style={{ margin: 0 }}>Último envío: {d.ultimo_envio ? fecha(d.ultimo_envio) : '—'}{d.ultimo_error ? ` · Último error: ${d.ultimo_error}` : ''}</p>
        </div>
      </div>
      <ContactCfg />
      <div className="card"><Maxi /><h2>Vista previa de hoy</h2>
        <div className="rows">{d.vista_previa.items.map((i) => (
          <div key={i.titulo} style={{ display: 'flex', justifyContent: 'space-between', gap: 10, borderBottom: '1px solid var(--line)', paddingBottom: 6 }}>
            <span>{i.titulo}</span><span className={'tag ' + i.nivel}>{i.valor}</span></div>))}</div>
      </div>
    </div>
  )
}
