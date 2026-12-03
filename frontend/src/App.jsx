import React, { useEffect, useState } from 'react'
import { api } from './api.js'
import { CFG, SIN_COMERCIO, cargarCfg, etiquetaComercio } from './cfg.js'
import { fecha, haceDias, hoyISO } from './format.js'
import { Icon, Maxi, Paletas } from './components/ui.jsx'
import Conciliacion from './pages/Conciliacion.jsx'
import Proyeccion from './pages/Proyeccion.jsx'
import Impuestos from './pages/Impuestos.jsx'
import Desglose from './pages/Desglose.jsx'
import Cambios from './pages/Cambios.jsx'
import Sincronizacion from './pages/Sincronizacion.jsx'
import Usuarios from './pages/Usuarios.jsx'
import MediosPago from './pages/MediosPago.jsx'
import Docs from './pages/Docs.jsx'
import Contable from './pages/Contable.jsx'
import Chat from './components/Chat.jsx'
import Calendario from './pages/Calendario.jsx'
import Aranceles from './pages/Aranceles.jsx'
import Casos from './pages/Casos.jsx'
import Banco from './pages/Banco.jsx'
import Informe from './pages/Informe.jsx'
import Resto from './pages/Resto.jsx'
import Control from './pages/Control.jsx'
import ConciliacionCommander from './pages/ConciliacionCommander.jsx'

const MODULOS = [
  { id: 'conc', t: 'Conciliación', icon: 'conc', roles: ['admin', 'supervisor', 'consulta'], rango: true },
  { id: 'proy', t: 'Proyección de cobro', icon: 'proy', roles: ['admin', 'supervisor', 'consulta'], rango: true },
  { id: 'cal', t: 'Calendario de cobros', icon: 'cal', roles: ['admin', 'supervisor', 'consulta'] },
  { id: 'imp', t: 'Impuestos y liquidaciones', icon: 'imp', roles: ['admin', 'supervisor'], rango: true },
  { id: 'desg', t: 'Desglose impositivo', icon: 'desg', roles: ['admin', 'supervisor'], desglose: true },
  { id: 'aran', t: 'Aranceles y costos', icon: 'aran', roles: ['admin', 'supervisor'], rango: true },
  { id: 'casos', t: 'Casos y reclamos', icon: 'casos', roles: ['admin', 'supervisor', 'consulta'] },
  { id: 'banco', t: 'Conciliación bancaria', icon: 'banco', roles: ['admin', 'supervisor'], rango: true },
  { id: 'resto', t: 'Resto de la venta', icon: 'resto', roles: ['admin', 'supervisor', 'consulta'], rango: true, ventas: true },
  { id: 'ctrl', t: 'Control', icon: 'ctrl', roles: ['admin', 'supervisor'], rango: true, ventas: true },
  { id: 'camb', t: 'Cambios', icon: 'hist', roles: ['admin', 'supervisor', 'consulta'], rango: true },
  { id: 'inf', t: 'Informe mensual', icon: 'inf', roles: ['admin', 'supervisor'] },
  { id: 'sync', t: 'Sincronización', icon: 'sync', roles: ['admin', 'supervisor', 'consulta'] },
  { id: 'asis', t: 'Asistente', icon: 'bot', roles: ['admin', 'supervisor', 'consulta'] },
  { id: 'cont', t: 'Integración contable', icon: 'cont', roles: ['admin', 'supervisor'] },
  { id: 'medios', t: 'Medios de pago', icon: 'medios', roles: ['admin'], ventas: true },
  { id: 'users', t: 'Usuarios', icon: 'users', roles: ['admin'] }
]
// v41: Conciliación Commander va en un bloque propio del menú, separado de los módulos de Payway
const MOD_COMMANDER = { id: 'cmd', t: 'Conciliación Commander', icon: 'cmd', roles: ['admin', 'supervisor', 'consulta', 'externo'], commander: true }
const ROL = { admin: 'Admin', supervisor: 'Supervisor', consulta: 'Consulta', externo: 'Externo' }

