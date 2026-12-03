import React, { useEffect, useRef, useState } from 'react'
import { money, num } from '../format.js'

const P = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round' }
export const Icon = ({ n, s = 22 }) => {
  const d = {
    conc: <path d="M4 12h6l2-5 3 10 2-5h3" />,
    proy: <path d="M4 19V5M4 19h16M8 15l4-4 3 3 5-6" />,
    imp: <><path d="M7 3h10v18l-5-3-5 3z" /><path d="M10 9h4M10 13h4" /></>,
    desg: <><path d="M5 4h14v16H5z" /><path d="M8 8h5M8 12h8M8 16h3M15 15.5l1.5 1.5 3-3" /></>,
    hist: <><circle cx="12" cy="12" r="8" /><path d="M12 8v4l3 2" /></>,
    sync: <><path d="M20 11a8 8 0 0 0-14.5-4.5L4 8" /><path d="M4 4v4h4" /><path d="M4 13a8 8 0 0 0 14.5 4.5L20 16" /><path d="M20 20v-4h-4" /></>,
    users: <><circle cx="9" cy="8" r="3.5" /><path d="M3 20c0-3.5 3-6 6-6s6 2.5 6 6M16 4.5a3.5 3.5 0 0 1 0 7M18 14c2 .8 3 3 3 6" /></>,
    docs: <><path d="M6 3h9l4 4v14H6z" /><path d="M14 3v5h5M9 13h7M9 17h7" /></>,
    out: <path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10" />,
    cont: <><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 7h8M8 11h2M12 11h2M16 11h0M8 15h2M12 15h2M8 18h8" /></>,
    cal: <><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M4 10h16M9 3v4M15 3v4M8 14h2M12 14h2M8 17h2" /></>,
    aran: <><circle cx="12" cy="12" r="8" /><path d="M9 15l6-6M9.5 9.5h.01M14.5 14.5h.01" /></>,
    casos: <><path d="M4 7h16v12H4z" /><path d="M9 7V5h6v2M4 12h16" /></>,
    banco: <><path d="M3 10l9-5 9 5M5 10v8M9.5 10v8M14.5 10v8M19 10v8M3 20h18" /></>,
    inf: <><path d="M6 3h12v18H6z" /><path d="M9 8h6M9 12h6M9 16h3" /></>,
    resto: <><path d="M4 7h16M4 12h10M4 17h7" /><circle cx="18" cy="16" r="3" /></>,
    medios: <><rect x="3" y="8" width="18" height="8" rx="4" /><circle cx="16" cy="12" r="2.5" /></>,
    ctrl: <><path d="M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7z" /><path d="M8.5 12l2.5 2.5 4.5-5" /></>,
    cmd: <><path d="M4 6h7v12H4zM13 6h7v12h-7z" /><path d="M6.5 10h2M6.5 13h2M15.5 10h2M15.5 13h2" /></>,
    bot: <><rect x="4" y="7" width="16" height="12" rx="4" /><path d="M12 3v4M9 12h.01M15 12h.01M9 16h6" /></>,
    logo: <><rect x="2" y="6" width="20" height="13" rx="3" /><path d="M2 10h20" stroke="var(--c2)" /></>
  }[n]
  return <svg width={s} height={s} viewBox="0 0 24 24" {...P} aria-hidden="true">{d}</svg>
}

export const PALETAS = [['neon', 'Neón noche'], ['abismo', 'Azul profundo'], ['aurora', 'Aurora'], ['glaciar', 'Glaciar'], ['lavanda', 'Lavanda']]
export function Paletas({ value, onChange }) {
  return (
    <div className="palettes" role="group" aria-label="Tema">
      {PALETAS.map(([id, n]) => (
        <button key={id} type="button" className="sw" data-p={id} aria-pressed={value === id} onClick={() => onChange(id)}>
          <i aria-hidden="true" />{n}
        </button>
      ))}
    </div>
  )
}

export const Kpi = ({ k, v, s, cls = '', hero, onClick, activo, ayuda }) => (
  <div className={'kpi' + (hero ? ' hero' : '') + (onClick ? ' click' : '') + (activo ? ' activo' : '')}
    onClick={onClick} role={onClick ? 'button' : undefined} tabIndex={onClick ? 0 : undefined} title={ayuda}
    onKeyDown={onClick ? (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick() } } : undefined}>
    <Maxi />
    <div className="k">{k}</div>
    <div className={'v ' + cls}>{v}</div>
    {s ? <div className="s">{s}</div> : null}
  </div>
)

export function BarRows({ items, valueKey, labelFn, colorFn, fmt = money, onClick }) {
  const max = Math.max(1, ...items.map((i) => Math.abs(i[valueKey] || 0)))
  return (
    <div className="rows">
      {items.map((i, idx) => (
        <div key={idx} className={'row' + (onClick ? ' click' : '')} onClick={onClick ? () => onClick(i) : undefined}>
          <span>{labelFn(i)}</span>
          <div className="bar"><span className={colorFn ? colorFn(i) : 'f-c1'} style={{ width: `${(Math.abs(i[valueKey] || 0) / max) * 100}%` }} /></div>
          <span className="mono right">{fmt(i[valueKey])}</span>
        </div>
      ))}
      {!items.length && <div className="empty">Sin datos para el rango elegido</div>}
    </div>
  )
}

