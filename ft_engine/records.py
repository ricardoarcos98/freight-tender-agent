"""Convierte hojas leídas en registros de oferta normalizados (una fila por naviera, R-02)
y el tender en la base maestra de rutas. No altera valores: guarda el dato original."""
from __future__ import annotations

import re

import pandas as pd

from .config import STATE_SHEET  # noqa: F401  (re-export útil)
from .parsers import (find_carriers, is_undefined_carrier, normalize_carrier_cell, parse_snetor_remarks,
                      to_date, to_number)

RECORD_FIELDS = [
    "uid", "provider", "version", "version_num", "update_type", "carrier_scope", "file", "sheet", "row", "quote_group",
    "sku", "carrier", "carrier_raw", "carrier_source", "carrier_unrecognized",
    "rate_raw", "rate", "currency", "bl_cost", "aes_cost", "oft_raw", "dft_raw", "detention_raw", "demurrage_raw",
    "tt_raw", "valid_from", "valid_to", "ff_remarks", "offer_snetor_remarks",
    "m_move_type", "m_loading", "m_pol", "m_pod", "m_delivery", "m_country", "m_cont_type", "m_dft_required", "m_volume_teu",
]


def _get(row, mapping, key):
    col = mapping.get(key)
    if col is None:
        return None
    v = row.get(col)
    if isinstance(v, float) and pd.isna(v):
        return None
    return v


def build_tender(sheet) -> pd.DataFrame:
    """sheet: SheetData del tender. Devuelve una fila por SKU con reglas de ruta interpretadas."""
    m = sheet.mapping
    rows = []
    for order, (_, r) in enumerate(sheet.df.iterrows()):
        sku = str(_get(r, m, "sku")).strip()
        remarks = _get(r, m, "snetor_remarks")
        rr = parse_snetor_remarks(remarks)
        move = _get(r, m, "move_type")
        rows.append({
            "sku": sku, "order": order, "source_row": int(r["_row"]),
            "move_type": move, "loading": _get(r, m, "loading"), "pol": _get(r, m, "pol"), "pod": _get(r, m, "pod"),
            "delivery": _get(r, m, "delivery"), "country": _get(r, m, "country"), "cont_type": _get(r, m, "cont_type"),
            "dft_required_raw": _get(r, m, "dft_required"), "dft_required": to_number(_get(r, m, "dft_required")),
            "volume_teu": to_number(_get(r, m, "volume_teu")),
            "snetor_remarks": rr.raw, "restricted": rr.restricted, "conditional": rr.conditional,
            "preferred": rr.preferred, "restriction_ambiguous": rr.ambiguous,
            "is_door": bool(re.search(r"\bto\s+door\b", str(move or ""), re.I)),
        })
    df = pd.DataFrame(rows)
    return df


def build_records(sheet, meta: dict, start_uid: int = 0) -> list[dict]:
    """meta: provider, version, version_num, update_type, carrier_scope(list), file."""
    m = sheet.mapping
    out = []
    uid = start_uid
    scope = meta.get("carrier_scope") or []
    for _, r in sheet.df.iterrows():
        sku = str(_get(r, m, "sku")).strip()
        cell = _get(r, m, "carrier")
        ff = _get(r, m, "ff_remarks")
        carriers, unrec = normalize_carrier_cell(cell)
        source = "Carrier"
        if not carriers:
            # R-03: undefined + FF Remarks con navieras -> una alternativa por naviera
            ff_car = find_carriers(ff)
            if ff_car:
                carriers, source = ff_car, "FF Remarks (R-03)"
            elif len(scope) == 1:
                carriers, source = scope, "Nombre de archivo (N-20)"
            else:
                carriers, source = [""], "Sin naviera (R-05/A-12)"
        base = {
            "provider": meta["provider"], "version": meta["version"], "version_num": meta["version_num"],
            "update_type": meta.get("update_type", ""), "carrier_scope": ", ".join(scope), "file": meta["file"],
            "sheet": sheet.sheet, "row": int(r["_row"]), "quote_group": f"{meta['file']}|{sheet.sheet}|{int(r['_row'])}",
            "sku": sku, "carrier_raw": None if cell is None else str(cell), "carrier_source": source,
            "carrier_unrecognized": bool(unrec),
            "rate_raw": _get(r, m, "rate"), "rate": to_number(_get(r, m, "rate")), "currency": _get(r, m, "currency"),
            "bl_cost": to_number(_get(r, m, "bl_cost")), "aes_cost": to_number(_get(r, m, "aes_cost")),
            "oft_raw": _get(r, m, "oft"), "dft_raw": _get(r, m, "dft"),
            "detention_raw": _get(r, m, "detention"), "demurrage_raw": _get(r, m, "demurrage"),
            "tt_raw": _get(r, m, "tt"),
            "valid_from": to_date(_get(r, m, "valid_from")), "valid_to": to_date(_get(r, m, "valid_to")),
            "ff_remarks": None if ff is None else str(ff), "offer_snetor_remarks": _get(r, m, "snetor_remarks"),
        }
        for k in ["move_type", "loading", "pol", "pod", "delivery", "country", "cont_type", "dft_required", "volume_teu"]:
            base["m_" + k] = _get(r, m, k) if k in m else "__absent__"
        for c in carriers:
            rec = dict(base)
            rec["carrier"] = c
            rec["uid"] = uid
            uid += 1
            out.append(rec)
    return out


def records_to_state(records: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(records)
    for c in RECORD_FIELDS:
        if c not in df.columns:
            df[c] = None
    return df[RECORD_FIELDS]


def state_to_records(df: pd.DataFrame) -> list[dict]:
    recs = []
    for _, r in df.iterrows():
        d = {k: (None if (isinstance(v, float) and pd.isna(v)) else v) for k, v in r.to_dict().items() if k in RECORD_FIELDS}
        d["valid_from"], d["valid_to"] = to_date(d.get("valid_from")), to_date(d.get("valid_to"))
        d["rate"] = to_number(d.get("rate"))
        d["version_num"] = int(to_number(d.get("version_num")) or 1)
        d["carrier"] = "" if d.get("carrier") is None else str(d["carrier"])
        d["carrier_unrecognized"] = str(d.get("carrier_unrecognized")).lower() == "true"
        d["sku"] = str(d.get("sku")).strip()
        recs.append(d)
    return recs


__all__ = ["build_tender", "build_records", "records_to_state", "state_to_records", "RECORD_FIELDS", "is_undefined_carrier"]
