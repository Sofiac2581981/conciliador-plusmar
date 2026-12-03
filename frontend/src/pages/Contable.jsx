import { Maxi } from '../components/ui.jsx'
import React from 'react'
import { CFG } from '../cfg.js'

export default function Contable({ onDocs }) {
  return (
    <>
      <div className="card" style={{ marginBottom: 16, borderColor: 'color-mix(in srgb, var(--warn) 55%, transparent)' }}><Maxi />
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <span className="tag warn" style={{ fontSize: 13, padding: '5px 14px' }}>En construcción</span>
          <h2 style={{ margin: 0 }}>Envío de liquidaciones al sistema contable</h2>
        </div>
        <p className="note" style={{ marginTop: 12, fontSize: 14 }}>
          Este módulo va a permitir grabar las liquidaciones de Payway en el sistema contable de {CFG.empresa_nombre} con un botón,
          sin cargarlas a mano. Estamos relevando el sistema que usan para definir cómo se conecta.
        </p>
      </div>
      <div className="grid g2">
        <div className="card"><Maxi />
          <h2>Cómo va a funcionar</h2>
          <ol style={{ margin: 0, paddingLeft: 18, fontSize: 14, lineHeight: 1.8 }}>
            <li>Elegís un rango de fechas y ves las liquidaciones listas para enviar, con su control de cierre en $ 0.</li>
            <li>Cada liquidación se arma como un asiento: banco por el neto, cada retención e impuesto en su cuenta, comisiones en gastos y tarjetas a cobrar por el bruto.</li>
            <li>Con un botón se envían al sistema contable. Cada liquidación queda marcada como enviada, con fecha y usuario, y no se puede mandar dos veces.</li>
            <li>Solo un nivel de usuario específico podrá hacer el envío, y cada envío queda en Auditoría.</li>
          </ol>
        </div>
        <div className="card"><Maxi />
          <h2>Qué falta definir</h2>
          <p className="note" style={{ fontSize: 14 }}>La información a relevar con {CFG.empresa_nombre} está detallada en Docs.</p>
          <button className="btn ghost sm" onClick={onDocs}>Ver la documentación a relevar</button>
        </div>
      </div>
    </>
  )
}
