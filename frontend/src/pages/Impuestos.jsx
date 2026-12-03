import React from 'react'
import { api } from '../api.js'
import { fecha, money, num, pct } from '../format.js'
import { BarRows, Cargando, ErrorBox, Kpi, useAsync, Maxi } from '../components/ui.jsx'

export default function Impuestos({ rango }) {
  const l = useAsync(() => api.liquidaciones({ ...rango }), [rango.desde, rango.hasta])
  if (l.loading && !l.data) return <Cargando />
  if (l.error) return <ErrorBox msg={l.error} />
  const t = l.data.totales
  const comp = [
    { n: 'Comisión / impret', v: t.impret }, { n: 'Ingresos Brutos', v: t.iibb }, { n: 'Débitos y créditos', v: t.imp_db_cr },
    { n: 'Retenciones de IVA', v: t.ret_iva }, { n: 'Costo de cuotas', v: t.costo_cuoemi }, { n: 'Percepciones', v: t.percepciones },
    { n: 'IVA', v: t.iva }, { n: 'Cargos', v: t.cargos }
  ].filter((x) => x.v).sort((a, b) => Math.abs(b.v) - Math.abs(a.v))
  return (
    <>
      <p className="note">Por fecha de liquidación de Payway. Cada liquidación se cuenta una sola vez.</p>
      <div className="grid g4">
        <Kpi hero k="Bruto liquidado" v={money(t.pagado)} s={`${num(t.liquidaciones)} liquidaciones`} />
        <Kpi k="Total descuentos" v={money(t.total_descuentos)} cls="c2" s={`Tasa efectiva ${pct(t.ted, 2)} sobre lo liquidado`} />
        <Kpi k="Neto liquidado" v={money(t.neto)} cls="ok" />
        <Kpi k="Control de cierre" v={t.sin_cierre ? `${t.sin_cierre} sin cerrar` : 'Todas cierran'} cls={t.sin_cierre ? 'bad' : 'ok'}
          s="bruto − descuentos = neto" />
      </div>
      <div className="grid g2">
        <div className="card"><Maxi /><h2>Composición de los descuentos</h2>
          <BarRows items={comp} valueKey="v" labelFn={(i) => i.n} colorFn={() => 'f-c2'} />
        </div>
        <div className="card"><Maxi /><h2>Qué incluye cada concepto</h2>
          <p className="note"><b>Comisión / impret:</b> importe retenido por Payway en la liquidación. <b>Ingresos Brutos:</b> retenciones de todas las jurisdicciones. <b>Débitos y créditos:</b> impuesto a los movimientos bancarios. <b>Retenciones de IVA:</b> sobre cuotas, cargos y operaciones. <b>Costo de cuotas:</b> costo financiero del emisor. Las liquidaciones de devolución restan.</p>
        </div>
      </div>
      <div className="card"><Maxi />
        <h2>Liquidaciones</h2>
        <div className="tscroll" style={{ maxHeight: 520 }}>
          <table>
            <thead><tr><th>Liquidación</th><th>Fecha liq.</th><th>Fecha pago</th><th className="num">Operaciones</th>
              <th className="num">Bruto</th><th className="num">Descuentos</th><th className="num">Neto</th><th className="num">Cierre</th></tr></thead>
            <tbody>{l.data.filas.map((r) => (
              <tr key={r.nro_liq}>
                <td className="mono">{r.nro_liq}</td><td>{fecha(r.fecha_liquidacion)}</td><td>{fecha(r.fecha_de_pago)}</td>
                <td className="num">{num(r.cant_operaciones)}</td><td className="num">{money(r.pagado)}</td>
                <td className="num">{money(r.total_descuentos)}</td><td className="num">{money(r.neto)}</td>
                <td className="num"><span className={'tag ' + (r.dif_cierre != null && Math.abs(r.dif_cierre) >= 0.01 ? 'bad' : 'ok')}>{money(r.dif_cierre || 0)}</span></td>
              </tr>))}</tbody>
          </table>
          {!l.data.filas.length && <div className="empty">No hay liquidaciones en el rango</div>}
        </div>
      </div>
    </>
  )
}
