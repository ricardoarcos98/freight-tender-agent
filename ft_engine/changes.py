"""Reporte de cambios entre versiones (H-03, H-04, N-35, V-10) y alertas de actualización (6.2)."""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from .config import MSG
from .parsers import to_number


def _fmt_period(r):
    if r.get("valid_from") and r.get("valid_to"):
        return f"{r['valid_from']:%d/%m/%Y}–{r['valid_to']:%d/%m/%Y}"
    return "Sin vigencia"


def _covers(new, olds):
    if not new.get("valid_from") or not new.get("valid_to"):
        return False
    return all(o.get("valid_from") and o.get("valid_to") and new["valid_from"] <= o["valid_from"] and new["valid_to"] >= o["valid_to"]
               for o in olds)


def _non_overlapping(olds):
    s = sorted(olds, key=lambda o: o.get("valid_from") or pd.Timestamp.min.date())
    for a, b in zip(s, s[1:]):
        if not (a.get("valid_to") and b.get("valid_from") and a["valid_to"] < b["valid_from"]):
            return False
    return True


def _other_changes(o, n):
    out = []
    for f, label in (("dft_raw", "Días libres destino"), ("tt_raw", "Tránsito"), ("bl_cost", "BL"), ("aes_cost", "AES"),
                     ("oft_raw", "Días libres origen")):
        a, b = o.get(f), n.get(f)
        na, nb = to_number(a), to_number(b)
        if na is not None and nb is not None:
            same = abs(na - nb) < 1e-9
        else:
            same = str(a if a is not None else "").strip().lower() == str(b if b is not None else "").strip().lower()
        if not same:
            out.append(f"{label}: {a if a is not None else '—'} → {b if b is not None else '—'}")
    return out


def change_report(records: list[dict]) -> pd.DataFrame:
    """Compara la última versión de cada proveedor contra la anterior vigente, por SKU y naviera."""
    from .versions import assemble
    by_prov = defaultdict(lambda: defaultdict(list))
    for r in records:
        by_prov[r["provider"]][int(r["version_num"])].append(r)
    rows = []
    for prov, vers in by_prov.items():
        vnums = sorted(vers)
        if len(vnums) < 2:
            continue
        latest = vers[vnums[-1]]
        prev_recs = [r for v in vnums[:-1] for r in vers[v]]
        prev_set, _ = assemble(prev_recs)
        old = defaultdict(list)
        for r in prev_set:
            if r["rate"] is not None:
                old[(r["sku"], r["carrier"] or "")].append(r)
        new = defaultdict(list)
        for r in latest:
            if r["rate"] is not None:
                new[(r["sku"], r["carrier"] or "")].append(r)
        old_skus = {k[0] for k in old}
        utype = (latest[0].get("update_type") or "").lower()
        scope = {c.strip() for c in str(latest[0].get("carrier_scope") or "").split(",") if c.strip()}
        new_carriers = {k[1] for k in new}
        base = {"proveedor": prov, "version_anterior": f"V{vnums[-2]}", "version_nueva": f"V{vnums[-1]}"}
        for k, ns in sorted(new.items()):
            sku, car = k
            olds = old.get(k, [])
            if not olds:
                rows.append(dict(base, sku=sku, naviera=car or MSG["NO_CARRIER"], vigencia_anterior="", tarifa_anterior=None,
                                 vigencia_nueva=_fmt_period(ns[0]), tarifa_nueva=ns[0]["rate"], variacion_usd=None,
                                 resultado="Nueva ruta cotizada" if sku not in old_skus else "Nueva naviera para la ruta",
                                 otros_cambios="", regla="6.1"))
                continue
            pairs = []
            for n in ns:
                if len(olds) > 1 and _non_overlapping(olds) and _covers(n, olds):  # N-35
                    pairs += [(o, n, "N-35") for o in olds]
                elif len(olds) == 1 and len(ns) == 1:
                    pairs.append((olds[0], n, "H-03"))
                else:
                    match = [o for o in olds if o.get("valid_from") == n.get("valid_from") and o.get("valid_to") == n.get("valid_to")]
                    if len(match) == 1:
                        pairs.append((match[0], n, "H-03"))
                    else:  # correspondencia ambigua: revisión, sin fabricar diferencias (28.2)
                        rows.append(dict(base, sku=sku, naviera=car or MSG["NO_CARRIER"], vigencia_anterior="; ".join(_fmt_period(o) for o in olds),
                                         tarifa_anterior=None, vigencia_nueva=_fmt_period(n), tarifa_nueva=n["rate"], variacion_usd=None,
                                         resultado="Correspondencia ambigua — revisión requerida", otros_cambios="", regla="28.2"))
            for o, n, rule in pairs:
                dv = n["rate"] - o["rate"]
                res = MSG["IMPROVED"] if dv < 0 else MSG["INCREASED"] if dv > 0 else MSG["UNCHANGED"]
                rows.append(dict(base, sku=sku, naviera=car or MSG["NO_CARRIER"], vigencia_anterior=_fmt_period(o), tarifa_anterior=o["rate"],
                                 vigencia_nueva=_fmt_period(n), tarifa_nueva=n["rate"], variacion_usd=dv, resultado=res,
                                 otros_cambios="; ".join(_other_changes(o, n)), regla=rule))
        for k, os_ in sorted(old.items()):
            if k in new:
                continue
            sku, car = k
            if utype.startswith("parc") and car not in (scope or new_carriers):
                continue  # la actualización parcial no toca esta naviera (N-16)
            res, rule = (MSG["SKU_OMITTED"], "H-02/A-05") if (car in new_carriers or utype.startswith("parc")) else (MSG["CARRIER_OMITTED"], "N-17")
            rows.append(dict(base, sku=sku, naviera=car or MSG["NO_CARRIER"], vigencia_anterior="; ".join(_fmt_period(o) for o in os_),
                             tarifa_anterior=os_[0]["rate"], vigencia_nueva="", tarifa_nueva=None, variacion_usd=None,
                             resultado=res, otros_cambios="", regla=rule))
    cols = ["proveedor", "sku", "naviera", "version_anterior", "vigencia_anterior", "tarifa_anterior", "version_nueva",
            "vigencia_nueva", "tarifa_nueva", "variacion_usd", "resultado", "otros_cambios", "regla"]
    return pd.DataFrame(rows, columns=cols)


