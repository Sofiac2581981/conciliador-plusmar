import React, { useState } from 'react'
import { api } from '../api.js'
import { fecha, money, num } from '../format.js'
import { Cargando, ErrorBox, Kpi, Maxi, useAsync } from '../components/ui.jsx'

function parseCSV(texto) {
  const prim = texto.split(/\r?\n/).slice(0, 10).join('\n')
  const sep = [';', '\t', ','].map((s) => [s, (prim.match(new RegExp(s === '\t' ? '\t' : '\\' + s, 'g')) || []).length]).sort((a, b) => b[1] - a[1])[0][0]
  const filas = []; let fila = []; let campo = ''; let q = false
  for (let i = 0; i < texto.length; i++) {
    const c = texto[i]
    if (q) { if (c === '"') { if (texto[i + 1] === '"') { campo += '"'; i++ } else q = false } else campo += c; continue }
    if (c === '"') q = true
    else if (c === sep) { fila.push(campo.trim()); campo = '' }
    else if (c === '\n' || c === '\r') { if (c === '\r' && texto[i + 1] === '\n') i++; fila.push(campo.trim()); filas.push(fila); fila = []; campo = '' }
    else campo += c
  }
  if (campo || fila.length) { fila.push(campo.trim()); filas.push(fila) }
  return filas.filter((f) => f.some((x) => x !== ''))
}
const aFecha = (s) => {
  s = (s || '').trim().slice(0, 10)
  let m = s.match(/^(\d{4})-(\d{2})-(\d{2})/); if (m) return `${m[1]}-${m[2]}-${m[3]}`
  m = s.match(/^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})/)
  if (m) { const y = m[3].length === 2 ? '20' + m[3] : m[3]; return `${y}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` }
  return null
}
const aNum = (s) => {
  s = (s || '').replace(/[$\s]/g, '')
  if (!s) return null
  const neg = /^\(.*\)$/.test(s) || s.startsWith('-')
  s = s.replace(/[()-]/g, '')
  if (s.includes(',') && s.lastIndexOf(',') > s.lastIndexOf('.')) s = s.replace(/\./g, '').replace(',', '.')
  else s = s.replace(/,/g, '')
  const n = Number(s)
  return isNaN(n) ? null : (neg ? -n : n)
}

export default function Banco({ rango, user }) {
  const [ver, setVer] = useState(0)
  const b = useAsync(() => api.banco({ ...rango }), [rango.desde, rango.hasta, ver])
  return (
    <>
      <Importar onListo={() => setVer(ver + 1)} />
      {b.loading && !b.data ? <Cargando /> : b.error ? <ErrorBox msg={b.error} /> : <Resultado d={b.data} user={user} onCambio={() => setVer(ver + 1)} />}
    </>
  )
}

