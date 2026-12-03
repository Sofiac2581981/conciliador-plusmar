import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha, money, num } from '../format.js'
import { Cargando } from './ui.jsx'

// v37 (pedido de Rodrigo, 16/11/2026): revisión para Contact Center. Arma un mail neutral con las operaciones de
// "Cobro sin venta", lo envía al mail de Contact Center (Sincronización) y abre un caso por operación para el seguimiento.
export default function ContactModal({ params, onClose }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const [nota, setNota] = useState('')
  const [estado, setEstado] = useState('')
  const [reenvio, setReenvio] = useState(false)
  const [ok, setOk] = useState(null)
  useEffect(() => { api.contactPreparar({ ...params, nota: '' }).then(setD).catch((e) => setErr(e.message)) }, [])
  const enviar = async (confirmar) => {
    setEstado('Enviando…'); setErr('')
    try {
      const r = await api.contactEnviar({ ...params, nota, confirmar_reenvio: !!confirmar })
      setOk(r); setEstado('')
    } catch (e) {
      setEstado('')
      if (/Confirmá el reenvío/.test(e.message)) { setReenvio(true); setErr(e.message) } else setErr(e.message)
    }
  }
  return (
    <>
      <div className="drawer-bg" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Revisión para Contact Center">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <h2 style={{ margin: 0 }}>Revisión para Contact Center</h2>
          <button className="btn ghost sm" onClick={onClose}>Cerrar</button>
        </div>
        {!d && !err && <Cargando />}
        {err && !d && <p className="err">{err}</p>}
        {d && ok && (
          <div className="card">
            <p><b>Enviado</b> a {ok.enviado_a.join(', ')} · {num(ok.operaciones)} operaciones · envío #{ok.envio}.</p>
            <p className="note">Cada operación quedó con un caso en Casos y reclamos{ok.casos_abiertos ? ` (${num(ok.casos_abiertos)} nuevos)` : ''}, con este envío registrado. Cuando haya respuesta, cargala en el caso y, al cerrarlo, indicá quién lo resolvió.</p>
            <button className="btn sm" onClick={onClose}>Listo</button>
          </div>)}
        {d && !ok && (
          <>
            <div className="card" style={{ marginBottom: 12 }}>
              <div className="kv">
                <div>Para</div><div>{d.destinatarios.length ? d.destinatarios.join(', ') : <span className="err">Falta cargar el mail de Contact Center en Sincronización</span>}</div>
                <div>Asunto</div><div>{d.asunto}</div>
                <div>Operaciones</div><div>{num(d.operaciones.length)}{d.total > d.operaciones.length ? ` de ${num(d.total)} (máximo ${d.max} por mail)` : ''}</div>
              </div>
              {!d.smtp_configurado && <p className="tag warn" style={{ whiteSpace: 'normal' }}>Falta configurar el correo saliente (SMTP) en el servidor.</p>}
            </div>
            <div className="tscroll" style={{ marginBottom: 12 }}><table><thead><tr><th>Compra</th><th>Orden</th><th>Tarjeta</th><th>Aut.</th><th className="num">Importe</th><th>Liquidación</th><th>Ya enviada</th></tr></thead>
              <tbody>{d.operaciones.map((o) => (
                <tr key={o.orderIdgral}><td>{fecha(o.fecha_compra)}</td><td className="mono">{o.orderIdgral}</td><td className="mono">{o.tarjeta || '—'}</td>
                  <td className="mono">{o.autorizacion || '—'}</td><td className="num">{money(o.importe)}</td><td className="mono">{o.liquidacion || '—'}</td>
                  <td>{o.enviado_antes ? <span className="tag warn">{fecha(o.enviado_antes)}</span> : '—'}</td></tr>))}</tbody></table></div>
            <label className="lbl">Nota para Contact Center (opcional)
              <textarea className="inp" style={{ minHeight: 70, padding: 10 }} maxLength={1500} value={nota} onChange={(e) => setNota(e.target.value)}
                placeholder="Datos que ayuden a revisar. Describí hechos: no hace falta suponer la causa ni quién resuelve." /></label>
            <h3 style={{ margin: '14px 0 6px' }}>Texto del mail</h3>
            <pre className="mono" style={{ whiteSpace: 'pre-wrap', fontSize: 12, padding: 10, border: '1px solid var(--line)', borderRadius: 8, maxHeight: 260, overflow: 'auto' }}>
              {d.texto.replace(/\n\nCuando tengan novedades/, (nota.trim() ? '\n\n' + nota.trim() : '') + '\n\nCuando tengan novedades')}</pre>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginTop: 10 }}>
              {!reenvio
                ? <button className="btn sm" disabled={!d.destinatarios.length || !d.smtp_configurado || !!estado} onClick={() => enviar(false)}>Enviar a Contact Center</button>
                : <button className="btn sm" disabled={!!estado} onClick={() => enviar(true)}>Reenviar igual</button>}
              <span className="note" style={{ margin: 0 }}>{estado}</span>
              {err && <span className="err">{err}</span>}
            </div>
            {d.ya_enviadas > 0 && !reenvio && <p className="note">{num(d.ya_enviadas)} de estas operaciones ya se enviaron antes: el sistema va a pedir confirmación.</p>}
          </>)}
      </aside>
    </>
  )
}
