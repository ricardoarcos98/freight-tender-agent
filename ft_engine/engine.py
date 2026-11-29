"""Evaluación de ofertas según el Manual Maestro v2.3.

Elegibilidad de cada oferta:
  no_quote      sin Freight Rate (A-11)                        -> gris, fuera del ranking
  excluded      días libres bajo el mínimo, naviera prohibida,  -> rojo, visible, fuera del ranking válido
                falta DFT (V-07), falta vigencia (N-04)
  no_position   DTHC Door pendiente, datos maestros cambiados,  -> amarillo, visible sin posición definitiva
                duplicados, SKU omitido, días libres ilegibles
  conditional   naviera con condición formal (V-03/N-09)       -> en el ranking, nunca referencia del diferencial
  valid         cumple todo                                     -> en el ranking
Los avisos informativos (sin carrier, vigencia parcial, subject to, preferida, >USD 200, No TT…)
no cambian la elegibilidad. El agente NUNCA adjudica (G-02)."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

import pandas as pd

from .config import MASTER_FIELDS, MSG, norm_text
from .parsers import ff_informative_alerts, parse_days, parse_dthc, to_number

ELIG_ORDER = {"valid": 0, "conditional": 1, "no_position": 2, "excluded": 3, "no_quote": 4, "not_in_tender": 5, "historic": 6}
ELIG_LABEL = {
    "valid": "Válida", "conditional": "Condicionada", "no_position": "Sin posición definitiva",
    "excluded": "Excluida del ranking", "no_quote": "Sin cotización", "not_in_tender": "SKU fuera del tender",
    "historic": "Histórico",
}


@dataclass
class Settings:
    main_agents: list = field(default_factory=lambda: ["TVS", "Alianza", "UC"])
    period_start: dt.date | None = None
    period_end: dt.date | None = None
    carrier_diff_threshold: float = 200.0  # A-08


def _flag(rec, level, msg, rule, effect=None):
    rec["_flags"].append({"level": level, "msg": msg, "rule": rule})
    if effect and ELIG_ORDER[effect] > ELIG_ORDER[rec["_elig"]]:
        rec["_elig"] = effect


def _same(a, b):
    na, nb = to_number(a), to_number(b)
    if na is not None and nb is not None:
        return abs(na - nb) < 1e-9
    return norm_text(a) == norm_text(b)


def _overlap(a, b):
    if None in (a["valid_from"], a["valid_to"], b["valid_from"], b["valid_to"]):
        return True  # sin fechas completas no se puede afirmar independencia
    return not (a["valid_to"] < b["valid_from"] or b["valid_to"] < a["valid_from"])


_IDENT_FIELDS = ["rate", "dft_raw", "oft_raw", "tt_raw", "bl_cost", "aes_cost", "valid_from", "valid_to", "ff_remarks"]


def evaluate(records: list[dict], tender: pd.DataFrame, settings: Settings, history: list[dict] | None = None):
    """Devuelve (offers_df, skus_df, alerts_df)."""
    tk = {r["sku"]: r for r in tender.to_dict("records")}
    recs = [dict(r, _flags=[], _elig="valid") for r in records]

    # ---------------------------------------------------------------- reglas por oferta
    for r in recs:
        t = tk.get(r["sku"])
        if t is None:
            _flag(r, "yellow", MSG["SKU_NOT_FOUND"], "I-03", "not_in_tender")
        if r.get("_omitted_sku"):
            _flag(r, "yellow", MSG["SKU_OMITTED"], "H-02/A-05", "no_position")
        # tarifa
        if r["rate"] is None:
            _flag(r, "grey", MSG["NO_RATE"], "V-06/A-11", "no_quote")
        # navieras
        if not r["carrier"]:
            if r["rate"] is not None:
                _flag(r, "yellow", MSG["NO_CARRIER"], "R-05/A-12")
        elif r.get("carrier_unrecognized"):
            _flag(r, "yellow", f"Naviera «{r['carrier']}» no homologada — confirmar (N-34)", "N-34")
        if r["carrier_source"].startswith("FF Remarks"):
            _flag(r, "info", f"Naviera tomada de FF Remarks (cotización original con Carrier «{r.get('carrier_raw') or 'undefined'}»)", "R-03")
        # días libres en destino
        dp = parse_days(r["dft_raw"], r.get("detention_raw"), r.get("demurrage_raw"))
        r["dft"] = dp.days
        if dp.note and not dp.ambiguous:
            _flag(r, "info", dp.note, "N-29")
        if r["rate"] is not None:
            if dp.ambiguous:
                _flag(r, "yellow", dp.note + " — revisar", "V-07", "no_position")
            elif dp.days is None:
                _flag(r, "red", MSG["MISSING_INFO"] + " (días libres en destino)", "V-07", "excluded")
            elif t is not None and t["dft_required"] is not None and dp.days < t["dft_required"]:
                _flag(r, "red", f"{MSG['DFT_BELOW']}: ofrece {dp.days:g}, exige {t['dft_required']:g}", "V-01", "excluded")
        # restricciones de la ruta (solo SNETOR Remarks del tender, N-32)
        if t is not None and r["carrier"]:
            if r["carrier"] in t["restricted"]:
                _flag(r, "red", f"{MSG['RESTRICTED']} ({r['carrier']})", "V-02", "excluded")
            elif r["carrier"] in t["conditional"]:
                _flag(r, "cond", MSG["CONSIGNEE"], "V-03/V-05/N-10/A-02", "conditional")
            if r["carrier"] in t["preferred"]:
                _flag(r, "info", f"Naviera preferida por SNETOR: {r['carrier']}", "A-03")
            if t["restriction_ambiguous"]:
                _flag(r, "yellow", f"Restricción ambigua en la ruta: «{t['snetor_remarks']}» — revisión humana", "N-08")
        # tránsito
        r["tt"] = to_number(r["tt_raw"])
        if r["tt"] is None:
            r["tt_display"] = MSG["NO_TT"]
            if r["rate"] is not None:
                _flag(r, "info", MSG["NO_TT"], "V-09")
        else:
            r["tt_display"] = f"{r['tt']:g}"
        # vigencia (N-04 / N-05)
        if r["rate"] is not None:
            if r["valid_from"] is None or r["valid_to"] is None:
                _flag(r, "red", MSG["VALIDITY_MISSING"], "N-04", "excluded")
            elif settings.period_start and settings.period_end and (
                    r["valid_from"] > settings.period_start or r["valid_to"] < settings.period_end):
                _flag(r, "yellow", f"{MSG['PARTIAL_VALIDITY']} ({r['valid_from']:%d/%m/%Y}–{r['valid_to']:%d/%m/%Y})", "N-05")
        # costo comparable (C-01 a C-07, A-10)
        r["dthc"] = None
        r["comparable_cost"] = r["rate"]
        if t is not None and t["is_door"] and r["rate"] is not None:
            d = parse_dthc(r.get("ff_remarks"))
            if d.status == "included":
                _flag(r, "info", MSG["DTHC_INCLUDED"], "C-04")
            elif d.status == "amount":
                r["dthc"] = d.amount
                r["comparable_cost"] = r["rate"] + d.amount
                _flag(r, "info", f"DTHC adicional USD {d.amount:g} sumado al flete (costo comparable USD {r['comparable_cost']:g})", "C-02/C-05")
            else:
                r["comparable_cost"] = None
                _flag(r, "yellow", MSG["DTHC_MISSING"], "C-06", "no_position")
        # datos maestros modificados (I-01/I-02)
        if t is not None:
            changed = []
            for f in MASTER_FIELDS:
                ov = r.get("m_" + f)
                if ov == "__absent__" or ov is None:
                    continue
                tv = t.get(f + "_raw", t.get(f)) if f == "dft_required" else t.get(f)
                if not _same(ov, tv):
                    changed.append(f"{f}: tender «{tv}» / oferta «{ov}»")
            if changed:
                _flag(r, "yellow", MSG["MASTER_MODIFIED"] + " (" + "; ".join(changed) + ")", "I-01/I-02", "no_position")
        # FF Remarks informativos
        for msg in ff_informative_alerts(r.get("ff_remarks")):
            _flag(r, "yellow" if "N-11" in msg else "info", msg, "N-06/N-11")

    # ---------------------------------------------------------------- duplicados y vigencias independientes
    groups = defaultdict(list)
    for r in recs:
        if r["rate"] is not None:
            groups[(r["provider"], r["version_num"], r["sku"], r["carrier"])].append(r)
    for g in groups.values():
        if len(g) < 2:
            continue
        g.sort(key=lambda x: (x["valid_from"] or dt.date.min, x["row"]))
        consolidated = set()
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                a, b = g[i], g[j]
                if a["uid"] in consolidated or b["uid"] in consolidated:
                    continue
                if not _overlap(a, b):  # N-30: tarifas independientes por vigencia
                    _flag(b, "info", f"Tarifa independiente por vigencia (N-30) junto a la de {a['valid_from']:%d/%m}–{a['valid_to']:%d/%m}", "N-30")
                    if b["rate"] > a["rate"]:  # N-31
                        _flag(b, "yellow", (f"Incremento entre períodos: {a['provider']} · {a['carrier'] or 's/naviera'} · {a['sku']}: "
                                            f"USD {a['rate']:g} vence {a['valid_to']:%d/%m/%Y}; desde {b['valid_from']:%d/%m/%Y} USD {b['rate']:g} "
                                            f"(+USD {b['rate'] - a['rate']:g})"), "N-31")
                    continue
                if all(_same(a.get(f), b.get(f)) for f in _IDENT_FIELDS):  # I-04
                    consolidated.add(b["uid"])
                    b["_dup_of"] = a["uid"]
                    _flag(a, "info", f"Duplicado idéntico consolidado (fila {b['row']})", "I-04")
                elif not _same(a["rate"], b["rate"]):  # I-05
                    for x in (a, b):
                        _flag(x, "yellow", MSG["DUP_RATES"], "I-05", "no_position")
                else:  # I-06
                    for x in (a, b):
                        _flag(x, "yellow", MSG["DUP_CONDITIONS"], "I-06", "no_position")
    recs = [r for r in recs if "_dup_of" not in r]

    # ---------------------------------------------------------------- A-08: > USD 200 entre navieras del mismo agente
    by_ps = defaultdict(list)
    for r in recs:
        if r["rate"] is not None and r["carrier"]:
            by_ps[(r["provider"], r["sku"])].append(r)
    for g in by_ps.values():
        carriers = {x["carrier"] for x in g}
        if len(carriers) < 2:
            continue
        lo, hi = min(g, key=lambda x: x["rate"]), max(g, key=lambda x: x["rate"])
        if hi["rate"] - lo["rate"] > settings.carrier_diff_threshold:
            for x in g:
                _flag(x, "info", (f"Aviso: diferencia entre navieras de {x['provider']} superior a USD {settings.carrier_diff_threshold:g} "
                                  f"({lo['carrier']} {lo['rate']:g} vs {hi['carrier']} {hi['rate']:g})"), "A-08")

    # ---------------------------------------------------------------- histórico (N-17)
    hist = [dict(r, _flags=[{"level": "yellow", "msg": MSG["CARRIER_OMITTED"], "rule": "N-17"}], _elig="historic",
                 dft=parse_days(r["dft_raw"], r.get("detention_raw"), r.get("demurrage_raw")).days,
                 tt=to_number(r["tt_raw"]), tt_display=(MSG["NO_TT"] if to_number(r["tt_raw"]) is None else f"{to_number(r['tt_raw']):g}"),
                 comparable_cost=r["rate"], dthc=None) for r in (history or [])]

    # ---------------------------------------------------------------- ranking por SKU
    by_sku = defaultdict(list)
    for r in recs:
        by_sku[r["sku"]].append(r)
    main = {m.lower() for m in settings.main_agents}

    def rank(lst, field_name):
        lst = sorted(lst, key=lambda x: x["comparable_cost"])
        pos = 0
        prev = None
        for i, x in enumerate(lst, 1):
            if prev is None or abs(x["comparable_cost"] - prev) > 1e-9:
                pos = i
            x[field_name] = pos  # empates comparten posición (O-05)
            prev = x["comparable_cost"]

    sku_rows = []
    for t in tender.to_dict("records"):
        lst = by_sku.get(t["sku"], [])
        for x in lst:
            x["position"] = None
            x["position_main"] = None
        ranked = [x for x in lst if x["_elig"] in ("valid", "conditional") and x["comparable_cost"] is not None]
        rank(ranked, "position")
        rank([x for x in ranked if x["provider"].lower() in main], "position_main")
        valid_nc = [x for x in ranked if x["_elig"] == "valid"]
        ref = min((x["comparable_cost"] for x in valid_nc), default=None)
        for x in lst:  # A-06 / N-13
            if x["comparable_cost"] is None or x["_elig"] in ("no_quote",):
                x["diff_usd"] = None
                x["diff_display"] = "—" if x["rate"] is None else "Costo pendiente"
            elif ref is None:
                x["diff_usd"] = None
                x["diff_display"] = MSG["NO_REFERENCE"]
            else:
                x["diff_usd"] = x["comparable_cost"] - ref
                x["diff_display"] = f"{x['diff_usd']:+,.0f}"
        quoted = [x for x in lst if x["rate"] is not None]
        recommended = sorted(valid_nc, key=lambda x: x["comparable_cost"])
        leaders = [x for x in ranked if x["position"] == 1]
        if not quoted:
            status, color = MSG["NO_QUOTE_STATE"], "grey"
        elif not ranked:
            if any(x["_elig"] == "no_position" for x in quoted):
                status, color = "Pendiente de validación — sin posición definitiva", "yellow"
            else:
                status, color = MSG["NO_VALID"], "red"
        elif not valid_nc:
            status, color = "Sin recomendación — todas las alternativas están condicionadas (N-12)", "red"
        else:
            status, color = "Recomendación disponible — pendiente de aprobación humana", "green"
            if any(x["_elig"] == "conditional" for x in leaders):
                status += " · líder económico condicionado"
            if len([x for x in recommended if x["comparable_cost"] == recommended[0]["comparable_cost"]]) > 1:
                status += " · empate (O-05)"
        cheaper_pending = [x for x in quoted if x["_elig"] == "no_position" and x["rate"] is not None and recommended
                           and x["rate"] < recommended[0]["comparable_cost"]]
        mains = sorted([x for x in ranked if x["provider"].lower() in main], key=lambda x: x["comparable_cost"])
        mains_valid = [x for x in mains if x["_elig"] == "valid"]
        others = sorted([x for x in ranked if x["provider"].lower() not in main], key=lambda x: x["comparable_cost"])
        dfts = [x["dft"] for x in quoted if x.get("dft") is not None]
        rates = [x["rate"] for x in quoted]
        best = recommended[0] if recommended else None
        sku_rows.append({
            "sku": t["sku"], "order": t["order"], "move_type": t["move_type"], "cont_type": t["cont_type"],
            "loading": t["loading"], "pol": t["pol"], "pod": t["pod"], "delivery": t["delivery"], "country": t["country"],
            "dft_required": t["dft_required"], "volume_teu": t["volume_teu"], "is_door": t["is_door"],
            "restricted": ", ".join(t["restricted"]), "conditional": ", ".join(t["conditional"]),
            "preferred": ", ".join(t["preferred"]), "snetor_remarks": t["snetor_remarks"],
            "n_offers": len(quoted), "n_providers": len({x["provider"] for x in quoted}),
            "providers": ", ".join(sorted({x["provider"] for x in quoted})),
            "carriers": ", ".join(sorted({x["carrier"] or MSG["NO_CARRIER"] for x in quoted})),
            "ft_min": min(dfts) if dfts else None, "ft_max": max(dfts) if dfts else None,
            "rate_min": min(rates) if rates else None, "rate_max": max(rates) if rates else None,
            "rate_spread": (max(rates) - min(rates)) if rates else None,
            "best_valid_cost": best["comparable_cost"] if best else None,
            "best_valid_rate": best["rate"] if best else None,
            "winner": " / ".join(sorted({x["provider"] for x in recommended if best and x["comparable_cost"] == best["comparable_cost"]})) if best else "",
            "winner_carrier": " / ".join(sorted({x["carrier"] or MSG["NO_CARRIER"] for x in recommended if best and x["comparable_cost"] == best["comparable_cost"]})) if best else "",
            "winner_uid": best["uid"] if best else None,
            "leader_cost": leaders[0]["comparable_cost"] if leaders else None,
            "leader_conditional": any(x["_elig"] == "conditional" for x in leaders),
            "main_best": mains_valid[0] if mains_valid else None,
            # segunda mejor tarifa válida de OTRO agente principal (útil para repartir volumen; el reparto es humano, G-04)
            "main_second": next((x for x in mains_valid[1:] if x["provider"] != mains_valid[0]["provider"]), None) if mains_valid else None,
            "other_best": others[0] if others else None,
            "n_excluded": sum(1 for x in quoted if x["_elig"] == "excluded"),
            "n_restricted": sum(1 for x in quoted if any(f["rule"] == "V-02" for f in x["_flags"])),
            "n_pending": sum(1 for x in quoted if x["_elig"] == "no_position"),
            "cheaper_pending": len(cheaper_pending),
            "status": status, "color": color,
            "has_valid": bool(recommended),
            "lowest_received_is_valid": bool(best and rates and best["rate"] == min(rates)),
        })
    skus = pd.DataFrame(sku_rows)

    # ---------------------------------------------------------------- tabla de ofertas
    all_offers = recs + hist
    rows = []
    for r in all_offers:
        t = tk.get(r["sku"], {})
        level_rank = {"red": 0, "cond": 1, "yellow": 2, "grey": 3, "info": 4}
        flags = sorted(r["_flags"], key=lambda f: level_rank.get(f["level"], 9))
        if r["_elig"] in ("excluded",):
            color = "red"
        elif r["_elig"] in ("no_quote", "historic"):
            color = "grey" if r["_elig"] == "no_quote" else "yellow"
        elif r["_elig"] in ("no_position", "not_in_tender"):
            color = "yellow"
        elif r["_elig"] == "conditional":
            color = "orange"
        elif any(f["level"] == "yellow" for f in flags):
            color = "yellow"
        else:
            color = "green" if r.get("position") == 1 else "white"
        rows.append({
            "sku": r["sku"], "provider": r["provider"], "is_main": r["provider"].lower() in main,
            "version": r["version"], "carrier": r["carrier"] or MSG["NO_CARRIER"], "carrier_raw": r.get("carrier_raw"),
            "position": r.get("position"), "position_main": r.get("position_main"),
            "rate": r["rate"], "dthc": r.get("dthc"), "comparable_cost": r.get("comparable_cost"),
            "diff_display": r.get("diff_display", "—"), "diff_usd": r.get("diff_usd"),
            "dft": r.get("dft"), "dft_raw": r.get("dft_raw"), "dft_required": t.get("dft_required"),
            "oft": r.get("oft_raw"), "tt": r.get("tt_display"), "bl_cost": r.get("bl_cost"), "aes_cost": r.get("aes_cost"),
            "valid_from": r.get("valid_from"), "valid_to": r.get("valid_to"),
            "eligibility": ELIG_LABEL[r["_elig"]], "elig_code": r["_elig"], "color": color,
            "alerts": " | ".join(f"[{f['rule']}] {f['msg']}" for f in flags),
            "ff_remarks": r.get("ff_remarks"), "file": r["file"], "sheet": r["sheet"], "row": r["row"],
            "carrier_source": r["carrier_source"], "uid": r["uid"],
            "_flags": flags, "order": t.get("order", 10 ** 6),
        })
    offers = pd.DataFrame(rows)
    if not offers.empty:
        offers["_eo"] = offers["elig_code"].map(ELIG_ORDER)
        offers = offers.sort_values(["order", "sku", "_eo", "comparable_cost", "rate"], na_position="last").drop(columns="_eo").reset_index(drop=True)

    alerts = build_alerts(offers, skus, settings)
    return offers, skus, alerts


def build_alerts(offers: pd.DataFrame, skus: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Alertas del estado vigente (las de cambio entre versiones están en changes.py). Canal: Excel/dashboard (N-15)."""
    out = []
    critical_rules = {"I-03", "I-05", "I-06", "V-07", "N-04"}  # inconsistencias, duplicados, info faltante (6.2)
    for _, o in offers.iterrows():
        for f in o["_flags"]:
            if f["level"] in ("red", "cond", "yellow"):
                tipo = "Crítica" if f["rule"] in critical_rules else "Revisión"
            elif f["rule"] in ("A-08", "A-03"):
                tipo = "Informativa"
            else:
                continue
            out.append({"tipo": tipo, "sku": o["sku"], "proveedor": o["provider"], "naviera": o["carrier"],
                        "regla": f["rule"], "mensaje": f["msg"]})
    for _, s in skus.iterrows():
        if s["color"] == "red":
            out.append({"tipo": "Crítica", "sku": s["sku"], "proveedor": "", "naviera": "", "regla": "A-01/N-12", "mensaje": s["status"]})
        if s["cheaper_pending"]:
            out.append({"tipo": "Revisión", "sku": s["sku"], "proveedor": "", "naviera": "", "regla": "O-04",
                        "mensaje": f"{s['cheaper_pending']} oferta(s) sin posición definitiva con flete menor que la recomendada — validar"})
    # seguimiento por proveedor
    if not offers.empty:
        total = len(skus)
        live = offers[offers["elig_code"] != "historic"]
        for prov, g in live.groupby("provider"):
            quoted = g[g["rate"].notna() & (g["elig_code"] != "not_in_tender")]["sku"].nunique()
            pct = quoted / total * 100 if total else 0
            out.append({"tipo": "Seguimiento", "sku": "", "proveedor": prov, "naviera": "", "regla": "6.2",
                        "mensaje": f"Cotizó {quoted} de {total} rutas ({pct:.0f} %); pendientes: {total - quoted}"})
    df = pd.DataFrame(out, columns=["tipo", "sku", "proveedor", "naviera", "regla", "mensaje"])
    order = {"Crítica": 0, "Oportunidad": 1, "Revisión": 2, "Informativa": 3, "Seguimiento": 4}
    if not df.empty:
        df = df.sort_values(by=["tipo", "sku"], key=lambda s: s.map(order) if s.name == "tipo" else s).reset_index(drop=True)
    return df