// v23: vista del Admin. La lee el backend de la cookie cp_vista, pero solo la respeta si el usuario es Admin en la base;
// los usuarios de PLUSMAR siempre ven su alcance y no ven el selector. La cookie también viaja en las exportaciones.
function fijarVista(v) {
  const seg = window.location.protocol === 'https:' ? '; Secure' : ''
  document.cookie = `cp_vista=${v}; path=/; SameSite=Strict${seg}`
}

// v30: el selector no se muestra en los módulos de venta completa (Resto, Control, Medios): la venta no tiene número de comercio.
// v27: número de comercio elegido. Viaja en la cookie cp_comercio (también en las exportaciones); el backend la valida
// y la usa solo si la instancia tiene el selector prendido. Vacío = todos los comercios.
function fijarComercio(v) {
  const seg = window.location.protocol === 'https:' ? '; Secure' : ''
  document.cookie = v ? `cp_comercio=${v}; path=/; SameSite=Strict${seg}` : `cp_comercio=; path=/; Max-Age=0; SameSite=Strict${seg}`
}

function SelectorComercio({ valor, onChange }) {
  const [lista, setLista] = useState(null)
  useEffect(() => { api.comercios().then((r) => setLista(r.comercios || [])).catch(() => setLista([])) }, [])
  // v35: si el comercio elegido ya no está en la lista (ej. "Sin número" cuando no queda ninguna venta sin comercio), se vuelve a Todos
  useEffect(() => { if (lista && valor && !lista.some((c) => c.comercio === valor)) onChange('') }, [lista, valor])
  if (!lista) return null
  const ayuda = (c) => `${c.operaciones} operaciones guardadas · del ${fecha(c.desde)} al ${fecha(c.hasta)}`
  return (
    <div className="canalbar comerciobar" role="group" aria-label="Número de comercio">
      <span className="note" style={{ margin: 0 }}>Número de comercio</span>
      <button type="button" className={'chip' + (!valor ? ' on' : '')} onClick={() => onChange('')}>Todos</button>
      {lista.map((c) => (
        <button key={c.comercio} type="button" title={ayuda(c)} className={'chip' + (valor === c.comercio ? ' on' : '') + (c.comercio === SIN_COMERCIO ? ' sinnum' : '')}
          onClick={() => onChange(valor === c.comercio ? '' : c.comercio)}>{etiquetaComercio(c.comercio, CFG.comercio_etiquetas)}</button>))}
      {valor && <span className="note" style={{ margin: 0 }}>
        {valor === SIN_COMERCIO
          ? ([...(CFG.comercio_bines || []), ...(CFG.comercio_marcas || [])].length
            ? 'Todo el tablero muestra solo las ventas sin número de comercio: Payway todavía no las informó y su tarjeta no tiene un comercio asignado.'
            : 'Todo el tablero muestra solo las ventas sin número de comercio: las que todavía no encontraron su operación en Payway.')
          : `Todo el tablero (indicadores, gráficos, tablas, liquidaciones y exportaciones) muestra solo el comercio ${valor}.${[...(CFG.comercio_bines || []), ...(CFG.comercio_marcas || [])].some((m) => m.comercio === valor) ? ' Incluye las ventas que Payway todavía no informó, asignadas a este comercio por la marca de la tarjeta.' : ''}`}</span>}
    </div>
  )
}

function usePaleta() {
  const [p, setP] = useState(() => { try { return localStorage.getItem('cp-paleta') || 'neon' } catch { return 'neon' } })
  useEffect(() => {
    document.documentElement.setAttribute('data-palette', p)
    try { localStorage.setItem('cp-paleta', p) } catch { /* sin storage */ }
  }, [p])
  return [p, setP]
}

