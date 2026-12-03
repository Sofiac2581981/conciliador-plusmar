// v40: lector de los reportes "Detalle de Liquidación" del Commander (venta de Plusmar).
// El archivo se lee en el navegador (sin librerías: ZIP + XML del .xlsx) y al servidor viaja solo lo necesario, ya
// ordenado y en tandas chicas: así no hace falta subir el archivo entero (nginx admite 1 MB por pedido).

// ---------------------------------------------------------------- xlsx mínimo
const u16 = (b, o) => b[o] | (b[o + 1] << 8)
const u32 = (b, o) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0
const dec = new TextDecoder('utf-8')

async function inflar(datos, metodo) {
  if (metodo === 0) return datos
  if (metodo !== 8) throw new Error('El archivo usa una compresión que no se puede leer')
  const s = new Blob([datos]).stream().pipeThrough(new DecompressionStream('deflate-raw'))
  return new Uint8Array(await new Response(s).arrayBuffer())
}

async function leerZip(buf) {
  const b = new Uint8Array(buf)
  let eocd = -1
  for (let i = b.length - 22; i >= Math.max(0, b.length - 66000); i--) { if (u32(b, i) === 0x06054b50) { eocd = i; break } }
  if (eocd < 0) throw new Error('No es un archivo .xlsx válido (si es .xls, abrilo en Excel y guardalo como .xlsx)')
  const n = u16(b, eocd + 10)
  let p = u32(b, eocd + 16)
  const entradas = {}
  for (let k = 0; k < n; k++) {
    if (u32(b, p) !== 0x02014b50) throw new Error('Archivo .xlsx dañado')
    const metodo = u16(b, p + 10), comp = u32(b, p + 20), real = u32(b, p + 24)
    const ln = u16(b, p + 28), le = u16(b, p + 30), lc = u16(b, p + 32), off = u32(b, p + 42)
    const nombre = dec.decode(b.subarray(p + 46, p + 46 + ln))
    entradas[nombre] = { metodo, comp, real, off }
    p += 46 + ln + le + lc
  }
  const total = Object.values(entradas).reduce((s, e) => s + e.real, 0)
  if (total > 200 * 1024 * 1024) throw new Error('El archivo es demasiado grande para leerlo')
  return {
    nombres: Object.keys(entradas),
    async texto(nombre) {
      const e = entradas[nombre]
      if (!e) return null
      const ln = u16(b, e.off + 26), le = u16(b, e.off + 28)
      const ini = e.off + 30 + ln + le
      return dec.decode(await inflar(b.subarray(ini, ini + e.comp), e.metodo))
    }
  }
}

const ENT = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" }
const desescapar = (s) => s.replace(/&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos);/g, (_, e) =>
  e[0] === '#' ? String.fromCodePoint(e[1] === 'x' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10)) : ENT[e])
const textos = (xml) => { const out = []; xml.replace(/<t(?:\s[^>]*)?>([\s\S]*?)<\/t>/g, (_, t) => { out.push(desescapar(t)); return '' }); return out.join('') }
const col = (ref) => { let c = 0; for (const ch of ref.replace(/[0-9]/g, '')) c = c * 26 + (ch.charCodeAt(0) - 64); return c - 1 }

function filasHoja(xml, compartidos) {
  const filas = []
  const reFila = /<row\b([^>]*?)(?:\/>|>([\s\S]*?)<\/row>)/g
  let m, sinNumero = 0
  while ((m = reFila.exec(xml))) {
    const attr = m[1].match(/\br="(\d+)"/)
    const r = attr ? parseInt(attr[1], 10) - 1 : sinNumero
    sinNumero = r + 1
    const fila = []
    const reCelda = /<c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g
    let c, pos = 0
    while ((c = reCelda.exec(m[2] || ''))) {
      const a = c[1]
      const ref = (a.match(/\br="([A-Z]+\d*)"/) || [])[1]
      const j = ref ? col(ref) : pos
      pos = j + 1
      const t = (a.match(/\bt="(\w+)"/) || [])[1] || 'n'
      const cuerpo = c[2] || ''
      const v = (cuerpo.match(/<v>([\s\S]*?)<\/v>/) || [])[1]
      let val = null
      if (t === 's') val = v !== undefined ? compartidos[parseInt(v, 10)] : null
      else if (t === 'inlineStr') val = textos(cuerpo)
      else if (t === 'str' || t === 'e') val = v !== undefined ? desescapar(v) : null
      else if (t === 'b') val = v === '1'
      else if (v !== undefined && v !== '') { const n = Number(v); val = isNaN(n) ? desescapar(v) : n }
      if (val !== null && val !== '') fila[j] = val
    }
    filas[r] = fila
  }
  for (let i = 0; i < filas.length; i++) if (!filas[i]) filas[i] = []
  return filas
}

