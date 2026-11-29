"""Interpretación determinística de textos libres: navieras, días libres, DTHC, vigencias,
SNETOR Remarks del tender y nombres de archivo. Cuando algo es ambiguo se devuelve
`ambiguous=True` para que el motor lo marque para revisión humana (nunca se inventa).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

import pandas as pd

from .config import CARRIERS, UNDEFINED_CARRIER_VALUES

# ------------------------------------------------------------------ navieras
_CARRIER_RX = [(canon, re.compile(r"(?<![A-Za-z])(" + "|".join(al) + r")(?![A-Za-z])", re.I))
               for canon, al in CARRIERS.items()]
_ONE_RX = re.compile(r"(?<![A-Za-z])ONE(?![A-Za-z])")  # solo en mayúsculas para no confundir 'one'


def find_carriers(text) -> list[str]:
    """Navieras mencionadas en un texto, en orden de aparición y sin repetir."""
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return []
    t = str(text)
    hits = []
    for canon, rx in _CARRIER_RX:
        for m in rx.finditer(t):
            hits.append((m.start(), canon))
    for m in _ONE_RX.finditer(t):
        hits.append((m.start(), "ONE"))
    out = []
    for _, c in sorted(hits):
        if c not in out:
            out.append(c)
    return out


def is_undefined_carrier(value) -> bool:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return True
    return str(value).strip().lower() in UNDEFINED_CARRIER_VALUES


def normalize_carrier_cell(value) -> tuple[list[str], bool]:
    """Devuelve (navieras canónicas, ambiguo). Una celda puede traer varias ('MSC / Maersk')."""
    if is_undefined_carrier(value):
        return [], False
    found = find_carriers(value)
    if found:
        return found, False
    # texto no reconocido: se conserva tal cual, marcado como ambiguo (N-34)
    return [str(value).strip()], True


# ------------------------------------------------------------------ números
_NUM = re.compile(r"-?\d+(?:[.,]\d+)?")


def to_number(v):
    """Número o None. Nunca convierte vacío en 0 (V-06)."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("USD", "").replace("$", "").replace(" ", "")
    if not s:
        return None
    # 1,250.50 o 1.250,50
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?", s):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


@dataclass
class DaysParse:
    days: float | None
    ambiguous: bool = False
    note: str = ""
    components: dict = field(default_factory=dict)


def parse_days(v, detention=None, demurrage=None) -> DaysParse:
    """Días libres en destino. Soporta '14 det + 5 dem' y columnas separadas (N-29)."""
    det_n, dem_n = to_number(detention), to_number(demurrage)
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == "":
        if det_n is not None and dem_n is not None:
            return DaysParse(det_n + dem_n, note=f"Días libres separados: {det_n:g} detention + {dem_n:g} demurrage (N-29)",
                             components={"detention": det_n, "demurrage": dem_n})
        return DaysParse(None)
    if isinstance(v, (int, float)):
        return DaysParse(float(v))
    s = str(v).strip()
    low = s.lower()
    m_det = re.search(r"(\d+)\s*(?:days?\s*)?(?:det|detention)", low)
    m_dem = re.search(r"(\d+)\s*(?:days?\s*)?(?:dem|demurrage)", low)
    if m_det and m_dem:
        a, b = float(m_det.group(1)), float(m_dem.group(1))
        return DaysParse(a + b, note=f"Días libres separados: {a:g} detention + {b:g} demurrage = {a + b:g} (N-29). Texto original: «{s}»",
                         components={"detention": a, "demurrage": b})
    nums = _NUM.findall(low)
    if len(nums) == 1:
        return DaysParse(float(nums[0].replace(",", ".")))
    return DaysParse(None, ambiguous=True, note=f"Días libres no interpretables: «{s}»")


