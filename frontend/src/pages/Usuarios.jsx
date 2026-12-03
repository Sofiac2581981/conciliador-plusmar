import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha } from '../format.js'
import { CFG } from '../cfg.js'
import { Cargando, ErrorBox, Maxi } from '../components/ui.jsx'

const ROLES = { admin: 'Admin', supervisor: 'Supervisor', consulta: 'Consulta', externo: 'Externo' }
// v40: el nivel Externo (usuario de la empresa, ej. Plusmar) solo existe donde está la conciliación contra el Commander
const rolesVisibles = () => Object.entries(ROLES).filter(([k]) => k !== 'externo' || CFG.mod_commander)

export default function Usuarios({ user }) {
  const [tab, setTab] = useState('usuarios')
  const [lista, setLista] = useState(null)
  const [aud, setAud] = useState(null)
  const [err, setErr] = useState('')
  const [nuevo, setNuevo] = useState({ usuario: '', nombre: '', rol: 'consulta', password: '' })
  const [msg, setMsg] = useState('')
  const cargar = () => api.usuarios().then(setLista).catch((e) => setErr(e.message))
  useEffect(() => { cargar() }, [])
  useEffect(() => { if (tab === 'auditoria') api.auditoria().then(setAud).catch((e) => setErr(e.message)) }, [tab])
  const crear = async (e) => {
    e.preventDefault(); setMsg('')
    try { await api.crearUsuario(nuevo); setNuevo({ usuario: '', nombre: '', rol: 'consulta', password: '' }); setMsg('Usuario creado.'); cargar() } catch (x) { setMsg(x.message) }
  }
  const editar = async (u, cambio) => { setMsg(''); try { await api.editarUsuario(u.id, cambio); cargar() } catch (x) { setMsg(x.message) } }
  const resetear = async (u) => {
    const pw = window.prompt(`Nueva contraseña para ${u.usuario} (10+ caracteres, letras y números):`)
    if (pw) editar(u, { password: pw })
  }
  if (err) return <ErrorBox msg={err} />
  if (!lista) return <Cargando />
  return (
    <>
      <div className="tabs">
        <button className={'btn sm ' + (tab === 'usuarios' ? '' : 'ghost')} onClick={() => setTab('usuarios')}>Usuarios</button>
        <button className={'btn sm ' + (tab === 'auditoria' ? '' : 'ghost')} onClick={() => setTab('auditoria')}>Auditoría</button>
      </div>
      {tab === 'usuarios' ? (
        <div className="grid g2">
          <div className="card"><Maxi /><h2>Usuarios</h2>
            <div className="tscroll"><table><thead><tr><th>Usuario</th><th>Nombre</th><th>Nivel</th><th>Activo</th><th>Último ingreso</th><th></th></tr></thead>
              <tbody>{lista.map((u) => (
                <tr key={u.id}><td className="mono">{u.usuario}</td><td>{u.nombre}</td>
                  <td><select className="inp" style={{ minHeight: 32, minWidth: 130 }} value={u.rol} disabled={u.usuario === user.usuario} onChange={(e) => editar(u, { rol: e.target.value })}>
                    {rolesVisibles().map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></td>
                  <td><button className="btn ghost sm" disabled={u.usuario === user.usuario} onClick={() => editar(u, { activo: !u.activo })}>{u.activo ? 'Sí' : 'No'}</button></td>
                  <td>{fecha(u.ultimo_login)}</td>
                  <td><button className="btn ghost sm" onClick={() => resetear(u)}>Cambiar contraseña</button></td></tr>
              ))}</tbody></table></div>
            <p className="note" style={{ marginTop: 10 }}>{msg}</p>
          </div>
          <div className="card"><Maxi /><h2>Nuevo usuario</h2>
            <form onSubmit={crear} style={{ display: 'grid', gap: 10 }}>
              <label className="lbl">Usuario<input className="inp" value={nuevo.usuario} onChange={(e) => setNuevo({ ...nuevo, usuario: e.target.value })} required /></label>
              <label className="lbl">Nombre<input className="inp" value={nuevo.nombre} onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} /></label>
              <label className="lbl">Nivel<select className="inp" value={nuevo.rol} onChange={(e) => setNuevo({ ...nuevo, rol: e.target.value })}>
                {rolesVisibles().map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
              <label className="lbl">Contraseña inicial<input className="inp" type="password" value={nuevo.password} onChange={(e) => setNuevo({ ...nuevo, password: e.target.value })} required /></label>
              <button className="btn" type="submit">Crear usuario</button>
            </form>
            <p className="note" style={{ marginTop: 12 }}><b>Admin:</b> todo, usuarios y sincronización. <b>Supervisor:</b> todos los módulos y exportar. <b>Consulta:</b> conciliación, proyección y cambios, sin impuestos ni exportación.{CFG.mod_commander && <> <b>Externo:</b> usuario de {CFG.empresa_nombre}; solo ve la conciliación de venta con el Commander y comenta los boletos con diferencia. No ve nada más.</>}</p>
          </div>
        </div>
      ) : (
        <div className="card"><Maxi /><h2>Auditoría</h2>
          {!aud ? <Cargando /> : <div className="tscroll" style={{ maxHeight: 560 }}><table><thead><tr><th>Fecha</th><th>Usuario</th><th>IP</th><th>Acción</th><th>Detalle</th></tr></thead>
            <tbody>{aud.map((a) => <tr key={a.id}><td>{fecha(a.fecha)}</td><td>{a.usuario}</td><td className="mono">{a.ip}</td><td>{a.accion}</td><td>{a.detalle}</td></tr>)}</tbody></table></div>}
        </div>
      )}
    </>
  )
}