function Importar({ onListo }) {
  const [archivo, setArchivo] = useState(null)
  const [filas, setFilas] = useState([])
  const [enc, setEnc] = useState(0)
  const [map, setMap] = useState({ fecha: '', importe: '', descripcion: '' })
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const leer = (f) => {
    setMsg(''); setArchivo(f)
    const r = new FileReader()
    r.onload = () => {
      const t = parseCSV(String(r.result))
      const maxCols = Math.max(...t.map((x) => x.length))
      const e = Math.max(0, t.findIndex((x) => x.length === maxCols))
      setFilas(t); setEnc(e)
      const h = (t[e] || []).map((x) => x.toLowerCase())
      const busca = (...ks) => { const i = h.findIndex((x) => ks.some((k) => x.includes(k))); return i >= 0 ? String(i) : '' }
      setMap({ fecha: busca('fecha'), importe: busca('crédito', 'credito', 'importe', 'monto'), descripcion: busca('concepto', 'descrip', 'detalle', 'referencia') })
    }
    r.readAsText(f, 'utf-8')
  }
  const cab = filas[enc] || []
  const datos = filas.slice(enc + 1)
  const vista = datos.slice(0, 5).map((f) => ({ fecha: aFecha(f[map.fecha]), importe: aNum(f[map.importe]), descripcion: f[map.descripcion] || '' }))
  const subir = async () => {
    if (map.fecha === '' || map.importe === '') { setMsg('Elegí la columna de fecha y la de importe'); return }
    const todas = datos.map((f) => ({ fecha: aFecha(f[map.fecha]), importe: aNum(f[map.importe]), descripcion: f[map.descripcion] || '' }))
      .filter((x) => x.fecha && x.importe !== null)
    setBusy(true); setMsg('')
    try {
      let ok = 0
      for (let i = 0; i < todas.length; i += 2000) {
        const r = await api.bancoImportar({ archivo: archivo.name, filas: todas.slice(i, i + 2000), primero: i === 0 })
        ok += r.cargadas
      }
      setMsg(`Se cargaron ${ok} movimientos de ${archivo.name}.`); setFilas([]); setArchivo(null); onListo()
    } catch (e) { setMsg(e.message) } finally { setBusy(false) }
  }
  return (
    <div className="card" style={{ marginBottom: 16 }}><Maxi /><h2>Cargar extracto bancario</h2>
      <p className="note">Subí el extracto de la cuenta donde deposita Payway, en CSV (desde el home banking o Excel → Guardar como CSV). Elegís qué columna es la fecha, cuál el importe del crédito y cuál la descripción. El archivo se procesa en tu navegador y solo se guardan fecha, importe y descripción.</p>
      <input type="file" accept=".csv,.txt" onChange={(e) => e.target.files[0] && leer(e.target.files[0])} />
      {filas.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <div className="filters" style={{ marginBottom: 10 }}>
            <label>Fila de encabezados<input className="inp" type="number" min="1" max={filas.length} value={enc + 1} onChange={(e) => setEnc(Math.max(0, Number(e.target.value) - 1))} style={{ width: 90 }} /></label>
            {['fecha', 'importe', 'descripcion'].map((k) => (
              <label key={k}>{k === 'importe' ? 'Importe (crédito)' : k === 'fecha' ? 'Fecha' : 'Descripción'}
                <select className="inp" value={map[k]} onChange={(e) => setMap({ ...map, [k]: e.target.value })}>
                  <option value="">—</option>{cab.map((c, i) => <option key={i} value={i}>{c || `Columna ${i + 1}`}</option>)}</select></label>))}
            <button className="btn sm" disabled={busy} onClick={subir}>{busy ? 'Cargando…' : `Cargar ${datos.length} renglones`}</button>
          </div>
          <div className="tscroll"><table><thead><tr><th>Fecha leída</th><th className="num">Importe leído</th><th>Descripción</th></tr></thead>
            <tbody>{vista.map((v, i) => <tr key={i}><td>{v.fecha ? fecha(v.fecha) : <span className="tag bad">no se entiende</span>}</td><td className="num">{v.importe !== null ? money(v.importe) : '—'}</td><td>{v.descripcion}</td></tr>)}</tbody></table></div>
        </div>
      )}
      <p className="note" style={{ marginTop: 8 }}>{msg}</p>
    </div>
  )
}

