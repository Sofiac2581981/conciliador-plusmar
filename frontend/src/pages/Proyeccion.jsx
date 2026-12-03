import React from 'react'
import { api } from '../api.js'
import { BUCKETS, money, num, pct } from '../format.js'
import { BarRows, Cargando, ErrorBox, Kpi, LineChart, useAsync, Maxi } from '../components/ui.jsx'

export default function Proyeccion({ rango }) {
  const k = useAsync(() => api.kpis({ ...rango }), [rango.desde, rango.hasta])
  if (k.loading && !k.data) return <Cargando />
  if (k.error) return <ErrorBox msg={k.error} />
  const { buckets, diario, cobros, totales, plazo } = k.data
  const tot = buckets.reduce((a, b) => a + (b.importe_cobrado || 0), 0) || 1
  const b = (n) => buckets.find((x) => x.bucket === n) || { importe_cobrado: 0, operaciones: 0 }
  return (
    <>
      <div className="grid g4">
        {[1, 2, 3, 4].map((n) => (
          <Kpi key={n} hero={n === 1} k={BUCKETS[n]} v={money(b(n).importe_cobrado)} cls={n === 4 ? 'warn' : n === 3 ? 'c2' : ''}
            s={`${pct((b(n).importe_cobrado / tot) * 100)} · ${num(b(n).operaciones)} operaciones`} />
        ))}
      </div>
      <div className="grid g2">
        <div className="card"><Maxi />
          <h2>Venta del día vs. cobros de Payway</h2>
          <p className="note">Venta bruta por fecha de venta y lo que Payway pagó por fecha de pago, en el mismo rango.</p>
          <LineChart series={[
            { name: 'Venta bruta', color: 'var(--c1)', points: diario.map((d) => ({ x: d.fecha, y: d.venta })) },
            { name: 'Cobrado por Payway', color: 'var(--c2)', points: cobros.map((d) => ({ x: d.fecha, y: d.cobrado })) }
          ]} />
        </div>
        <div className="card"><Maxi />
          <h2>Plazo de cobro</h2>
          <p className="note">Días entre la venta y la fecha de pago informada por Payway.</p>
          <BarRows items={buckets} valueKey="importe_cobrado" labelFn={(i) => BUCKETS[i.bucket] || '—'}
            colorFn={(i) => (i.bucket === 4 ? 'f-warn' : i.bucket === 3 ? 'f-c2' : 'f-c1')} />
          <div className="grid g3" style={{ marginTop: 16, marginBottom: 0 }}>
            <Kpi k="Promedio" v={plazo.promedio != null ? `${String(plazo.promedio).replace('.', ',')} días` : '—'} />
            <Kpi k="Máximo" v={plazo.maximo != null ? `${num(plazo.maximo)} días` : '—'} />
            <Kpi k="Pendiente de cobro" v={money(totales.pendiente)} cls="warn" />
          </div>
        </div>
      </div>
    </>
  )
}
