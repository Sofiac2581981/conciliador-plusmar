import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { Maxi } from '../components/ui.jsx'

// v32: tarjetas de prueba. Las diferencias que generan se muestran en Conciliación como "Pruebas de test" (en verde, no
// se analizan). Admin las carga y las quita; Supervisor solo las ve.
export default function TarjetasPrueba({ user }) {
  const [lista, setLista] = useState(null)
  const [f, setF] = useState({ tarjeta: '', nota: '' })
  const [msg, setMsg] = useState('')
  const admin = user.rol === 'admin'
  const cargar = () => api.pruebas().then((r) => setLista(r.tarjetas)).catch((e) => setMsg(e.message))
  useEffect(() => { cargar() }, [])
  const agregar = () => {
    setMsg('')
    api.pruebaAgregar({ tarjeta: f.tarjeta.trim(), nota: f.nota.trim() })
      .then(() => { setF({ tarjeta: '', nota: '' }); setMsg('Tarjeta agregada'); cargar() }).catch((e) => setMsg(e.message))
  }
  const quitar = (x) => {
    if (!window.confirm(`¿Quitar la tarjeta ${x.tarjeta} de la lista de pruebas?`)) return
    api.pruebaQuitar(x.id).then(() => { setMsg('Tarjeta quitada'); cargar() }).catch((e) => setMsg(e.message))
  }
  return (
    <div className="card"><Maxi />
      <h2>Tarjetas de prueba</h2>
      <p className="note">Las operaciones hechas con estas tarjetas son pruebas (por ejemplo, devoluciones de test). En Conciliación su diferencia aparece como <b>“Pruebas de test”</b>, en verde, y no se cuenta como diferencia a analizar. La tarjeta va enmascarada como la muestra la tabla: 6 dígitos, ****, 4 dígitos.</p>
      {admin && (
        <div className="canalbar" style={{ alignItems: 'flex-end', gap: 10 }}>
          <label className="lbl" style={{ margin: 0 }}>Tarjeta<input className="inp mono" value={f.tarjeta} placeholder="493702****9065" maxLength={14}
            onChange={(e) => setF({ ...f, tarjeta: e.target.value })} /></label>
          <label className="lbl" style={{ margin: 0, flex: 1 }}>Nota<input className="inp" value={f.nota} maxLength={200} placeholder="Ej.: devoluciones de test del equipo de sistemas"
            onChange={(e) => setF({ ...f, nota: e.target.value })} /></label>
          <button className="btn" onClick={agregar} disabled={!f.tarjeta.trim()}>Agregar</button>
        </div>)}
      {msg && <p className="note">{msg}</p>}
      {lista && (lista.length === 0 ? <div className="empty">No hay tarjetas de prueba cargadas</div> : (
        <div className="tscroll">
          <table>
            <thead><tr><th>Tarjeta</th><th>Nota</th><th>Cargada por</th><th>Fecha</th>{admin && <th />}</tr></thead>
            <tbody>{lista.map((x) => (
              <tr key={x.id}><td className="mono">{x.tarjeta}</td><td>{x.nota}</td><td>{x.creado_por}</td><td>{x.creado_en}</td>
                {admin && <td><button className="btn ghost sm" onClick={() => quitar(x)}>Quitar</button></td>}</tr>))}</tbody>
          </table>
        </div>))}
    </div>
  )
}