export function LineChart({ series, height = 260 }) {
  // series: [{name, color, points:[{x:'YYYY-MM-DD', y:number}]}]
  const [tip, setTip] = useState(null)
  const xs = [...new Set(series.flatMap((s) => s.points.map((p) => p.x)))].sort()
  if (!xs.length) return <div className="empty">Sin datos para el rango elegido</div>
  const W = 900, H = height, L = 80, R = 14, T = 12, B = 34
  const ys = series.flatMap((s) => s.points.map((p) => p.y || 0))
  const maxY = Math.max(1, ...ys), minY = Math.min(0, ...ys)
  const x = (v) => L + (xs.length === 1 ? (W - L - R) / 2 : (xs.indexOf(v) / (xs.length - 1)) * (W - L - R))
  const y = (v) => T + (1 - (v - minY) / (maxY - minY || 1)) * (H - T - B)
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => minY + t * (maxY - minY))
  const step = Math.max(1, Math.ceil(xs.length / 8))
  const short = (v) => (Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(1).replace('.', ',') + ' M' : Math.abs(v) >= 1e3 ? Math.round(v / 1e3) + ' k' : Math.round(v))
  return (
    <div style={{ position: 'relative' }}>
      <div className="legend">{series.map((s) => <span key={s.name}><i style={{ background: s.color }} />{s.name}</span>)}</div>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Gráfico de evolución diaria"
        onMouseLeave={() => setTip(null)}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--line)" strokeDasharray="3 4" />
            <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize="14" fill="var(--muted)" fontFamily="JetBrains Mono, monospace">{short(t)}</text>
          </g>
        ))}
        {xs.map((v, i) => i % step === 0 && (
          <text key={v} x={x(v)} y={H - 10} textAnchor="middle" fontSize="14" fill="var(--muted)">{v.slice(8, 10)}/{v.slice(5, 7)}</text>
        ))}
        {series.map((s) => {
          const pts = s.points.filter((p) => xs.includes(p.x)).sort((a, b) => (a.x < b.x ? -1 : 1))
          const dPath = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.x)},${y(p.y || 0)}`).join(' ')
          return (
            <g key={s.name}>
              <path d={dPath} fill="none" stroke={s.color} strokeWidth="2.4" style={{ filter: `drop-shadow(0 0 4px ${s.color})` }} />
              {pts.map((p) => <circle key={p.x} cx={x(p.x)} cy={y(p.y || 0)} r="3" fill={s.color} />)}
            </g>
          )
        })}
        {xs.map((v) => (
          <rect key={v} x={x(v) - 6} y={T} width="12" height={H - T - B} fill="transparent" onMouseEnter={() => setTip(v)} />
        ))}
        {tip && <line x1={x(tip)} x2={x(tip)} y1={T} y2={H - B} stroke="var(--c1)" strokeOpacity=".5" />}
      </svg>
      {tip && (
        <div className="card" style={{ position: 'absolute', top: 30, left: 80, padding: '10px 12px', fontSize: 12, pointerEvents: 'none' }}>
          <div className="mono">{tip.split('-').reverse().join('/')}</div>
          {series.map((s) => {
            const p = s.points.find((q) => q.x === tip)
            return <div key={s.name}><span style={{ color: s.color }}>●</span> {s.name}: <b className="mono">{money(p ? p.y : 0)}</b></div>
          })}
        </div>
      )}
    </div>
  )
}

export function Pager({ total, pagina, porPagina, onPage }) {
  const paginas = Math.max(1, Math.ceil(total / porPagina))
  return (
    <div className="pager">
      <span>{num(total)} renglones · página {pagina} de {paginas}</span>
      <span style={{ display: 'flex', gap: 8 }}>
        <button className="btn ghost sm" disabled={pagina <= 1} onClick={() => onPage(pagina - 1)}>Anterior</button>
        <button className="btn ghost sm" disabled={pagina >= paginas} onClick={() => onPage(pagina + 1)}>Siguiente</button>
      </span>
    </div>
  )
}

export function useAsync(fn, deps) {
  const [st, setSt] = useState({ loading: true, data: null, error: null })
  useEffect(() => {
    let vivo = true
    setSt((s) => ({ ...s, loading: true, error: null }))
    fn().then((data) => vivo && setSt({ loading: false, data, error: null }))
      .catch((e) => vivo && setSt({ loading: false, data: null, error: e.message }))
    return () => { vivo = false }
  }, deps) // eslint-disable-line
  return st
}

export const Cargando = () => <div className="empty"><span className="spinner" /> Cargando…</div>
export const ErrorBox = ({ msg }) => <div className="card" style={{ borderColor: 'var(--danger)' }}><b>No se pudo cargar.</b> <span className="note">{msg}</span></div>

// Botón para maximizar el objeto que lo contiene (tarjeta o indicador) a toda la pantalla y restaurarlo
export function Maxi() {
  const ref = useRef(null)
  const [max, setMax] = useState(false)
  useEffect(() => {
    const obj = ref.current && ref.current.parentElement
    if (!obj) return
    obj.classList.toggle('maximizado', max)
    document.body.classList.toggle('hay-max', max)
    if (!max) return
    const tecla = (e) => { if (e.key === 'Escape') setMax(false) }
    window.addEventListener('keydown', tecla)
    return () => { window.removeEventListener('keydown', tecla); obj.classList.remove('maximizado'); document.body.classList.remove('hay-max') }
  }, [max])
  return (
    <button ref={ref} type="button" className="maxbtn" title={max ? 'Restaurar (Esc)' : 'Maximizar'} aria-label={max ? 'Restaurar' : 'Maximizar'}
      onClick={(e) => { e.stopPropagation(); setMax((m) => !m) }}>
      {max
        ? <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" /></svg>
        : <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></svg>}
    </button>
  )
}