# ------------------------------------------------------------------ DTHC (C-03 a C-07)
_DTHC_KEY = r"(?:d\.?\s?thc|destination\s+thc|dest\.?\s*thc|thc\s+(?:at\s+)?destin\w*|thc\s+destino)"
_DTHC_INCLUDED = re.compile(_DTHC_KEY + r"[^.;\n]{0,25}\b(?:incl\w*|all\s*in)", re.I)
_DTHC_INCLUDED_REV = re.compile(r"\b(?:incl\w*)\s+(?:the\s+)?" + _DTHC_KEY, re.I)
_DTHC_AMOUNT = re.compile(_DTHC_KEY + r"[^0-9\n]{0,20}?(?:usd|us\$|\$)?\s*(\d[\d,\.]*)", re.I)
_DTHC_AMOUNT_REV = re.compile(r"(?:usd|us\$|\$)\s*(\d[\d,\.]*)\s*(?:/\s*\w+\s*)?" + _DTHC_KEY, re.I)


@dataclass
class DthcParse:
    status: str  # 'included' | 'amount' | 'missing' | 'ambiguous'
    amount: float | None = None
    text: str = ""


def parse_dthc(ff_remarks) -> DthcParse:
    if ff_remarks is None or (isinstance(ff_remarks, float) and pd.isna(ff_remarks)):
        return DthcParse("missing")
    t = str(ff_remarks)
    inc = bool(_DTHC_INCLUDED.search(t) or _DTHC_INCLUDED_REV.search(t))
    amounts = {to_number(m.group(1)) for m in _DTHC_AMOUNT.finditer(t)} | {to_number(m.group(1)) for m in _DTHC_AMOUNT_REV.finditer(t)}
    amounts.discard(None)
    if inc and not amounts:
        return DthcParse("included", text=t)
    if len(amounts) == 1 and not inc:
        return DthcParse("amount", amounts.pop(), text=t)
    if inc or len(amounts) > 1:
        return DthcParse("ambiguous", text=t)
    return DthcParse("missing", text=t)


# ------------------------------------------------------------------ fechas
def to_date(v):
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, (int, float)) and 20000 < v < 80000:  # serial de Excel
        return (dt.datetime(1899, 12, 30) + dt.timedelta(days=float(v))).date()
    try:
        d = pd.to_datetime(str(v), dayfirst=True, errors="coerce")
    except Exception:
        d = pd.NaT
    return None if pd.isna(d) else d.date()


def quarter_bounds(quarter: int, year: int) -> tuple[dt.date, dt.date]:
    start = dt.date(year, 3 * (quarter - 1) + 1, 1)
    end_month = 3 * quarter
    nxt = dt.date(year + (end_month == 12), (end_month % 12) + 1, 1)
    return start, nxt - dt.timedelta(days=1)


# ------------------------------------------------------------------ SNETOR Remarks del tender (V-02/V-03/A-03/N-08/N-09/N-32)
_NEG = re.compile(r"(?:can\s*not|cannot|can't|do\s*not|don't|won't|no)\s+(?:accept|use|take)|not\s+accepted|exclud\w*|avoid|prohibit\w*|restricted|no\s+aceptamos|no\s+se\s+acepta", re.I)
_PREF = re.compile(r"prefer\w*\s+carriers?|preferred|preferid\w*", re.I)
_SPECIFIC = re.compile(r"specific\s+cases?|casos\s+espec|subject\s+to|only\s+for|solo\s+para|consign", re.I)


@dataclass
class RouteRules:
    restricted: list[str] = field(default_factory=list)
    conditional: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)
    ambiguous: bool = False
    note: str = ""
    raw: str = ""