function Login({ onOk, paleta, setPaleta, marca }) {
  const [u, setU] = useState('')
  const [pw, setPw] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const enviar = async (e) => {
    e.preventDefault(); setErr(''); setBusy(true)
    try { onOk(await api.login(u, pw)) } catch (x) { setErr(x.message) } finally { setBusy(false) }
  }
  return (
    <section className="login">
      <form className="login-card" onSubmit={enviar}>
        <div className="brand"><Icon n="logo" s={40} /><div><div className="brand-name">CONCILIADOR</div><div className="brand-sub">PAYWAY · {marca}</div></div></div>
        <p className="note" style={{ margin: '18px 0 20px', fontSize: 14 }}>Ingresá con tu usuario. Tu nivel define qué módulos ves.</p>
        <div style={{ display: 'grid', gap: 10, position: 'relative', zIndex: 1 }}>
          <label className="lbl" htmlFor="u">Usuario</label>
          <input id="u" className="inp" autoComplete="username" value={u} onChange={(e) => setU(e.target.value)} required autoFocus />
          <label className="lbl" htmlFor="p">Contraseña</label>
          <input id="p" className="inp" type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} required />
          <div className="lbl" style={{ marginTop: 6 }}>Tema</div>
          <Paletas value={paleta} onChange={setPaleta} />
          <div className="err">{err}</div>
          <button className="btn" type="submit" disabled={busy}>{busy ? 'Ingresando…' : 'Ingresar'}</button>
        </div>
      </form>
    </section>
  )
}

