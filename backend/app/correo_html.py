"""Plantilla HTML para los mails (compatible con Gmail/Outlook: tablas y estilos en línea)."""
from html import escape

from . import config

FONDO = "#eef2f8"
TINTA = "#0f172a"
SUAVE = "#64748b"
CIAN = "#0891b2"
VIOLETA = "#7c3aed"
BORDE = "#dbe3ee"
COLORES = {"ok": ("#047857", "#d1fae5"), "warn": ("#b45309", "#fef3c7"), "bad": ("#be123c", "#ffe4e6"),
           "info": ("#0e7490", "#cffafe"), "mu": ("#475569", "#e2e8f0")}


def pesos(v):
    v = v or 0
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-$ " if v < 0 else "$ ") + s


def num(v):
    return f"{int(v or 0):,}".replace(",", ".")


def pct(v, d=2):
    return "—" if v is None else f"{v:.{d}f} %".replace(".", ",")


def e(t):
    return escape(str(t if t is not None else "—"))


def pill(texto, nivel="info"):
    c, bg = COLORES.get(nivel, COLORES["mu"])
    return (f"<span style='display:inline-block;padding:3px 10px;border-radius:999px;background:{bg};color:{c};"
            f"font-size:14px;font-weight:700;white-space:nowrap'>{e(texto)}</span>")


def kpis(items, por_fila=3):
    """items: (titulo, valor, detalle, nivel)"""
    filas, celdas = [], []
    ancho = int(100 / por_fila)
    for i, (t, v, d, n) in enumerate(items):
        c = COLORES.get(n, (TINTA, ""))[0] if n else TINTA
        celdas.append(
            f"<td width='{ancho}%' style='padding:6px;vertical-align:top'>"
            f"<div style='border:1px solid {BORDE};border-radius:14px;background:#ffffff;padding:16px 18px;"
            f"box-shadow:0 1px 2px rgba(15,23,42,.06)'>"
            f"<div style='font-size:15px;color:{SUAVE};font-weight:600;letter-spacing:.02em'>{e(t)}</div>"
            f"<div style='font-size:22px;font-weight:800;color:{c};margin-top:6px;font-family:Consolas,Menlo,monospace;white-space:nowrap'>{e(v)}</div>"
            + (f"<div style='font-size:14px;color:{SUAVE};margin-top:4px'>{e(d)}</div>" if d else "")
            + "</div></td>")
        if len(celdas) == por_fila or i == len(items) - 1:
            celdas += ["<td></td>"] * (por_fila - len(celdas))
            filas.append("<tr>" + "".join(celdas) + "</tr>")
            celdas = []
    return f"<table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:separate'>{''.join(filas)}</table>"


def tarjeta(titulo, cuerpo, nota=None):
    return (f"<table width='100%' cellpadding='0' cellspacing='0' style='margin:14px 0'><tr><td style='border:1px solid {BORDE};"
            f"border-radius:16px;background:#ffffff;padding:22px 24px;box-shadow:0 1px 3px rgba(15,23,42,.06)'>"
            f"<div style='font-size:20px;font-weight:800;color:{TINTA};margin-bottom:4px'>"
            f"<span style='display:inline-block;width:10px;height:10px;border-radius:50%;background:{CIAN};margin-right:8px;"
            f"vertical-align:middle'></span>{e(titulo)}</div>"
            + (f"<div style='font-size:15px;color:{SUAVE};margin-bottom:12px'>{e(nota)}</div>" if nota else "<div style='height:8px'></div>")
            + cuerpo + "</td></tr></table>")


