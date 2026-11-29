"""Orquestación: tender + archivos de oferta (+ comparativo previo) -> resultados."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .changes import change_alerts, change_report
from .engine import Settings, evaluate
from .loader import read_state, read_workbook
from .records import build_records, build_tender, state_to_records
from .versions import assemble


@dataclass
class OfferFile:
    name: str
    data: bytes
    provider: str
    version_num: int
    update_type: str = ""          # "" para V1, "Completa" o "Parcial"
    carrier_scope: list = field(default_factory=list)


@dataclass
class Result:
    tender: pd.DataFrame
    records: list
    offers: pd.DataFrame
    skus: pd.DataFrame
    alerts: pd.DataFrame
    changes: pd.DataFrame
    change_alerts: pd.DataFrame
    notes: list
    settings: Settings


def load_tender(data: bytes, name: str):
    sheets, notes = read_workbook(data, name)
    if not sheets:
        raise ValueError(f"No se pudo leer el tender «{name}». " + " ".join(notes))
    sh = sheets[0]
    missing = [k for k in ("sku", "pol", "pod", "dft_required") if k not in sh.mapping]
    if missing:
        notes.append(f"Tender: columnas no reconocidas {missing} — confirmar el mapeo (N-03).")
    tender = build_tender(sh)
    dups = tender[tender["sku"].duplicated(keep=False)]["sku"].unique().tolist()
    if dups:
        notes.append(f"Tender con SKU repetidos: {dups} — se usa la primera aparición.")
        tender = tender.drop_duplicates("sku")
    notes.append(f"Tender «{name}»: hoja «{sh.sheet}», encabezados en la fila {sh.header_row}, {len(tender)} SKU.")
    return tender, notes, sh


def run(tender_file: tuple[bytes, str], offer_files: list[OfferFile], settings: Settings,
        previous_state: bytes | None = None, column_overrides: dict | None = None) -> Result:
    tender, notes, _ = load_tender(*tender_file)
    records: list[dict] = []
    if previous_state:
        st = read_state(previous_state)
        if st is not None:
            records = state_to_records(st)
            notes.append(f"Comparativo previo cargado: {len(records)} registros históricos.")
    # si se re-sube un archivo que ya está en el historial, se reemplaza
    new_names = {f.name for f in offer_files}
    records = [r for r in records if r["file"] not in new_names]
    uid = max([int(r["uid"]) for r in records], default=-1) + 1
    for f in offer_files:
        sheets, n = read_workbook(f.data, f.name)
        notes += n
        for sh in sheets:
            if column_overrides and f.name in column_overrides:
                sh.mapping.update(column_overrides[f.name])
            missing = [k for k in ("sku", "rate", "carrier", "dft") if k not in sh.mapping]
            if missing:
                notes.append(f"«{f.name}» hoja «{sh.sheet}»: faltan columnas {missing}; las ofertas quedan con información incompleta (N-03).")
            meta = {"provider": f.provider, "version": f"V{f.version_num}", "version_num": f.version_num,
                    "update_type": f.update_type, "carrier_scope": f.carrier_scope, "file": f.name}
            recs = build_records(sh, meta, uid)
            uid += len(recs)
            records += recs
            notes.append(f"«{f.name}» → {f.provider} V{f.version_num}, hoja «{sh.sheet}»: {len(recs)} alternativas.")
    if not records:
        raise ValueError("No se encontraron filas de cotización ni ofertas en el historial. " + " ".join(notes))
    current, history = assemble(records)
    offers, skus, alerts = evaluate(current, tender, settings, history)
    changes = change_report(records)
    prev_current, prev_hist = assemble(records, drop_latest=True)
    if not changes.empty:
        p_off, p_sku, _ = evaluate(prev_current, tender, settings, prev_hist)
        c_alerts = change_alerts(p_off, p_sku, offers, skus, changes)
    else:
        c_alerts = change_alerts(None, None, offers, skus, changes)
    return Result(tender, records, offers, skus, alerts, changes, c_alerts, notes, settings)