export default function App() {
  const [paleta, setPaleta] = usePaleta()
  const [user, setUser] = useState(null)
  const [checking, setChecking] = useState(true)
  const [mod, setMod] = useState('conc')
  const [locked, setLocked] = useState(false)
  const [rango, setRango] = useState({ desde: haceDias(29), hasta: hoyISO() })
  const [tmp, setTmp] = useState(rango)
  const [estado, setEstado] = useState(null)
  const [docsTab, setDocsTab] = useState('usuario')
  const [casosTab, setCasosTab] = useState('casos')
  const [mensajes, setMensajes] = useState([])
  const [fab, setFab] = useState(false)
  const [vista, setVista] = useState('completa')
  const [comercio, setComercio] = useState('')
  const [marca, setMarca] = useState(CFG.empresa_nombre)
  const [cfgOk, setCfgOk] = useState(false)

  useEffect(() => {
    fijarVista('completa'); fijarComercio('')
    api.marca().then((m) => { setMarca(m.empresa_nombre); document.title = `Conciliador Payway · ${m.empresa_nombre}` }).catch(() => {})
    api.me().then(setUser).catch(() => {}).finally(() => setChecking(false))
  }, [])
  useEffect(() => { if (user) { fijarVista('completa'); setVista('completa'); fijarComercio(''); setComercio('') } }, [user])
  useEffect(() => {
    if (!user) { setCfgOk(false); return }
    api.config().then((c) => { cargarCfg(c); setMarca(c.empresa_nombre); document.title = `Conciliador Payway · ${c.empresa_nombre}` })
      .catch(() => {}).finally(() => setCfgOk(true))
  }, [user])
  useEffect(() => {
    const out = () => setUser(null)
    window.addEventListener('cp-logout', out)
    return () => window.removeEventListener('cp-logout', out)
  }, [])
  useEffect(() => { if (user && user.rol !== 'externo') api.estado().then(setEstado).catch(() => {}) }, [user])

  if (checking) return <div className="gridbg" />
  if (!user) return (<><div className="gridbg" /><Login onOk={setUser} paleta={paleta} setPaleta={setPaleta} marca={marca} /></>)
  if (!cfgOk) return <div className="gridbg" />

  const externo = user.rol === 'externo' // v40: usuario de la empresa: solo ve la conciliación de venta con el Commander
  const visibles = externo ? [] : MODULOS.filter((m) => m.roles.includes(user.rol) && (!m.ventas || CFG.mod_ventas) && (!m.desglose || CFG.mod_desglose))
  const commander = CFG.mod_commander && MOD_COMMANDER.roles.includes(user.rol) ? [MOD_COMMANDER] : []
  const actual = [...visibles, ...commander, { id: 'docs', t: 'Docs' }].find((m) => m.id === mod) || visibles[0] || commander[0] || { id: 'docs', t: 'Docs' }
  const ir = (id) => { setMod(id); setLocked(true); window.scrollTo({ top: 0, behavior: 'smooth' }) }
  const salir = async () => { try { await api.logout() } catch { /* nada */ } fijarVista('completa'); fijarComercio(''); setUser(null) }
  const esAdmin = user.rol === 'admin'
  // v27: el selector de vista existe solo donde hay switch de medios (instancias con venta completa)
  const conVista = esAdmin && CFG.mod_ventas
  const cambiarVista = (v) => { fijarVista(v); setVista(v) }
  const cambiarComercio = (v) => { fijarComercio(v); setComercio(v) }
  const E = CFG.empresa_nombre
  const ult = estado && estado.ultima_corrida
  const aplicar = () => { if (tmp.desde && tmp.hasta && tmp.desde <= tmp.hasta) setRango(tmp) }
  const atajo = (dias) => { const r = { desde: haceDias(dias - 1), hasta: hoyISO() }; setTmp(r); setRango(r) }

  return (
    <>
      <div className="gridbg" />
      <div className="app">
        <nav className="railwrap" aria-label="Menú principal">
          <div className={'rail' + (locked ? ' locked' : '')} onMouseLeave={() => setLocked(false)}>
            <div className="rhead"><Icon n="logo" s={34} /><span className="t" style={{ font: '800 14px var(--fd)', letterSpacing: '.08em' }}>PAYWAY <span style={{ color: 'var(--c1)' }}>{E.toUpperCase()}</span></span></div>
            {visibles.map((m) => (
              <button key={m.id} className={'nav' + (actual.id === m.id ? ' on' : '')} onClick={() => ir(m.id)}>
                <Icon n={m.icon} /><span className="t">{m.t}</span>
              </button>
            ))}
            {commander.length > 0 && <div className="navsec"><span className="t">VENTA · COMMANDER</span></div>}
            {commander.map((m) => (
              <button key={m.id} className={'nav' + (actual.id === m.id ? ' on' : '')} onClick={() => ir(m.id)}>
                <Icon n={m.icon} /><span className="t">{m.t}</span>
              </button>
            ))}
            <div className="spacer" />
            <button className={'nav' + (actual.id === 'docs' ? ' on' : '')} onClick={() => ir('docs')}><Icon n="docs" /><span className="t">Docs</span></button>
            <button className="nav" onClick={salir}><Icon n="out" /><span className="t">Salir</span></button>
          </div>
        </nav>
        <main>
          <header className="top">
            <div><div className="kicker">{E.toUpperCase()} · {actual.id === 'cmd' ? 'COMMANDER' : 'PAYWAY'}</div><h1>{actual.t}</h1></div>
            <div className="top-r">
              <Paletas value={paleta} onChange={setPaleta} />
              {!externo && actual.id !== 'cmd' && <span className="tag c1">● {ult ? `Datos al ${fecha(ult.fin)}` : 'Sin sincronizar todavía'}</span>}
              {conVista && actual.id !== 'cmd' && (
                <span className="vistasel" role="group" aria-label="Vista del tablero">
                  <button type="button" className={'chip' + (vista === 'completa' ? ' on' : '')} onClick={() => cambiarVista('completa')}>Vista completa</button>
                  <button type="button" className={'chip' + (vista === 'plusmar' ? ' on' : '')} onClick={() => cambiarVista('plusmar')}>Como lo ve {E}</button>
                </span>
              )}
              <span className="tag c2">{ROL[user.rol]}</span>
              <span className="avatar" title={user.nombre || user.usuario}>{(user.nombre || user.usuario).slice(0, 2).toUpperCase()}</span>
            </div>
          </header>
          {conVista && actual.id !== 'cmd' && (
            <div className={'vista-aviso ' + vista}>
              {vista === 'completa'
                ? <><b>Vista completa</b> · incluye los medios apagados en Medios de pago (fuera del alcance {E}). Solo la ven los Admin.</>
                : <><b>Como lo ve {E}</b> · solo los medios prendidos en Medios de pago: exactamente lo que ven los usuarios de {E} y lo que sale en los mails.</>}
            </div>
          )}
          {CFG.selector_comercio && !actual.ventas && !['docs', 'users', 'sync', 'cont', 'cmd'].includes(actual.id) && <SelectorComercio key={vista} valor={comercio} onChange={cambiarComercio} />}
          {actual.rango && (
            <div className="filters">
              <label>Desde<input className="inp" type="date" value={tmp.desde} max={tmp.hasta} onChange={(e) => setTmp({ ...tmp, desde: e.target.value })} /></label>
              <label>Hasta<input className="inp" type="date" value={tmp.hasta} min={tmp.desde} onChange={(e) => setTmp({ ...tmp, hasta: e.target.value })} /></label>
              <button className="btn sm" onClick={aplicar}>Aplicar</button>
              <button className="btn ghost sm" onClick={() => atajo(7)}>7 días</button>
              <button className="btn ghost sm" onClick={() => atajo(30)}>30 días</button>
              <button className="btn ghost sm" onClick={() => atajo(90)}>90 días</button>
              <button className="btn ghost sm" onClick={() => atajo(180)}>180 días</button>
              {estado && estado.fecha_min && <span className="note" style={{ margin: '0 0 8px' }}>Datos guardados del {fecha(estado.fecha_min)} al {fecha(estado.fecha_max)}</span>}
            </div>
          )}
          <React.Fragment key={vista + '|' + comercio}>
          {actual.id === 'conc' && <Conciliacion rango={rango} user={user} irA={(id, tab) => { if (id === 'casos') setCasosTab(tab || 'casos'); ir(id) }}
            irFecha={(f) => { const r = { desde: f, hasta: f }; setTmp(r); setRango(r) }} />}
          {actual.id === 'proy' && <Proyeccion rango={rango} />}
          {actual.id === 'imp' && <Impuestos rango={rango} />}
          {actual.id === 'desg' && <Desglose />}
          {actual.id === 'camb' && <Cambios rango={rango} />}
          {actual.id === 'cal' && <Calendario />}
          {actual.id === 'aran' && <Aranceles rango={rango} user={user} />}
          {actual.id === 'casos' && <Casos key={casosTab} rango={rango} user={user} tabInicial={casosTab} />}
          {actual.id === 'banco' && <Banco rango={rango} user={user} />}
          {actual.id === 'inf' && <Informe />}
          {actual.id === 'resto' && <Resto rango={rango} user={user} />}
          {actual.id === 'medios' && <MediosPago />}
          {actual.id === 'cmd' && <ConciliacionCommander user={user} />}
          {actual.id === 'ctrl' && <Control rango={rango} user={user} />}
          {actual.id === 'sync' && <Sincronizacion user={user} />}
          {actual.id === 'asis' && <div className="card"><Maxi /><Chat mensajes={mensajes} setMensajes={setMensajes} /></div>}
          {actual.id === 'cont' && <Contable onDocs={() => { setDocsTab('relevar'); ir('docs') }} />}
          {actual.id === 'users' && <Usuarios user={user} />}
          {actual.id === 'docs' && <Docs tab={docsTab} setTab={setDocsTab} user={user} />}
          </React.Fragment>
        </main>
      </div>
      {actual.id !== 'asis' && actual.id !== 'cmd' && !externo && (
        <>
          {fab && (
            <div className="fab-panel" role="dialog" aria-label="Asistente">
              <div className="fab-head"><h2 style={{ margin: 0 }}>Asistente</h2>
                <span style={{ display: 'flex', gap: 6 }}>
                  <button className="btn ghost sm" onClick={() => { setFab(false); ir('asis') }}>Ampliar</button>
                  <button className="btn ghost sm" onClick={() => setFab(false)}>Cerrar</button>
                </span></div>
              <Chat mensajes={mensajes} setMensajes={setMensajes} compacto />
            </div>
          )}
          <button className="fab" aria-label={fab ? 'Cerrar asistente' : 'Abrir asistente'} onClick={() => setFab(!fab)}><Icon n="bot" s={28} /></button>
        </>
      )}
    </>
  )
}
