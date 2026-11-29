"""Entregables (A-07 / N-22 / N-24): Excel comparativo de 4 hojas (+ anexos), dashboard Top 50
por volumen TEU (HTML autocontenido) y reporte de cambios independiente."""
from __future__ import annotations

import datetime as dt
import html
import io

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .config import COLORS, MSG, STATE_SHEET
from .records import records_to_state

DISCLAIMER = ("La IA compara, clasifica, recomienda y alerta. NO aprueba ni adjudica: la decisión comercial es del usuario (G-02). "
              "Los colores identifican una novedad, no una aprobación (O-07).")


def _fill(hex_):
    return PatternFill("solid", start_color=hex_, end_color=hex_)


def _style_sheet(ws, color_col_idx=None, widths=None, header_row=1):
    hdr_fill = _fill("1F3864")
    for c in ws[header_row]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = hdr_fill
        c.alignment = Alignment(wrap_text=True, vertical="center")
    ws.freeze_panes = ws.cell(row=header_row + 1, column=2)
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(ws.max_column)}{ws.max_row}"
    for j in range(1, ws.max_column + 1):
        letter = get_column_letter(j)
        w = (widths or {}).get(j)
        if w is None:
            vals = [len(str(ws.cell(row=i, column=j).value or "")) for i in range(header_row, min(ws.max_row, 200) + 1)]
            w = min(max(vals + [8]) + 2, 60)
        ws.column_dimensions[letter].width = w
    if color_col_idx:
        for i in range(header_row + 1, ws.max_row + 1):
            key = ws.cell(row=i, column=color_col_idx).value
            if key in COLORS:
                for j in range(1, ws.max_column + 1):
                    ws.cell(row=i, column=j).fill = _fill(COLORS[key])


def _o(x, f):
    return None if x is None or (isinstance(x, float) and pd.isna(x)) else x.get(f) if isinstance(x, dict) else None


def main_sheet(res) -> pd.DataFrame:
    rows = []
    off = res.offers
    for _, s in res.skus.sort_values("order").iterrows():
        b, b2 = s["main_best"], s["main_second"]
        mo = off[(off["sku"] == s["sku"]) & off["is_main"] & (off["elig_code"] != "historic")]
        quoted = mo[mo["rate"].notna()]
        if b is None or (isinstance(b, float) and pd.isna(b)):
            state = MSG["NO_QUOTE_STATE"] if quoted.empty else ("Pendiente de validación" if (quoted["elig_code"] == "no_position").any()
                                                                 else (MSG["NO_VALID"] if (quoted["elig_code"] == "excluded").all() else "Solo alternativas condicionadas"))
            color = "grey" if quoted.empty else ("yellow" if state.startswith("Pendiente") else "red")
        else:
            state, color = "Mejor tarifa válida (pendiente aprobación humana)", "green"
        alerts = " | ".join(sorted({a for a in " | ".join(quoted["alerts"].fillna("")).split(" | ") if a}))
        rows.append({
            "SKU": s["sku"], "Tipo contenedor": s["cont_type"], "Movimiento": s["move_type"], "POL": s["pol"], "POD": s["pod"],
            "Delivery": s["delivery"], "País": s["country"], "Días libres mín.": s["dft_required"], "TEU/trim.": s["volume_teu"],
            "Agentes principales que cotizan": ", ".join(sorted(quoted["provider"].unique())),
            "Mejor tarifa válida (USD)": _o(b, "comparable_cost"), "Flete": _o(b, "rate"), "DTHC": _o(b, "dthc"),
            "Proveedor ganador": _o(b, "provider"), "Naviera": (_o(b, "carrier") or MSG["NO_CARRIER"]) if isinstance(b, dict) else None, "Días libres ofrecidos": _o(b, "dft"),
            "Tránsito": _o(b, "tt_display"), "BL": _o(b, "bl_cost"), "AES": _o(b, "aes_cost"),
            "Comentarios FF": _o(b, "ff_remarks"),
            "2ª mejor (otro agente) USD": _o(b2, "comparable_cost"), "2º proveedor": _o(b2, "provider"), "2ª naviera": (_o(b2, "carrier") or MSG["NO_CARRIER"]) if isinstance(b2, dict) else None,
            "Estado": state, "Alertas de agentes principales": alerts, "_color": color,
        })
    return pd.DataFrame(rows)