function Resultado({ d, user, onCambio }) {
  const t = d.totales
  const borrar = async (a) => { if (window.confirm(`¿Borrar los movimientos de ${a}?`)) { await api.bancoBorrar(a); onCambio() } }
  return (
    <>
      <div className="grid g4">
        <Kpi hero k="Liquidaciones acreditadas en el banco" v={`${num(t.conciliadas)} de ${num(t.liquidaciones)}`} cls="ok" />
        <Kpi k="Pagadas por Payway sin acreditación" v={num(t.sin_acreditar)} cls={t.sin_acreditar ? 'bad' : 'ok'} s={money(t.importe_sin_acreditar)} />
        <Kpi k="Créditos del banco sin liquidación" v={num(d.creditos_sin_liquidacion.length)} cls={d.creditos_sin_liquidacion.length ? 'warn' : 'ok'} />
        <Kpi k="Movimientos cargados en el rango" v={num(t.movimientos)} />
      </div>
      {!d.archivos.length && <div className="card" style={{ marginBottom: 16 }}><p className="note" style={{ margin: 0 }}>Todavía no se cargó ningún extracto. Mientras tanto, todas las liquidaciones figuran sin acreditación.</p></div>}
      <div className="grid g2">
        <div className="card"><Maxi /><h2>Pagadas por Payway sin acreditación</h2>
          <p className="note">Liquidaciones con neto a favor y fecha de pago en el rango, sin un crédito del mismo neto (± $ 1) en el banco entre 1 día antes y 3 días después. Las liquidaciones de devoluciones (neto negativo) no entran.</p>
          <div className="tscroll" style={{ maxHeight: 380 }}><table><thead><tr><th>Liquidación</th><th>Fecha pago</th><th className="num">Neto</th></tr></thead>
            <tbody>{d.sin_acreditar.map((l) => <tr key={l.nro_liq}><td className="mono">{l.nro_liq}</td><td>{fecha(l.fecha_de_pago)}</td><td className="num">{money(l.neto)}</td></tr>)}</tbody></table>
            {!d.sin_acreditar.length && <div className="empty">Todas acreditadas</div>}</div>
        </div>
        <div className="card"><Maxi /><h2>Créditos del banco sin liquidación</h2>
          <p className="note">Ingresos del extracto que no coinciden con ninguna liquidación. Pueden ser otros ingresos de la cuenta.</p>
          <div className="tscroll" style={{ maxHeight: 380 }}><table><thead><tr><th>Fecha</th><th className="num">Importe</th><th>Descripción</th></tr></thead>
            <tbody>{d.creditos_sin_liquidacion.map((m) => <tr key={m.id}><td>{fecha(m.fecha)}</td><td className="num">{money(m.importe)}</td><td>{m.descripcion}</td></tr>)}</tbody></table>
            {!d.creditos_sin_liquidacion.length && <div className="empty">Sin créditos sueltos</div>}</div>
        </div>
      </div>
      <div className="grid g2">
        <div className="card"><Maxi /><h2>Acreditadas</h2>
          <div className="tscroll" style={{ maxHeight: 380 }}><table><thead><tr><th>Liquidación</th><th>Fecha pago</th><th>Fecha banco</th><th className="num">Neto</th><th className="num">Banco</th></tr></thead>
            <tbody>{d.conciliadas.map((l) => <tr key={l.nro_liq}><td className="mono">{l.nro_liq}</td><td>{fecha(l.fecha_de_pago)}</td><td>{fecha(l.fecha_banco)}</td><td className="num">{money(l.neto)}</td><td className="num">{money(l.importe_banco)}</td></tr>)}</tbody></table>
            {!d.conciliadas.length && <div className="empty">Sin coincidencias todavía</div>}</div>
        </div>
        <div className="card"><Maxi /><h2>Extractos cargados</h2>
          <div className="tscroll"><table><thead><tr><th>Archivo</th><th className="num">Movimientos</th><th>Desde</th><th>Hasta</th><th>Cargado</th><th></th></tr></thead>
            <tbody>{d.archivos.map((a) => <tr key={a.archivo}><td>{a.archivo}</td><td className="num">{num(a.filas)}</td><td>{fecha(a.desde)}</td><td>{fecha(a.hasta)}</td><td>{fecha(a.cargado)}</td>
              <td>{user.rol === 'admin' && <button className="btn ghost sm" onClick={() => borrar(a.archivo)}>Borrar</button>}</td></tr>)}</tbody></table>
            {!d.archivos.length && <div className="empty">Ninguno</div>}</div>
        </div>
      </div>
    </>
  )
}