export async function leerXlsx(buf) {
  const z = await leerZip(buf)
  const wb = await z.texto('xl/workbook.xml')
  if (!wb) throw new Error('No es un libro de Excel (.xlsx)')
  const rels = (await z.texto('xl/_rels/workbook.xml.rels')) || ''
  const destino = {}
  rels.replace(/<Relationship\b[^>]*>/g, (r) => {
    const id = (r.match(/\bId="([^"]+)"/) || [])[1], t = (r.match(/\bTarget="([^"]+)"/) || [])[1]
    if (id && t) destino[id] = t.startsWith('/') ? t.slice(1) : 'xl/' + t.replace(/^\.\//, '')
    return ''
  })
  const ss = (await z.texto('xl/sharedStrings.xml')) || ''
  const compartidos = []
  ss.replace(/<si>([\s\S]*?)<\/si>/g, (_, si) => { compartidos.push(textos(si)); return '' })
  const hojas = []
  const reHoja = /<sheet\b[^>]*>/g
  let m
  while ((m = reHoja.exec(wb))) {
    const nombre = desescapar((m[0].match(/\bname="([^"]*)"/) || [])[1] || '')
    const rid = (m[0].match(/\br:id="([^"]+)"/) || m[0].match(/\bid="([^"]+)"/) || [])[1]
    const ruta = destino[rid]
    const xml = ruta ? await z.texto(ruta) : null
    if (xml) hojas.push({ nombre, filas: filasHoja(xml, compartidos) })
  }
  return hojas
}

// ---------------------------------------------------------------- reporte del Commander
const SECCIONES = {
  'ventas': ['venta', 'pasaje'], 'ventas t. emb.': ['venta', 'tasa'],
  'anulaciones': ['anulacion', 'pasaje'], 'anulaciones t. emb.': ['anulacion', 'tasa'],
  'devoluciones': ['devolucion', 'pasaje'], 'devoluciones t. emb': ['devolucion', 'tasa'], 'devoluciones t. emb.': ['devolucion', 'tasa']
}
const txt = (v) => (v === undefined || v === null ? '' : String(v).trim())
const numero = (v) => (typeof v === 'number' ? v : (txt(v) && !isNaN(Number(txt(v).replace(',', '.'))) ? Number(txt(v).replace(',', '.')) : null))
const redondo = (v) => Math.round(v * 100) / 100

function fechaISO(s) {
  const m = txt(s).match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?/)
  if (!m) return null
  const f = `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}`
  return m[4] ? `${f} ${m[4].padStart(2, '0')}:${m[5]}` : f
}

// Devuelve el reporte con sus líneas, o null si la hoja no es un "Detalle de Liquidación".
export function leerReporte(hoja) {
  const F = hoja.filas
  if (txt((F[0] || [])[0]) !== 'Detalle de Liquidación') return null
  const enc = F.slice(0, 8)
  const empresa = txt(enc[0][11]) || txt(enc[0].filter((x) => x !== undefined).slice(-1)[0])
  const ref = txt((enc[1] || []).find((x) => x !== undefined)).replace(/[[\]\s]/g, '')
  const fila3 = enc[3] || []
  const busca = (etq) => { const i = fila3.findIndex((x) => txt(x) === etq); if (i < 0) return ''; for (let j = i + 1; j < fila3.length; j++) if (txt(fila3[j])) return txt(fila3[j]); return '' }
  const nro = busca('Nro.:'), cierre = fechaISO(busca('Fecha de Cierre:')), agencia = busca('Agencia:')
  const cab = (enc[5] || []).map(txt)
  const ix = (n) => cab.indexOf(n)
  const C = { boleto: ix('Boleto-Nº/'), esp: ix('*'), rem: ix('R'), doc: ix('Doc.') >= 0 ? ix('Doc.') : cab.findIndex((x) => x.trim() === 'Doc.'),
    importe: ix('Importe'), caja: ix('a Caja'), iva: ix('IVA'), tipo: ix('Tipo'), tran: ix('Tran Nº'), total: ix('Total'), ent: ix('Ent'), numero: ix('Numero'), fecha: ix('Fecha') }
  if (C.boleto < 0 || C.caja < 0 || !empresa || !agencia) throw new Error(`La hoja "${hoja.nombre}" no tiene el formato del Detalle de Liquidación del Commander`)
  const lineas = []
  let forma = '', seccion = null, medio = '', totalLiq = null, emisiones = null, devoluciones = null, pie = false
  for (let i = 6; i < F.length; i++) {
    const r = F[i] || []
    const vals = r.map((x, j) => [j, x]).filter(([, x]) => x !== undefined && x !== null && x !== '')
    if (!vals.length) continue
    const a0 = txt(r[0]), a1 = txt(r[1])
    if (a1 === 'Total Liquidación') { totalLiq = numero(r[4]); continue }
    if (vals.some(([, x]) => txt(x) === 'Emisiones')) { pie = true; continue }
    if (pie) {
      // pie: "Ida", "Vuelta" y la fila de totales (solo números en las columnas de Emisiones y Devoluciones)
      const nums = vals.filter(([, x]) => typeof x === 'number')
      if (nums.length >= 2 && vals.length === nums.length) { emisiones = nums[nums.length - 2][1]; devoluciones = nums[nums.length - 1][1] }
      continue
    }
    if (vals.length === 1 && vals[0][0] === 1 && /^[A-Z]{3,5}$/.test(a1)) { forma = a1; medio = ''; continue } // EFEC, TARJ
    const sec = SECCIONES[a0.toLowerCase()]
    if (sec && vals.length === 1) { seccion = sec; medio = ''; continue }
    if (vals.length === 1 && vals[0][0] === 0 && a0 && !sec) { medio = a0; continue } // medio de pago (VIWEB, PLM44…)
    if (a1.startsWith('Total') || a1.startsWith('Ventas - ')) continue
    const bol = r[C.boleto]
    if ((typeof bol === 'number' || /^\d{4,}$/.test(txt(bol))) && seccion) {
      const caja = numero(r[C.caja])
      if (caja === null) continue
      lineas.push({
        seccion: seccion[0], concepto: seccion[1], forma, medio: medio || txt(r[C.ent]) || '', boleto: txt(bol),
        doc: txt(r[C.doc]), importe: numero(r[C.importe]), a_caja: caja, iva: numero(r[C.iva]), tipo: txt(r[C.tipo]),
        tran: txt(r[C.tran]), total: numero(r[C.total]), ent: txt(r[C.ent]), numero: txt(r[C.numero]),
        fecha: fechaISO(r[C.fecha]), desc_especial: txt(r[C.esp]) ? 1 : 0, remitido: txt(r[C.rem]) ? 1 : 0
      })
    }
  }
  const sum = (f) => redondo(lineas.filter(f).reduce((s, l) => s + l.a_caja, 0))
  const fechas = lineas.map((l) => l.fecha).filter(Boolean).sort()
  return {
    hoja: hoja.nombre, empresa, ref, nro, cierre, agencia, lineas,
    pie: { total_liquidacion: totalLiq, emisiones, devoluciones },
    control: {
      total_lineas: sum(() => true), pasajes: sum((l) => l.concepto === 'pasaje'), tasas: sum((l) => l.concepto === 'tasa'),
      emisiones: lineas.filter((l) => l.seccion === 'venta' && l.concepto === 'pasaje').length,
      devoluciones: lineas.filter((l) => l.seccion !== 'venta' && l.concepto === 'pasaje').length,
      desde: fechas[0] ? fechas[0].slice(0, 10) : null, hasta: fechas.length ? fechas[fechas.length - 1].slice(0, 10) : null
    }
  }
}

export async function leerArchivoCommander(buf) {
  const hojas = await leerXlsx(buf)
  const reportes = []
  for (const h of hojas) { const r = leerReporte(h); if (r) reportes.push(r) }
  return reportes
}