def other_sheet(res) -> pd.DataFrame:
    rows = []
    for _, s in res.skus.sort_values("order").iterrows():
        ob = s["other_best"]
        if ob is None or (isinstance(ob, float) and pd.isna(ob)):
            continue
        b1, b2 = s["main_best"], s["main_second"]
        c = ob["comparable_cost"]
        d1 = c - b1["comparable_cost"] if isinstance(b1, dict) else None
        d2 = c - b2["comparable_cost"] if isinstance(b2, dict) else None
        rows.append({
            "SKU": s["sku"], "POL": s["pol"], "POD": s["pod"], "Tipo contenedor": s["cont_type"],
            "Otro agente": ob["provider"], "Naviera": ob["carrier"] or MSG["NO_CARRIER"], "Mejor tarifa otro agente (USD)": c,
            "Estado oferta": "Condicionada" if ob["_elig"] == "conditional" else "Válida",
            "Mejor principal (USD)": _o(b1, "comparable_cost"), "Proveedor principal 1": _o(b1, "provider"),
            "Dif. vs mejor principal": d1,
            "2ª mejor principal (USD)": _o(b2, "comparable_cost"), "Proveedor principal 2": _o(b2, "provider"),
            "Dif. vs 2ª principal": d2,
            "Lectura": ("Más económica que los principales" if d1 is not None and d1 < 0 else
                        "Sin referencia principal" if d1 is None else "No mejora a los principales"),
            "_color": "green" if (d1 is not None and d1 < 0) else ("blue" if d1 is None else "white"),
        })
    return pd.DataFrame(rows)


def requirements_sheet(res) -> pd.DataFrame:
    t = res.tender.sort_values("order")
    return pd.DataFrame({
        "SKU": t["sku"], "Movimiento": t["move_type"], "Lugar de cargue": t["loading"], "POL": t["pol"], "POD": t["pod"],
        "Delivery": t["delivery"], "País": t["country"], "Tipo contenedor": t["cont_type"],
        "Días libres mínimos en destino": t["dft_required"], "Volumen TEU/trim.": t["volume_teu"],
        "Navieras restringidas": t["restricted"].map(", ".join), "Navieras condicionadas": t["conditional"].map(", ".join),
        "Navieras preferidas (solo aviso)": t["preferred"].map(", ".join),
        "Restricción ambigua (N-08)": t["restriction_ambiguous"].map({True: "Sí", False: ""}),
        "SNETOR Remarks (texto original)": t["snetor_remarks"],
    })


def summary_sheet(res) -> pd.DataFrame:
    s, o = res.skus, res.offers
    live = o[(o["elig_code"] != "historic") & (o["elig_code"] != "not_in_tender")]
    n = len(s)
    quoted = int((s["n_offers"] > 0).sum())
    rows = [
        ("Rutas solicitadas (SKU del tender)", n),
        ("Rutas cotizadas (al menos una tarifa)", quoted),
        ("Rutas pendientes / sin cotización", n - quoted),
        ("% rutas cotizadas", f"{quoted / n * 100:.0f} %" if n else "—"),
        ("Rutas con recomendación (pendiente de aprobación humana)", int((s["color"] == "green").sum())),
        ("Rutas sin ofertas válidas o solo condicionadas (rojo)", int((s["color"] == "red").sum())),
        ("Rutas pendientes de revisión (sin posición definitiva)", int((s["color"] == "yellow").sum())),
        ("Rutas donde la tarifa más baja recibida NO es la mejor válida", int(((s["n_offers"] > 0) & s["has_valid"] & ~s["lowest_received_is_valid"]).sum())),
        ("Ofertas con naviera restringida", int(s["n_restricted"].sum())),
        ("Ofertas excluidas del ranking", int((live["elig_code"] == "excluded").sum())),
        ("Ofertas sin posición definitiva", int((live["elig_code"] == "no_position").sum())),
        ("SKU recibidos que no están en el tender", int((o["elig_code"] == "not_in_tender").sum())),
        ("Aprobaciones / rechazos", "Los registra el usuario: el agente no aprueba ni rechaza (G-02, N-25)"),
    ]
    df = pd.DataFrame(rows, columns=["Indicador", "Valor"])
    prov = []
    for p, g in live.groupby("provider"):
        q = g[g["rate"].notna()]
        wins = int(s["winner"].fillna("").str.split(" / ").apply(lambda xs: p in xs).sum())
        prov.append({"Proveedor": p, "Principal": "Sí" if g["is_main"].iloc[0] else "No (spot)",
                     "SKU cotizados": q["sku"].nunique(), "% cobertura": f"{q['sku'].nunique() / n * 100:.0f} %" if n else "—",
                     "Alternativas": len(q), "Rutas ganadoras (mejor válida)": wins,
                     "Posición 1 en ranking": int((q["position"] == 1).sum()),
                     "Excluidas": int((q["elig_code"] == "excluded").sum()),
                     "Sin posición definitiva": int((q["elig_code"] == "no_position").sum()),
                     "Condicionadas": int((q["elig_code"] == "conditional").sum())})
    provdf = pd.DataFrame(prov).sort_values("Rutas ganadoras (mejor válida)", ascending=False) if prov else pd.DataFrame()
    return df, provdf