def parse_snetor_remarks(text) -> RouteRules:
    rr = RouteRules(raw="" if text is None or (isinstance(text, float) and pd.isna(text)) else str(text).strip())
    if not rr.raw:
        return rr
    t = rr.raw
    carriers = find_carriers(t)
    neg = _NEG.search(t)
    if _PREF.search(t):
        seg = t[_PREF.search(t).start():]
        rr.preferred = find_carriers(seg)
    if neg:
        tail = t[neg.end():]
        # "ONE and ZIM - MSC for specific cases": lo que va antes del guion queda prohibido,
        # la parte con "specific cases" queda condicionada (V-03)
        parts = re.split(r"\s[-–—]\s|;|\.\s", tail, maxsplit=1)
        rr.restricted = find_carriers(parts[0])
        if len(parts) > 1:
            if _SPECIFIC.search(parts[1]):
                rr.conditional = [c for c in find_carriers(parts[1]) if c not in rr.restricted]
            elif find_carriers(parts[1]):
                rr.ambiguous = True
        if not rr.restricted:
            rr.ambiguous = True
    elif carriers and not rr.preferred:
        rr.ambiguous = True  # menciona navieras sin una prohibición inequívoca (N-08)
    if rr.ambiguous:
        rr.note = "Restricción ambigua en SNETOR Remarks — revisión humana (N-08)"
    return rr


# ------------------------------------------------------------------ FF Remarks informativos (N-06 / N-11)
_FF_INFO = [
    (re.compile(r"subject\s+to\s+(?:carrier\s+)?confirm\w*|carrier\s+subject\s+to", re.I), "Carrier sujeto a confirmación (N-11)"),
    (re.compile(r"subject\s+to\s+space|space\s+availab\w*|sujeto\s+a\s+espacio", re.I), "Sujeto a disponibilidad de espacio (N-11)"),
    (re.compile(r"weight|peso|overweight|max\.?\s*\d+\s*(?:kg|tons?|mt)", re.I), "Observación de peso en FF Remarks (N-06)"),
    (re.compile(r"prepaid|pre-paid|prepago", re.I), "Condición prepaid en FF Remarks (N-06)"),
    (re.compile(r"triaxle|tri-axle|overweight\s+surcharge", re.I), "Recargo triaxle mencionado — no se suma (A-10)"),
]


def ff_informative_alerts(text) -> list[str]:
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return []
    return [msg for rx, msg in _FF_INFO if rx.search(str(text))]


# ------------------------------------------------------------------ nombre de archivo (A-13 / N-19 / N-20 / N-21)
@dataclass
class FileMeta:
    provider: str = ""
    version: str = ""
    quarter: int | None = None
    year: int | None = None
    carrier_scope: list[str] = field(default_factory=list)
    is_tender: bool = False


_STOP = {"rfq", "usa", "us", "tender", "xlsx", "xls", "xlsm", "copy", "copia", "final", "round", "rd", "nd", "st", "th", "rates", "ofr"}


def parse_filename(name: str, known_providers: list[str] | None = None) -> FileMeta:
    base = re.sub(r"\.(xlsx|xlsm|xls)$", "", name, flags=re.I)
    base = re.sub(r"\(\d+\)", " ", base)  # "(1)" de copias del navegador
    meta = FileMeta(is_tender=bool(re.search(r"tender", base, re.I)))
    mq = re.search(r"Q([1-4])[\s_\-]*(20\d\d)", base, re.I)
    if mq:
        meta.quarter, meta.year = int(mq.group(1)), int(mq.group(2))
    mv = re.search(r"(?<![A-Za-z])V(?:ersion|ersión)?[\s_\-]*(\d+)(?!\d)", base, re.I)
    if mv:
        meta.version = f"V{int(mv.group(1))}"
    meta.carrier_scope = find_carriers(base)
    tokens = [t for t in re.split(r"[\s_\-]+", base) if t]
    known = {k.lower(): k for k in (known_providers or [])}
    for t in tokens:
        if t.lower() in known:
            meta.provider = known[t.lower()]
            break
    if not meta.provider:
        for t in tokens:
            tl = t.lower()
            if tl in _STOP or re.fullmatch(r"q[1-4]|20\d\d|v\d+|\d+(st|nd|rd|th)?", tl):
                continue
            if find_carriers(t):
                continue
            meta.provider = t
            break
    return meta