def tabla(cab, filas, derecha=()):
    th = "".join(f"<th style='text-align:{'right' if i in derecha else 'left'};padding:10px 12px;font-size:15px;color:{SUAVE};"
                 f"font-weight:700;border-bottom:2px solid {BORDE};background:#f8fafc'>{e(c)}</th>" for i, c in enumerate(cab))
    tr = ""
    for k, f in enumerate(filas):
        bg = "#ffffff" if k % 2 == 0 else "#f8fafc"
        tr += "<tr>" + "".join(
            f"<td style='padding:10px 12px;font-size:16px;color:{TINTA};border-bottom:1px solid #eef2f7;background:{bg};"
            f"text-align:{'right' if i in derecha else 'left'};{'font-family:Consolas,Menlo,monospace;' if i in derecha else ''}'>{v}</td>"
            for i, v in enumerate(f)) + "</tr>"
    if not filas:
        tr = f"<tr><td colspan='{len(cab)}' style='padding:16px;color:{SUAVE};font-size:16px;text-align:center'>Sin datos</td></tr>"
    return (f"<table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:separate;border:1px solid {BORDE};"
            f"border-radius:12px;overflow:hidden'><tr>{th}</tr>{tr}</table>")


def barras(items, fmt=pesos):
    """items: (etiqueta, valor, color)"""
    mx = max([abs(v or 0) for _, v, _ in items] + [1])
    out = ""
    for et, v, col in items:
        w = max(2, int(abs(v or 0) / mx * 100))
        out += (f"<tr><td style='padding:7px 0;font-size:16px;color:{TINTA};width:38%'>{e(et)}</td>"
                f"<td style='padding:5px 8px'><div style='background:#e8eef6;border-radius:999px;height:12px'>"
                f"<div style='width:{w}%;background:{col};border-radius:999px;height:12px'></div></div></td>"
                f"<td style='padding:7px 0;font-size:16px;text-align:right;font-family:Consolas,Menlo,monospace;width:28%'>{e(fmt(v))}</td></tr>")
    return f"<table width='100%' cellpadding='0' cellspacing='0'>{out}</table>"


def boton(texto, url):
    return (f"<table cellpadding='0' cellspacing='0' style='margin:18px 0 6px'><tr><td style='border-radius:12px;"
            f"background:{CIAN};background-image:linear-gradient(90deg,#0891b2,#7c3aed)'>"
            f"<a href='{url}' style='display:inline-block;padding:14px 26px;color:#ffffff;font-weight:700;font-size:17px;"
            f"text-decoration:none;border-radius:12px'>{e(texto)}</a></td></tr></table>")


def pagina(titulo, subtitulo, cuerpo, url):
    return f"""<!doctype html><html><body style='margin:0;padding:0;background:{FONDO}'>
<table width='100%' cellpadding='0' cellspacing='0' style='background:{FONDO};padding:12px 8px'><tr><td align='center'>
<table width='100%' cellpadding='0' cellspacing='0' style='max-width:1200px;width:100%;font-family:Segoe UI,Arial,Helvetica,sans-serif'>
<tr><td style='border-radius:20px 20px 0 0;background:#0b1230;background-image:linear-gradient(135deg,#07031a 0%,#1e1050 55%,#0b3a5c 100%);padding:26px 28px'>
  <div style='font-size:14px;letter-spacing:.28em;color:#22e7ff;font-weight:700'>{e(config.EMPRESA_NOMBRE.upper())} · PAYWAY</div>
  <div style='font-size:32px;font-weight:800;color:#ffffff;margin-top:6px'>{e(titulo)}</div>
  <div style='font-size:16px;color:#c9c2ff;margin-top:6px'>{e(subtitulo)}</div>
  <div style='height:3px;border-radius:3px;margin-top:16px;background:#22e7ff;background-image:linear-gradient(90deg,#22e7ff,#c13cff)'></div>
</td></tr>
<tr><td style='background:#f6f8fc;padding:12px 18px 18px;border-radius:0 0 20px 20px;border:1px solid {BORDE};border-top:0'>
{cuerpo}
{boton('Abrir el conciliador', url)}
<div style='font-size:14px;color:{SUAVE};margin-top:14px'>Conciliador Payway {e(config.EMPRESA_NOMBRE)} · Lindo Software · mail automático, no responder.</div>
</td></tr></table></td></tr></table></body></html>"""