def exercise_conclusion(res) -> dict[str, str]:
    """Resume la corrida con los resultados del motor y sus alertas vigentes."""
    states = res.skus["color"].value_counts()
    eligibility = res.offers["elig_code"].value_counts()
    data_rules = {"I-01/I-02", "I-03", "I-05", "I-06", "V-07", "N-04"}
    data_issues = res.alerts.loc[res.alerts["regla"].isin(data_rules), "sku"].nunique()
    critical_changes = res.change_alerts.loc[res.change_alerts["tipo"].eq("Crítica"), "sku"].nunique()
    recommended = states.get("green", 0)
    red = states.get("red", 0)
    pending = states.get("yellow", 0)
    unquoted = states.get("grey", 0)
    conditioned = eligibility.get("conditional", 0)
    excluded = eligibility.get("excluded", 0)
    if res.changes.empty:
        version_scope = "La corrida carece de cambios comparables entre versiones."
    else:
        version_scope = f"Se registraron {len(res.changes)} cambios o comparaciones entre versiones."
    return {
        "Aciertos": f"El motor evaluó las rutas del tender ({len(res.skus)}) e identificó las que tienen una recomendación válida ({recommended}).",
        "Errores e incumplimientos detectados": (
            f"Alternativas excluidas ({excluded}), SKU con datos faltantes o inconsistentes ({data_issues}) y SKU con cambios críticos ({critical_changes}). "
            "Las alertas y el reporte de cambios identifican las reglas aplicadas."
        ),
        "Limitaciones": (
            f"Rutas sin cotización ({unquoted}), pendientes de validación ({pending}) y sin oferta válida sin condiciones ({red}). "
            f"{version_scope} El resultado depende de los archivos cargados y requiere contraste con las fuentes."
        ),
        "Supervisión humana": (
            f"El equipo debe revisar las ofertas condicionadas ({conditioned}) y atender los casos pendientes o sin opción válida. "
            "La aprobación, la adjudicación y la distribución del volumen corresponden al equipo (G-02, G-04)."
        ),
    }


def detail_sheet(res) -> pd.DataFrame:
    o = res.offers.copy()
    cols = {"sku": "SKU", "position": "Posición", "provider": "Agente de carga", "version": "Versión", "carrier": "Naviera",
            "rate": "Flete USD", "dthc": "DTHC USD", "comparable_cost": "Costo comparable USD", "diff_display": "Diferencia USD (A-06)",
            "dft": "Días libres destino", "dft_required": "Mínimo exigido", "oft": "Días libres origen", "tt": "Tránsito",
            "bl_cost": "BL", "aes_cost": "AES", "valid_from": "Vigencia desde", "valid_to": "Vigencia hasta",
            "eligibility": "Estado", "alerts": "Observaciones / semáforo", "ff_remarks": "FF Remarks (original)",
            "file": "Archivo fuente", "sheet": "Hoja", "row": "Fila", "carrier_source": "Origen naviera", "color": "_color"}
    o = o[list(cols)].rename(columns=cols)
    o["Posición"] = o["Posición"].map(lambda v: "" if pd.isna(v) else int(v))
    return o


