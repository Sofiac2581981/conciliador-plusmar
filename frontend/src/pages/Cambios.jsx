import React from 'react'
import { api } from '../api.js'
import { fecha, num, visible } from '../format.js'
import { Cargando, ErrorBox, useAsync, Maxi } from '../components/ui.jsx'

export default function Cambios({ rango }) {
  const c = useAsync(() => api.cambios({ ...rango }), [rango.desde, rango.hasta])
  if (c.loading && !c.data) return <Cargando />
  if (c.error) return <ErrorBox msg={c.error} />
  return (
    <>
      <p className="note">Cambios de estado detectados en las sincronizaciones dentro del rango (fecha en que se detectó el cambio): pagos que se acreditaron, valores en revisión, devoluciones y reclasificaciones.</p>
      <div className="grid g2">
        <div className="card"><Maxi /><h2>Resumen de cambios</h2>
          <div className="tscroll"><table><thead><tr><th>Campo</th><th>Antes</th><th>Ahora</th><th className="num">Cantidad</th></tr></thead>
            <tbody>{c.data.resumen.map((r, i) => <tr key={i}><td>{r.campo}</td><td>{visible(r.valor_anterior) || '—'}</td><td>{visible(r.valor_nuevo) || '—'}</td><td className="num">{num(r.cantidad)}</td></tr>)}</tbody></table>
            {!c.data.resumen.length && <div className="empty">Sin cambios en el rango</div>}</div>
        </div>
        <div className="card"><Maxi /><h2>Últimos cambios</h2>
          <div className="tscroll" style={{ maxHeight: 460 }}><table><thead><tr><th>Detectado</th><th>Localizador</th><th>Boleto</th><th>Campo</th><th>Antes</th><th>Ahora</th></tr></thead>
            <tbody>{c.data.filas.map((r) => <tr key={r.id}><td>{fecha(r.detectado_en)}</td><td className="mono">{r.localizador || r.orderIdgral}</td><td className="mono">{r.Boletos || '—'}</td><td>{r.campo}</td><td>{visible(r.valor_anterior) || '—'}</td><td>{visible(r.valor_nuevo) || '—'}</td></tr>)}</tbody></table>
            {!c.data.filas.length && <div className="empty">Sin cambios en el rango</div>}</div>
        </div>
      </div>
    </>
  )
}
