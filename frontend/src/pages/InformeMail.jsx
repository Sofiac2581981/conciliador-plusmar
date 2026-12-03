import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha } from '../format.js'
import { Cargando, Maxi } from '../components/ui.jsx'
import { CFG } from '../cfg.js'

export default function InformeMail() {
  const [d, setD] = useState(null)
  const [f, setF] = useState({ destinatarios: '', activo: true, momento: 'ultimo_dia' })
  const [msg, setMsg] = useState('')
  const cargar = () => api.informeMail().then((r) => { setD(r); setF({ destinatarios: r.destinatarios, activo: r.activo, momento: r.momento }) }).catch((e) => setMsg(e.message))
  useEffect(() => { cargar() }, [])
  const guardar = async () => { setMsg(''); try { await api.guardarInformeMail(f); setMsg('Guardado.'); cargar() } catch (e) { setMsg(e.message) } }
  const probar = async () => { setMsg('Enviando…'); try { const r = await api.probarInformeMail(); setMsg(`Informe de ${r.mes} enviado a ${r.enviado_a.join(', ')}`) } catch (e) { setMsg(e.message) } }
  if (!d) return <div className="card" style={{ marginBottom: 16 }}>{msg ? <p className="err">{msg}</p> : <Cargando />}</div>
  return (
    <div className="card" style={{ marginBottom: 16 }}><Maxi /><h2>Informe mensual por mail</h2>
      <p className="note">Una vez por mes llega por mail el informe del mes: {CFG.mod_ventas ? `venta de ${CFG.empresa_nombre} y resto, ` : ''}conciliación, liquidaciones y descuentos, costo por medio de pago y auditoría.</p>
      {!d.smtp_configurado && <p className="tag warn" style={{ whiteSpace: 'normal' }}>Falta configurar el correo saliente (datos SMTP en el servidor). Mientras tanto no se envían mails.</p>}
      <div style={{ display: 'grid', gap: 10, marginTop: 10 }}>
        <label className="lbl">Destinatarios (separados por coma)<input className="inp" value={f.destinatarios} onChange={(e) => setF({ ...f, destinatarios: e.target.value })} placeholder={`mariano@..., administracion@${CFG.empresa}.com`} /></label>
        <label className="lbl">Cuándo se envía<select className="inp" value={f.momento} onChange={(e) => setF({ ...f, momento: e.target.value })}>
          <option value="ultimo_dia">El último día del mes, a las {CFG.hora_informe_ultimo} (mes en curso, hasta ese día)</option>
          <option value="primer_dia">El día 1 a las {CFG.hora_informe_primero} (mes anterior completo y cerrado)</option></select></label>
        <label className="lbl" style={{ display: 'flex', gap: 8, alignItems: 'center' }}><input type="checkbox" checked={f.activo} onChange={(e) => setF({ ...f, activo: e.target.checked })} /> Envío mensual activo</label>
        <div style={{ display: 'flex', gap: 8 }}><button className="btn sm" onClick={guardar}>Guardar</button><button className="btn ghost sm" disabled={!d.smtp_configurado} onClick={probar}>Enviar el de este mes ahora</button></div>
        <p className="note" style={{ margin: 0 }}>{msg}</p>
        <p className="note" style={{ margin: 0 }}>Último envío: {d.ultimo_envio ? `${fecha(d.ultimo_envio)} (mes ${d.ultimo_mes})` : '—'}{d.ultimo_error ? ` · Último error: ${d.ultimo_error}` : ''}</p>
      </div>
    </div>
  )
}