def to_excel(res) -> bytes:
    buf = io.BytesIO()
    main, other, req = main_sheet(res), other_sheet(res), requirements_sheet(res)
    summ, prov = summary_sheet(res)
    det = detail_sheet(res)
    al = pd.concat([res.change_alerts, res.alerts], ignore_index=True)
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        main.drop(columns="_color").to_excel(xw, sheet_name="Main Agents Comparison", index=False, startrow=2)
        (other.drop(columns="_color") if not other.empty else pd.DataFrame({"Info": ["Ningún otro agente presentó alternativas válidas"]})
         ).to_excel(xw, sheet_name="Other Agents Comparison", index=False, startrow=2)
        req.to_excel(xw, sheet_name="Route Requirements", index=False, startrow=2)
        summ.to_excel(xw, sheet_name="Tender Summary", index=False, startrow=2)
        if not prov.empty:
            prov.to_excel(xw, sheet_name="Tender Summary", index=False, startrow=len(summ) + 6)
        det.drop(columns="_color").to_excel(xw, sheet_name="Alternatives Detail", index=False, startrow=2)
        al.to_excel(xw, sheet_name="Alerts", index=False, startrow=2)
        records_to_state(res.records).to_excel(xw, sheet_name=STATE_SHEET, index=False)
        wb = xw.book
        stamp = f"Generado {dt.datetime.now():%d/%m/%Y %H:%M} · {DISCLAIMER}"
        for name, df in [("Main Agents Comparison", main), ("Other Agents Comparison", other), ("Alternatives Detail", det)]:
            ws = wb[name]
            ws["A1"] = name
            ws["A1"].font = Font(bold=True, size=14)
            ws["A2"] = stamp
            _style_sheet(ws, header_row=3)
            if not df.empty and "_color" in df:
                for i, c in enumerate(df["_color"], start=4):
                    if c in COLORS and c != "white":
                        for j in range(1, ws.max_column + 1):
                            ws.cell(row=i, column=j).fill = _fill(COLORS[c])
        for name in ["Route Requirements", "Alerts"]:
            ws = wb[name]
            ws["A1"] = name
            ws["A1"].font = Font(bold=True, size=14)
            _style_sheet(ws, header_row=3)
        ws = wb["Tender Summary"]
        ws["A1"] = "Tender Summary"
        ws["A1"].font = Font(bold=True, size=14)
        ws["A2"] = stamp
        _style_sheet(ws, header_row=3, widths={1: 62, 2: 26})
        if not prov.empty:
            r0 = len(summ) + 7
            for c in ws[r0]:
                if c.value:
                    c.font = Font(bold=True, color="FFFFFF")
                    c.fill = _fill("1F3864")
            ws.cell(row=r0 - 1, column=1, value="Desempeño por proveedor").font = Font(bold=True)
        conclusion_row = ws.max_row + 2
        ws.cell(row=conclusion_row, column=1, value="Conclusión del ejercicio").font = Font(bold=True, size=12)
        for row, (label, text) in enumerate(exercise_conclusion(res).items(), start=conclusion_row + 1):
            ws.cell(row=row, column=1, value=label).font = Font(bold=True)
            ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=9)
            cell = ws.cell(row=row, column=2, value=text)
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            ws.row_dimensions[row].height = 42
        ws.auto_filter.ref = None
        wb[STATE_SHEET].sheet_state = "visible"
        legend = wb.create_sheet("Leyenda")
        for i, (c, t) in enumerate([("green", "Mejor tarifa válida / recomendación (no es aprobación)"),
                                    ("orange", "Condicionada: requiere validación humana (consignatario)"),
                                    ("yellow", "Aviso o sin posición definitiva (DTHC, duplicados, datos modificados, SKU omitido…)"),
                                    ("red", "Excluida: días libres bajo el mínimo, naviera restringida o información obligatoria faltante; SKU sin ofertas válidas"),
                                    ("grey", "Sin cotización (no se interpreta como USD 0)"),
                                    ("blue", "Sin referencia principal para comparar")], start=1):
            legend.cell(row=i, column=1, value=c).fill = _fill(COLORS[c])
            legend.cell(row=i, column=2, value=t)
        legend.column_dimensions["B"].width = 110
        legend.cell(row=9, column=1, value=DISCLAIMER)
    return buf.getvalue()


