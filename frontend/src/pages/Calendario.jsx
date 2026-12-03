import React, { useState } from 'react'
import { api } from '../api.js'
import { money, num } from '../format.js'
import { Cargando, ErrorBox, Kpi, Maxi, useAsync } from '../components/ui.jsx'

const DIAS = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom']
const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
const corto = (v) => (v == null ? '' : Math.abs(v) >= 1e6 ? '$ ' + (v / 1e6).toFixed(1).replace('.', ',') + ' M' : '$ ' + Math.round(v / 1e3) + ' k')

export default function Calendario() {
  const hoy = new Date()
  const [mes, setMes] = useState(`${hoy.getFullYear()}-${String(hoy.getMonth() + 1).padStart(2, '0')}`)
  const [sel, setSel] = useState(null)
  const c = useAsync(() => api.calendario(mes), [mes])
  const mover = (n) => { const [y, m] = mes.split('-').map(Number); const d = new Date(y, m - 1 + n, 1); setMes(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`); setSel(null) }
  if (c.loading && !c.data) return <Cargando />
  if (c.error) return <ErrorBox msg={c.error} />
  const [y, m] = mes.split('-').map(Number)
  const primero = new Date(y, m - 1, 1)
  const offset = (primero.getDay() + 6) % 7
  const total = new Date(y, m, 0).getDate()
  const porDia = Object.fromEntries(c.data.dias.map((d) => [d.fecha, d]))
  const hoyISO = hoy.toISOString().slice(0, 10)
  const celdas = [...Array(offset).fill(null), ...Array.from({ length: total }, (_, i) => `${mes}-${String(i + 1).padStart(2, '0')}`)]
  const dSel = sel && porDia[sel]
  return (
    <>
      <div className="grid g4">
        <Kpi hero k={`Cobrado en ${MESES[m - 1]}`} v={money(c.data.totales.cobrado_neto)} s="neto depositado por Payway" />
        <Kpi k="Por cobrar (estimado)" v={money(c.data.totales.estimado_neto)} cls="warn" s="presentado y pendiente, neto estimado" />
        <Kpi k="Total del mes" v={money((c.data.totales.cobrado_neto || 0) + (c.data.totales.estimado_neto || 0))} s="cobrado + por cobrar" />
        <Kpi k="Neto sobre bruto" v={`${(c.data.ratio_neto * 100).toFixed(2).replace('.', ',')} %`} s="promedio de los últimos 60 días" />
      </div>
      <div className="card">
        <Maxi />
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 }}>
          <button className="btn ghost sm" onClick={() => mover(-1)}>◀</button>
          <h2 style={{ margin: 0, minWidth: 190, textAlign: 'center', textTransform: 'capitalize' }}>{MESES[m - 1]} {y}</h2>
          <button className="btn ghost sm" onClick={() => mover(1)}>▶</button>
          <span className="note" style={{ margin: '0 0 0 10px' }}><span style={{ color: 'var(--ok-t)' }}>●</span> cobrado &nbsp; <span style={{ color: 'var(--warn-t)' }}>●</span> por cobrar (fecha estimada de Payway)</span>
        </div>
        <div className="cal">
          {DIAS.map((d) => <div key={d} className="cal-h">{d}</div>)}
          {celdas.map((f, i) => {
            if (!f) return <div key={'v' + i} />
            const d = porDia[f] || {}
            return (
              <button key={f} className={'cal-d' + (f === hoyISO ? ' hoy' : '') + (sel === f ? ' sel' : '') + (d.cobrado_neto || d.estimado_neto ? ' con' : '')} onClick={() => setSel(f)}>
                <span className="cal-n">{Number(f.slice(8))}</span>
                {d.cobrado_neto != null && <span className="cal-v ok">{corto(d.cobrado_neto)}</span>}
                {d.estimado_neto != null && <span className="cal-v warn">{corto(d.estimado_neto)}</span>}
              </button>
            )
          })}
        </div>
        {sel && (
          <div className="card" style={{ marginTop: 14 }}>
            <h2>{sel.split('-').reverse().join('/')}</h2>
            {dSel ? (
              <div className="kv">
                <div>Cobrado neto</div><div className="mono">{money(dSel.cobrado_neto)}{dSel.liquidaciones ? ` · ${num(dSel.liquidaciones)} liquidaciones` : ''}</div>
                <div>Cobrado bruto</div><div className="mono">{money(dSel.cobrado_bruto)}</div>
                <div>Por cobrar (neto estimado)</div><div className="mono">{money(dSel.estimado_neto)}{dSel.estimado_operaciones ? ` · ${num(dSel.estimado_operaciones)} operaciones` : ''}</div>
                <div>Por cobrar (bruto)</div><div className="mono">{money(dSel.estimado_bruto)}</div>
              </div>
            ) : <p className="note">Sin cobros ni pagos estimados ese día.</p>}
          </div>
        )}
      </div>
    </>
  )
}
