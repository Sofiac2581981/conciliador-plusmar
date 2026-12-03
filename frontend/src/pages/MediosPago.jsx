import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fecha, money, num } from '../format.js'
import { Cargando, ErrorBox, Kpi, Maxi } from '../components/ui.jsx'

export default function MediosPago() {
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const [v, setV] = useState(0)
  const [ocupado, setOcupado] = useState('')
  useEffect(() => { api.mediosSwitch().then(setD).catch((e) => setErr(e.message)) }, [v])
  const cambiar = async (m) => {
    const prender = !m.visible
    const txt = prender
      ? `¿Prender "${m.medio}"? Vuelve a aparecer en todo el tablero: ${num(m.boletos)} boletos por ${money(m.importe)}.`
      : `¿Apagar "${m.medio}"? Se quita de todo el tablero (totales, conciliación, resto, informes, mails y asistente) como si no existiera: ${num(m.boletos)} boletos por ${money(m.importe)}.`
    if (!window.confirm(txt)) return
    setOcupado(m.medio)
    try { await api.cambiarMedio({ medio: m.medio, visible: prender }); setV(v + 1) } catch (e) { setErr(e.message) } finally { setOcupado('') }
  }
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Cargando />
  const t = d.totales
  return (
    <>
      <p className="note">Prendé o apagá cada medio de pago. Un medio <b>apagado</b> desaparece de todo el tablero, como si no existiera: se descuenta de la venta total, de la conciliación, del resto de la venta, del control, del informe mensual, de los mails y del asistente. No se borra nada: si lo volvés a prender aparece con toda su historia. Solo el Admin ve este módulo y cada cambio queda en Auditoría.</p>
      <div className="grid g4">
        <Kpi hero k="Venta que se muestra" v={money(t.importe_visible)} s={`${num(t.boletos_visible)} boletos · 180 días`} />
        <Kpi k="Venta apagada" v={money(t.importe_apagado)} cls={t.apagados ? 'warn' : ''} s={`${num(t.boletos_todo - t.boletos_visible)} boletos`} />
        <Kpi k="Medios prendidos" v={`${num(t.medios - t.apagados)} de ${num(t.medios)}`} cls="ok" />
        <Kpi k="Venta total cargada" v={money(t.importe_todo)} s="prendidos + apagados" />
      </div>
      <div className="card"><Maxi /><h2>Medios de pago</h2>
        <div className="tscroll"><table><thead><tr><th>Se muestra</th><th>Medio</th><th>Comercio</th><th>Forma de pago</th><th>Tipo</th>
          <th className="num">Boletos</th><th className="num">Importe</th><th>Última venta</th><th>Último cambio</th></tr></thead>
          <tbody>{d.filas.map((m) => (
            <tr key={m.medio} style={{ opacity: m.visible ? 1 : 0.55 }}>
              <td><button type="button" className={'toggle' + (m.visible ? ' on' : '')} aria-pressed={!!m.visible} disabled={ocupado === m.medio}
                onClick={() => cambiar(m)} title={m.visible ? 'Prendido: se muestra' : 'Apagado: no se muestra'}><i /></button></td>
              <td><b>{m.medio}</b></td><td>{m.comercio || '—'}</td><td>{m.formaPago || '—'}</td>
              <td><span className={'tag ' + (m.conciliado ? 'ok' : 'c2')}>{m.conciliado ? 'Se concilia con Payway' : 'Resto'}</span></td>
              <td className="num">{num(m.boletos)}</td><td className="num">{money(m.importe)}</td><td>{fecha(m.ultima_venta)}</td>
              <td>{m.visible_por ? `${m.visible ? 'Prendido' : 'Apagado'} por ${m.visible_por} · ${fecha(m.visible_en)}` : '—'}</td></tr>))}</tbody></table></div>
      </div>
    </>
  )
}