def changes_to_excel(res) -> bytes:
    buf = io.BytesIO()
    ch = res.changes.copy()
    color = ch["resultado"].map({MSG["IMPROVED"]: "green", MSG["INCREASED"]: "red", MSG["UNCHANGED"]: "grey"}).fillna("yellow")
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        (ch if not ch.empty else pd.DataFrame({"Info": ["No hay versiones posteriores para comparar"]})).to_excel(xw, sheet_name="Reporte de cambios", index=False, startrow=2)
        res.change_alerts.to_excel(xw, sheet_name="Alertas de actualización", index=False, startrow=2)
        ws = xw.book["Reporte de cambios"]
        ws["A1"] = "Reporte de cambios entre versiones (H-03 / H-04 / N-35)"
        ws["A1"].font = Font(bold=True, size=14)
        ws["A2"] = "Semáforo de variación: verde = Tarifa mejorada · rojo = Incremento de tarifa · gris = Sin cambios. Expresa variación, no elegibilidad (H-04)."
        _style_sheet(ws, header_row=3)
        if not ch.empty:
            for i, c in enumerate(color, start=4):
                for j in range(1, ws.max_column + 1):
                    ws.cell(row=i, column=j).fill = _fill(COLORS[c])
        ws2 = xw.book["Alertas de actualización"]
        ws2["A1"] = "Alertas de actualización (Oportunidad / Revisión / Crítica)"
        ws2["A1"].font = Font(bold=True, size=14)
        _style_sheet(ws2, header_row=3)
    return buf.getvalue()


# ------------------------------------------------------------------ dashboard
def top50(res) -> pd.DataFrame:
    """N-22 / N-23: mayor a menor TEU del tender; empates por orden original; sin volumen al final."""
    s = res.skus.copy()
    s["_has_vol"] = s["volume_teu"].notna()
    s = s.sort_values(["_has_vol", "volume_teu", "order"], ascending=[False, False, True])
    return s.head(50).drop(columns="_has_vol")


def _money(v):
    return "—" if v is None or (isinstance(v, float) and pd.isna(v)) else f"{v:,.0f}"