def change_alerts(prev_offers: pd.DataFrame, prev_skus: pd.DataFrame, offers: pd.DataFrame, skus: pd.DataFrame,
                  changes: pd.DataFrame) -> pd.DataFrame:
    """Alertas de oportunidad / revisión / crítica derivadas de comparar el estado anterior con el actual."""
    out = []
    if prev_skus is None or prev_skus.empty:
        return pd.DataFrame(columns=["tipo", "sku", "proveedor", "naviera", "regla", "mensaje"])
    p = prev_skus.set_index("sku")
    for _, s in skus.iterrows():
        if s["sku"] not in p.index:
            continue
        o = p.loc[s["sku"]]
        if not o["has_valid"] and s["has_valid"]:
            out.append(("Oportunidad", s["sku"], s["winner"], s["winner_carrier"], "6.2",
                        f"Ruta pendiente recibe oferta válida: {s['winner']} USD {s['best_valid_cost']:,.0f}"))
        elif o["has_valid"] and not s["has_valid"]:
            out.append(("Crítica", s["sku"], "", "", "6.2", f"La ruta perdió su mejor alternativa válida (antes {o['winner']} USD {o['best_valid_cost']:,.0f})"))
        elif o["has_valid"] and s["has_valid"] and s["best_valid_cost"] < o["best_valid_cost"] - 1e-9:
            out.append(("Oportunidad", s["sku"], s["winner"], s["winner_carrier"], "H-05",
                        f"Nueva mejor tarifa válida: USD {s['best_valid_cost']:,.0f} (antes USD {o['best_valid_cost']:,.0f}, {o['winner']}). "
                        f"Si existía adjudicación: {MSG['NEW_BEST']}"))
    # ofertas que dejaron de cumplir (V-10 / H-06)
    if prev_offers is not None and not prev_offers.empty:
        key = ["provider", "sku", "carrier"]
        prev_ok = prev_offers[prev_offers["elig_code"].isin(["valid", "conditional"])].set_index(key)
        now = offers.set_index(key)
        for idx in prev_ok.index.unique():
            if idx not in now.index:
                continue
            cur = now.loc[[idx]]
            if (cur["elig_code"] == "excluded").all():
                why = cur.iloc[0]["alerts"]
                msg = MSG["DFT_LOST"] if "V-01" in why else "La oferta dejó de cumplir un requisito obligatorio"
                out.append(("Crítica", idx[1], idx[0], idx[2], "V-10", f"{msg}: {why}"))
    if changes is not None and not changes.empty:
        for _, c in changes.iterrows():
            if c["resultado"] == MSG["INCREASED"]:
                out.append(("Revisión", c["sku"], c["proveedor"], c["naviera"], "H-04",
                            f"{MSG['INCREASED']}: USD {c['tarifa_anterior']:,.0f} → {c['tarifa_nueva']:,.0f} (+{c['variacion_usd']:,.0f})"))
            elif c["resultado"] == MSG["IMPROVED"]:
                out.append(("Oportunidad", c["sku"], c["proveedor"], c["naviera"], "H-04",
                            f"{MSG['IMPROVED']}: USD {c['tarifa_anterior']:,.0f} → {c['tarifa_nueva']:,.0f} ({c['variacion_usd']:,.0f})"))
            if c["otros_cambios"]:
                out.append(("Revisión", c["sku"], c["proveedor"], c["naviera"], "6.1", f"El proveedor modificó condiciones: {c['otros_cambios']}"))
            if c["resultado"] in (MSG["SKU_OMITTED"], MSG["CARRIER_OMITTED"], "Correspondencia ambigua — revisión requerida"):
                out.append(("Revisión", c["sku"], c["proveedor"], c["naviera"], c["regla"], c["resultado"]))
    df = pd.DataFrame(out, columns=["tipo", "sku", "proveedor", "naviera", "regla", "mensaje"])
    order = {"Crítica": 0, "Oportunidad": 1, "Revisión": 2}
    return df.sort_values("tipo", key=lambda s: s.map(order)).reset_index(drop=True) if not df.empty else df
