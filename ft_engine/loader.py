"""Lectura flexible de Excel: encuentra la hoja operativa y la fila de encabezados aunque el
proveedor haya movido columnas o cambiado nombres (requerimiento 4.1 / N-03).
Nunca modifica los valores recibidos: conserva la fila y la columna de origen (R-06, H-07)."""
from __future__ import annotations

import io
from dataclasses import dataclass, field

import pandas as pd

from .config import COLUMN_SYNONYMS, EXCLUDED_SHEETS, PREFERRED_SHEET, STATE_SHEET, norm_text

_SYN = {k: [norm_text(s) for s in v] for k, v in COLUMN_SYNONYMS.items()}


def map_columns(headers: list) -> dict:
    """{clave_interna: nombre_columna_original}. Primero coincidencias exactas, luego parciales."""
    mapping, used = {}, set()
    normed = [(h, norm_text(h)) for h in headers if h is not None and str(h).strip()]
    for key, syns in _SYN.items():  # exactas
        for h, nh in normed:
            if h not in used and nh in syns:
                mapping[key] = h
                used.add(h)
                break
    for key, syns in _SYN.items():  # parciales (solo sinónimos largos para evitar falsos positivos)
        if key in mapping:
            continue
        for h, nh in normed:
            if h in used:
                continue
            if any(len(s) >= 6 and (s in nh or nh in s) for s in syns):
                mapping[key] = h
                used.add(h)
                break
    # 'destination free time' contiene 'free time'; evitar que dft_required tome la columna dft
    return mapping


@dataclass
class SheetData:
    sheet: str
    header_row: int  # 1-based, como en Excel
    df: pd.DataFrame  # columnas originales + '_row'
    mapping: dict
    unmapped: list = field(default_factory=list)


def _find_header(raw: pd.DataFrame, max_scan: int = 30):
    best = (None, 0)
    for i in range(min(max_scan, len(raw))):
        row = list(raw.iloc[i].values)
        m = map_columns(row)
        score = len(m) + (5 if "sku" in m else 0)
        if score > best[1]:
            best = (i, score)
    return best[0] if best[1] >= 7 else None  # sku + al menos 2 columnas más


def read_workbook(file_bytes: bytes, filename: str = "") -> tuple[list[SheetData], list[str]]:
    """Devuelve las hojas con estructura de tarifas y los avisos de lectura."""
    notes = []
    xls = pd.ExcelFile(io.BytesIO(file_bytes))
    names = xls.sheet_names
    if STATE_SHEET in names:
        return [], [f"«{filename}» es un comparativo previo (contiene «{STATE_SHEET}»)."]
    candidates = [s for s in names if norm_text(s) not in {norm_text(e) for e in EXCLUDED_SHEETS}]
    skipped = [s for s in names if s not in candidates]
    if skipped:
        notes.append(f"Hojas ignoradas por regla (B-02/N-07): {', '.join(skipped)}")
    # la hoja OFR Rates va primero si existe
    candidates.sort(key=lambda s: 0 if norm_text(s) == norm_text(PREFERRED_SHEET) else 1)
    out = []
    for s in candidates:
        raw = pd.read_excel(xls, sheet_name=s, header=None, dtype=object)
        if raw.empty:
            continue
        h = _find_header(raw)
        if h is None:
            continue
        headers = [str(x).strip() if x is not None and not (isinstance(x, float) and pd.isna(x)) else f"col_{j}"
                   for j, x in enumerate(raw.iloc[h].values)]
        # encabezados repetidos: sufijo para no perder datos
        seen = {}
        for j, hname in enumerate(headers):
            if hname in seen:
                seen[hname] += 1
                headers[j] = f"{hname}__{seen[hname]}"
            else:
                seen[hname] = 0
        df = raw.iloc[h + 1:].copy()
        df.columns = headers
        df["_row"] = range(h + 2, h + 2 + len(df))
        mapping = map_columns(headers)
        sku_col = mapping.get("sku")
        if sku_col:
            df = df[df[sku_col].notna() & (df[sku_col].astype(str).str.strip() != "")]
        if df.empty:
            continue
        unmapped = [c for c in headers if c not in mapping.values() and not c.startswith("col_")]
        out.append(SheetData(s, h + 1, df.reset_index(drop=True), mapping, unmapped))
    if not out:
        notes.append(f"«{filename}»: no se encontró una hoja con encabezados reconocibles (SKU/ID_LEVEL, Freight Rate, Carrier…).")
    return out, notes


def read_state(file_bytes: bytes) -> pd.DataFrame | None:
    """Historial de ofertas guardado en un comparativo previo (requerimiento 6: cargar el comparativo generado)."""
    xls = pd.ExcelFile(io.BytesIO(file_bytes))
    if STATE_SHEET not in xls.sheet_names:
        return None
    return pd.read_excel(xls, sheet_name=STATE_SHEET, dtype=object)