def dashboard_html(res, title="Freight Tender — Dashboard Top 50") -> str:
    s, o = res.skus, res.offers
    n = len(s)
    quoted = int((s["n_offers"] > 0).sum())
    complete = int(s["has_valid"].sum())
    live = o[o["elig_code"].isin(["valid", "conditional", "no_position", "excluded"])]
    kpis = [
        ("Rutas cotizadas", f"{quoted / n * 100:.0f} %" if n else "—", f"{quoted} de {n}"),
        ("Rutas con mejor tarifa válida", f"{complete / n * 100:.0f} %" if n else "—", f"{complete} de {n}"),
        ("Rutas sin ofertas", str(n - quoted), "gris"),
        ("Rutas con ofertas que incumplen", str(int((s['n_excluded'] > 0).sum())), "días libres, naviera o datos faltantes"),
        ("Ofertas con naviera restringida", str(int(s["n_restricted"].sum())), "V-02"),
        ("Rutas sin recomendación", str(int((s["color"] == "red").sum())), "A-01 / N-12"),
    ]
    wins = {}
    for w in s["winner"].fillna(""):
        for p in [x for x in w.split(" / ") if x]:
            wins[p] = wins.get(p, 0) + 1
    maxw = max(wins.values(), default=1)
    bars = "".join(f'<div class="bar"><span class="bl">{html.escape(p)}</span><span class="bf" style="width:{v / maxw * 100:.0f}%"></span><span class="bv">{v}</span></div>'
                   for p, v in sorted(wins.items(), key=lambda x: -x[1]))
    t = top50(res)
    color_map = {"green": "#C6EFCE", "yellow": "#FFEB9C", "red": "#FFC7CE", "grey": "#E7E6E6"}
    trs = []
    for i, (_, r) in enumerate(t.iterrows(), 1):
        trs.append(
            f"<tr style='background:{color_map.get(r['color'], '#fff')}'><td>{i}</td><td><b>{html.escape(str(r['sku']))}</b></td>"
            f"<td>{html.escape(str(r['pol']))} → {html.escape(str(r['pod']))}<br><small>{html.escape(str(r['move_type']))} · {html.escape(str(r['cont_type']))} · {html.escape(str(r['delivery']))}</small></td>"
            f"<td class='n'>{_money(r['volume_teu'])}</td><td class='n'>{int(r['n_providers'])}</td><td>{html.escape(r['carriers'] or '—')}</td>"
            f"<td class='n'>{_money(r['ft_min'])} / {_money(r['ft_max'])}</td><td class='n'>{_money(r['dft_required'])}</td>"
            f"<td class='n'>{_money(r['rate_min'])} / {_money(r['rate_max'])}</td><td class='n'>{_money(r['rate_spread'])}</td>"
            f"<td class='n'><b>{_money(r['best_valid_cost'])}</b></td><td>{html.escape(r['winner'] or '—')}<br><small>{html.escape(r['winner_carrier'] or '')}</small></td>"
            f"<td><small>{html.escape(r['status'])}</small></td></tr>")
    kp = "".join(f"<div class='k'><div class='kl'>{a}</div><div class='kv'>{b}</div><div class='ks'>{c}</div></div>" for a, b, c in kpis)
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body{{font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;margin:24px;color:#1b1f24;background:#f6f7f9}}
h1{{font-size:22px;margin:0 0 4px}} .sub{{color:#5b6470;font-size:13px;margin-bottom:18px}}
.ks{{color:#6b7480;font-size:12px}} .kg{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:18px}}
.k{{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:12px 14px}} .kl{{font-size:12px;color:#5b6470}} .kv{{font-size:26px;font-weight:650;margin:2px 0}}
.card{{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:14px;margin-bottom:18px}}
.bar{{display:flex;align-items:center;gap:8px;margin:5px 0}} .bl{{width:110px;font-size:13px}} .bf{{height:14px;background:#2f6fde;border-radius:3px}} .bv{{font-size:13px;color:#333}}
table{{border-collapse:collapse;width:100%;font-size:12.5px;background:#fff}} th{{background:#1f3864;color:#fff;text-align:left;padding:7px;position:sticky;top:0}}
td{{padding:6px 7px;border-bottom:1px solid #e6e6e6;vertical-align:top}} td.n{{text-align:right;white-space:nowrap}} small{{color:#4a525c}}
.legend span{{display:inline-block;padding:2px 8px;border-radius:4px;margin-right:6px;font-size:12px}}
</style></head><body>
<h1>{html.escape(title)}</h1>
<div class="sub">Generado {dt.datetime.now():%d/%m/%Y %H:%M} · Top 50 rutas por «Volume (TEUS) Per Quarter» del tender (N-22/N-23) · {html.escape(DISCLAIMER)}</div>
<div class="kg">{kp}</div>
<div class="card"><b>Proveedores con más rutas como mejor tarifa válida</b>{bars or '<p>Sin datos</p>'}</div>
<div class="card legend"><span style="background:#C6EFCE">Recomendación disponible</span><span style="background:#FFEB9C">Pendiente de validación</span><span style="background:#FFC7CE">Sin ofertas válidas / solo condicionadas</span><span style="background:#E7E6E6">Sin cotización</span>
<br><small>«Flete mín./máx.» es la tarifa recibida; «Mejor válida» es la menor que cumple los requisitos. Pueden ser distintas.</small></div>
<table><thead><tr><th>#</th><th>SKU</th><th>Ruta</th><th>TEU</th><th>Opciones</th><th>Navieras</th><th>Free time mín/máx</th><th>Mín. exigido</th><th>Flete mín/máx</th><th>Dif. máx-mín</th><th>Mejor válida USD</th><th>Proveedor ganador</th><th>Estado</th></tr></thead>
<tbody>{''.join(trs)}</tbody></table>
</body></html>"""
