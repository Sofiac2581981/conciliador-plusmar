import React, { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'

const SUGERENCIAS = [
  '¿Cuánto quedó pendiente de cobro este mes?',
  '¿Qué significa "Solo en ventas"?',
  '¿Cuánto se descontó en las liquidaciones de este mes?',
  '¿Cómo exporto la tabla a Excel?'
]

// Texto del asistente a elementos React (negritas y listas), sin HTML crudo
function Texto({ t }) {
  const lineas = t.split('\n')
  const out = []
  let lista = []
  const negrita = (s, k) => s.split(/(\*\*[^*]+\*\*)/g).map((p, i) =>
    p.startsWith('**') && p.endsWith('**') ? <b key={k + '-' + i}>{p.slice(2, -2)}</b> : <React.Fragment key={k + '-' + i}>{p}</React.Fragment>)
  const cerrarLista = (k) => { if (lista.length) { out.push(<ul key={'ul' + k}>{lista}</ul>); lista = [] } }
  lineas.forEach((l, i) => {
    const m = l.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)$/)
    if (m) { lista.push(<li key={i}>{negrita(m[1], i)}</li>); return }
    cerrarLista(i)
    if (l.trim() === '') out.push(<div key={i} style={{ height: 6 }} />)
    else out.push(<p key={i}>{negrita(l.replace(/^#+\s*/, ''), i)}</p>)
  })
  cerrarLista('fin')
  return <>{out}</>
}

export default function Chat({ mensajes, setMensajes, compacto }) {
  const [texto, setTexto] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const fin = useRef(null)
  useEffect(() => { fin.current && fin.current.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [mensajes, busy])

  const enviar = async (q) => {
    const pregunta = (q ?? texto).trim()
    if (!pregunta || busy) return
    const nuevos = [...mensajes, { rol: 'usuario', texto: pregunta }]
    setMensajes(nuevos); setTexto(''); setErr(''); setBusy(true)
    try {
      const r = await api.asistente(nuevos.slice(-12))
      setMensajes([...nuevos, { rol: 'asistente', texto: r.respuesta }])
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }

  return (
    <div className={'chat' + (compacto ? ' compacto' : '')}>
      <div className="chat-log" aria-live="polite">
        {!mensajes.length && (
          <div className="chat-hola">
            <p><b>Hola.</b> Te ayudo a usar el conciliador y a encontrar valores: pendientes de cobro, estados, liquidaciones, descuentos o una operación puntual.</p>
            <div className="chips">{SUGERENCIAS.map((s) => <button key={s} className="chip" onClick={() => enviar(s)}>{s}</button>)}</div>
          </div>
        )}
        {mensajes.map((m, i) => (
          <div key={i} className={'msg ' + (m.rol === 'asistente' ? 'bot' : 'me')}>
            {m.rol === 'asistente' ? <Texto t={m.texto} /> : m.texto}
          </div>
        ))}
        {busy && <div className="msg bot"><span className="spinner" style={{ width: 16, height: 16, borderWidth: 2 }} /> Consultando…</div>}
        {err && <div className="msg err-msg">{err}</div>}
        <div ref={fin} />
      </div>
      <form className="chat-in" onSubmit={(e) => { e.preventDefault(); enviar() }}>
        <label className="sr" htmlFor={compacto ? 'q2' : 'q1'}>Pregunta</label>
        <input id={compacto ? 'q2' : 'q1'} className="inp" placeholder="Preguntale al asistente…" value={texto}
          onChange={(e) => setTexto(e.target.value)} maxLength={1000} autoComplete="off" />
        <button className="btn" type="submit" disabled={busy || !texto.trim()}>Enviar</button>
      </form>
      {mensajes.length > 0 && <button className="btn ghost sm limpiar" onClick={() => { setMensajes([]); setErr('') }}>Nueva conversación</button>}
    </div>
  )
}
