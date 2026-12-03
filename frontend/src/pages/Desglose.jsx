import React, { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import { fecha, money, num, pct } from '../format.js'
import { Cargando, ErrorBox, Kpi, Maxi } from '../components/ui.jsx'

// v28: Desglose impositivo de las liquidaciones de Payway, igual al bloque "Desglose de descuentos" del resumen mensual,
// con la imputación contable de cada renglón (Gasto / Crédito Fiscal).
const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
const nombreMes = (m) => { const [a, n] = (m || '').split('-'); return n ? `${MESES[Number(n) - 1]} ${a}` : m }

function filasTabla(d) {
  // renglones únicos (en el orden del total) con el importe de cada comercio
  const cols = d.comercios
  const porClave = (b) => Object.fromEntries(b.lineas.map((x) => [x.clave, x.importe]))
  const mapas = cols.map(porClave)
  const lineas = d.total.lineas.map((x) => ({ ...x, valores: mapas.map((m) => m[x.clave] || 0), total: x.importe }))
  return { gastos: lineas.filter((x) => x.grupo === 'gasto'), credito: lineas.filter((x) => x.grupo === 'credito') }
}

export default function Desglose() {
  const [meses, setMeses] = useState(null)
  const [mes, setMes] = useState('')
  const [d, setD] = useState(null)
  const [liqs, setLiqs] = useState(null)
  const [err, setErr] = useState('')
  const [sel, setSel] = useState(null)

  useEffect(() => {
    api.desgloseMeses().then((r) => {
      setMeses(r.meses)
      const hay = r.meses.map((x) => x.mes)
      setMes(hay.includes(r.sugerido) ? r.sugerido : (hay[0] || r.sugerido))
    }).catch((e) => setErr(e.message))
  }, [])
  useEffect(() => {
    if (!mes) return
    setD(null); setLiqs(null); setSel(null); setErr('')
    Promise.all([api.desglose(mes), api.desgloseLiquidaciones(mes)])
      .then(([a, b]) => { setD(a); setLiqs(b.filas) }).catch((e) => setErr(e.message))
  }, [mes])

  const tabla = useMemo(() => (d ? filasTabla(d) : null), [d])
  const detalle = useMemo(() => {
    if (!sel || !liqs) return []
    return liqs.filter((r) => Math.abs(r.valores[sel.clave] || 0) >= 0.005)
      .sort((a, b) => (a.fecha_pago || '').localeCompare(b.fecha_pago || '') || a.nro_liq.localeCompare(b.nro_liq))
  }, [sel, liqs])

  if (err) return <ErrorBox msg={err} />
  if (!meses || !d || !tabla) return <Cargando />
  const t = d.total
  const varios = d.comercios.length > 1
  const celdas = (vals, total, fuerte) => (
    <>{vals.map((v, i) => <td key={i} className="num">{fuerte ? <b>{money(v)}</b> : money(v)}</td>)}
      {varios && <td className="num">{fuerte ? <b>{money(total)}</b> : money(total)}</td>}</>
  )
  const subtotal = (lista, i) => lista.reduce((s, x) => s + (i === undefined ? x.total : x.valores[i]), 0)
  const renglon = (x) => (
    <tr key={x.clave} className={'clic' + (sel && sel.clave === x.clave ? ' sel' : '')} onClick={() => setSel(sel && sel.clave === x.clave ? null : x)}
      title="Ver las liquidaciones que componen este renglón">
      <td>{x.concepto}{x.revisar && <span className="tag warn" title={x.nota || 'Revisar'} style={{ marginLeft: 6 }}>revisar</span>}
        {x.nota && !x.revisar && <div className="note" style={{ margin: '2px 0 0' }}>{x.nota}</div>}</td>
      <td><span className={'tag ' + (x.grupo === 'gasto' ? 'c2' : 'c1')} title={x.nota || ''}>{x.codigo ? `${x.codigo} · ` : ''}{x.cuenta}</span>
        <div className="note" style={{ margin: '2px 0 0' }}>{x.comprobante}{x.cc ? ` · CC ${x.cc}` : ''}</div></td>
      {celdas(x.valores, x.total)}
    </tr>
  )
  const nCols = d.comercios.length + (varios ? 1 : 0)

  return (
    <>
      <div className="canalbar" style={{ alignItems: 'center' }}>
        <label className="lbl" style={{ margin: 0 }}>Mes de pago
          <select className="inp" style={{ minHeight: 34, minWidth: 190 }} value={mes} onChange={(e) => setMes(e.target.value)}>
            {!meses.some((x) => x.mes === mes) && <option value={mes}>{nombreMes(mes)} (sin datos)</option>}
            {meses.map((x) => <option key={x.mes} value={x.mes}>{nombreMes(x.mes)} · {num(x.liquidaciones)} liquidaciones</option>)}
          </select>
        </label>
        <span className="note" style={{ margin: 0 }}>Por fecha de pago, igual que el Resumen Mensual de Liquidaciones de Payway. Cada número de comercio es un establecimiento.</span>
        <a className="btn sm" style={{ display: 'inline-flex', alignItems: 'center', textDecoration: 'none', marginLeft: 'auto' }}
          href={api.desgloseCsvUrl(mes)}>Exportar a Excel (CSV)</a>
      </div>

      <div className="grid g4">
        <Kpi hero k="Total presentado" v={money(t.presentado)} s={`${num(t.liquidaciones)} liquidaciones · ${nombreMes(mes)}`} />
        <Kpi k="Gastos sobre la venta bruta" v={pct(t.pct_gastos, 2)} cls="warn" s={`${money(t.gastos)} de gastos (arancel, costo financiero y cargos)`} />
        <Kpi k="Total descuentos" v={money(t.descuentos)} cls="c2"
          s={`${pct(t.pct_descuentos, 2)} de lo presentado · Gastos ${money(t.gastos)} (${pct(t.pct_gastos, 2)}) · Crédito fiscal ${money(t.credito_fiscal)} (${pct(t.pct_credito_fiscal, 2)})`} />
        <Kpi k="Saldo (neto percibido)" v={money(t.neto)} cls="ok" s="lo que Payway acreditó en el banco" />
        <Kpi k="Control" v={t.cierra && Math.abs(t.base_control) < 0.005 ? 'Cierra al centavo' : `Revisar ${money(t.diferencia_control || t.base_control)}`}
          cls={t.cierra && Math.abs(t.base_control) < 0.005 ? 'ok' : 'bad'}
          s={t.liquidaciones_sin_detalle ? `${t.liquidaciones_sin_detalle} liquidación(es) sin detalle por operación` : 'presentado − descuentos = saldo · base IVA = gastos'} />
      </div>

      <div className="card"><Maxi />
        <h2>Desglose de descuentos</h2>
        <p className="note">Clic en un renglón para ver las liquidaciones que lo componen. Imputación según el contador: concepto de Bejerman, comprobante (Compras: gastos, IVA y percepciones · Finanzas: retenciones, con una caja por impuesto) y centro de costo{d.centro_costo ? ` ${d.centro_costo}` : ''}. Lo marcado “revisar” o “a confirmar” todavía no tiene definición.</p>
        {!t.liquidaciones ? <div className="empty">No hay liquidaciones con fecha de pago en {nombreMes(mes)}</div> : (
          <div className="tscroll">
            <table className="desglose">
              <thead><tr><th>Concepto</th><th>Imputación (Bejerman)</th>
                {d.comercios.map((c) => <th key={c.comercio} className="num">{c.etiqueta}</th>)}{varios && <th className="num">Total</th>}</tr></thead>
              <tbody>
                <tr className="fuerte"><td>Total presentado</td><td />{celdas(d.comercios.map((c) => c.presentado), t.presentado, true)}</tr>
                {tabla.gastos.length > 0 && <tr className="grupo"><td colSpan={2 + nCols}>Gastos</td></tr>}
                {tabla.gastos.map(renglon)}
                {tabla.gastos.length > 0 && <tr className="sub"><td>Subtotal gastos</td><td />{celdas(d.comercios.map((_, i) => subtotal(tabla.gastos, i)), subtotal(tabla.gastos))}</tr>}
                {tabla.credito.length > 0 && <tr className="grupo"><td colSpan={2 + nCols}>Crédito fiscal (impuestos, retenciones y percepciones)</td></tr>}
                {tabla.credito.map(renglon)}
                {tabla.credito.length > 0 && <tr className="sub"><td>Subtotal crédito fiscal</td><td />{celdas(d.comercios.map((_, i) => subtotal(tabla.credito, i)), subtotal(tabla.credito))}</tr>}
                <tr className="fuerte"><td>Total descuentos</td><td />{celdas(d.comercios.map((c) => c.descuentos), t.descuentos, true)}</tr>
                <tr className="fuerte ok"><td>Saldo (neto percibido)</td><td />{celdas(d.comercios.map((c) => c.neto), t.neto, true)}</tr>
                <tr className="sub"><td>Control</td><td />{d.comercios.map((c) => <td key={c.comercio} className="num"><span className={'tag ' + (c.cierra ? 'ok' : 'bad')}>{c.cierra ? 'Cierra' : money(c.diferencia_control)}</span></td>)}
                  {varios && <td className="num"><span className={'tag ' + (t.cierra ? 'ok' : 'bad')}>{t.cierra ? 'Cierra' : money(t.diferencia_control)}</span></td>}</tr>
              </tbody>
            </table>
          </div>)}
      </div>

      {t.liquidaciones > 0 && (
        <div className="card"><Maxi />
          <h2>Base imponible IVA</h2>
          <p className="note">Como en el resumen de Payway: la base de cada alícuota es la suma de los gastos gravados a esa alícuota. La campaña va como no gravado. Es lo que se carga en la factura del ERP.</p>
          <div className="tscroll">
            <table className="desglose">
              <thead><tr><th>Base</th>{d.comercios.map((c) => <th key={c.comercio} className="num">{c.etiqueta}</th>)}{varios && <th className="num">Total</th>}</tr></thead>
              <tbody>
                {['21', '10.5', 'exenta', 'no gravado', 'sin_clasificar'].filter((a) => t.base_imponible.some((b) => b.alicuota === a)).map((a) => {
                  const val = (blk) => (blk.base_imponible.find((b) => b.alicuota === a) || { importe: 0 }).importe
                  const nombre = { '21': 'Gravado 21 %', '10.5': 'Gravado 10,5 %', exenta: 'Exento', 'no gravado': 'No gravado (campaña y otros)', sin_clasificar: 'Sin clasificar (revisar)' }[a]
                  return <tr key={a}><td>{nombre}</td>{celdas(d.comercios.map(val), val(t))}</tr>
                })}
                <tr className="fuerte"><td>Total base = total gastos</td>{celdas(d.comercios.map((c) => c.gastos), t.gastos, true)}</tr>
                <tr className="sub"><td>Control</td>{d.comercios.map((c) => <td key={c.comercio} className="num"><span className={'tag ' + (Math.abs(c.base_control) < 0.005 ? 'ok' : 'bad')}>{Math.abs(c.base_control) < 0.005 ? 'Cierra' : money(c.base_control)}</span></td>)}
                  {varios && <td className="num"><span className={'tag ' + (Math.abs(t.base_control) < 0.005 ? 'ok' : 'bad')}>{Math.abs(t.base_control) < 0.005 ? 'Cierra' : money(t.base_control)}</span></td>}</tr>
              </tbody>
            </table>
          </div>
        </div>)}

      {sel && (
        <div className="card"><Maxi />
          <h2>{sel.concepto}</h2>
          <p className="note">{num(detalle.length)} liquidaciones con fecha de pago en {nombreMes(mes)} · {sel.codigo ? `${sel.codigo} · ` : ''}{sel.cuenta} · {sel.comprobante}</p>
          <div className="tscroll" style={{ maxHeight: 520 }}>
            <table>
              <thead><tr><th>Comercio</th><th>Liquidación</th><th>Presentación</th><th>Pago</th><th className="num">Importe del renglón</th>
                <th className="num">Presentado</th><th className="num">Descuentos</th><th className="num">Neto</th></tr></thead>
              <tbody>{detalle.map((r) => (
                <tr key={r.comercio + r.nro_liq + r.fecha_pago + r.fecha_presentacion}>
                  <td className="mono">{r.comercio}</td><td className="mono">{r.nro_liq}{r.sin_detalle && <span className="tag warn" style={{ marginLeft: 6 }} title="Payway informó la liquidación sin sus operaciones">sin detalle</span>}</td><td>{fecha(r.fecha_presentacion)}</td><td>{fecha(r.fecha_pago)}</td>
                  <td className="num"><b>{money(r.valores[sel.clave])}</b></td><td className="num">{money(r.bruto)}</td>
                  <td className="num">{money(r.descuentos)}</td><td className="num">{money(r.neto)}</td>
                </tr>))}</tbody>
            </table>
          </div>
        </div>)}

      <div className="card"><Maxi />
        <h2>Cómo se arma cada renglón</h2>
        <p className="note"><b>Arancel:</b> comisión de Payway, un renglón por tipo y tasa para controlar las tarifas acordadas (débito y crédito salen de las tasas acordadas cargadas en la configuración; una tasa distinta aparece como “tasa no informada”). <b>Costo financiero:</b> costo de los planes en cuotas, neto de devoluciones, separado por alícuota de IVA (21 %, 10,5 % y exento) según el código que informa Payway en cada operación. <b>Campaña y otros descuentos sin concepto identificado:</b> lo que Payway descuenta sin una columna conocida (por ejemplo, la parte del reintegro de la campaña que asume el comercio); va como no gravado, pero <b>siempre queda para revisar</b>: si no es la campaña, es un concepto nuevo de Payway y hay que pasar la liquidación contra el resumen. El mail diario avisa en rojo cuando aparece. <b>IVA:</b> el total es exacto; el 10,5 % se calcula sobre su base (Payway no lo informa por separado, puede diferir en centavos del resumen) y el 21 % es el resto. <b>Percepción IVA (RG 2408):</b> lo que el resumen llama “Percep./Retenc. AFIP - DGI”. <b>IIBB:</b> cada régimen y jurisdicción por separado. <b>Ley 25.413:</b> impuesto a los débitos y créditos.</p>
        <p className="note">Los totales salen siempre de los pagos de Payway; el detalle por operación solo los abre. Si a una liquidación le falta el detalle (hueco en la carga de Payway), la diferencia se ubica por su tasa implícita cuando coincide con una acordada, o va a un renglón “sin detalle por operación”, y la liquidación queda marcada. Validado contra los resúmenes mensuales de PLUSMAR (octubre 2026) y VoyenBus (septiembre y octubre 2026).</p>
      </div>
    </>
  )
}
