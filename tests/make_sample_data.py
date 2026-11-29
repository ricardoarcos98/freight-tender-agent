"""Genera archivos de prueba SIMULADOS (no son tarifas reales) con la misma estructura del RFQ:
hoja «OFR Rates» con encabezados en la fila 5, más «Rules & Conditions» y «Drayage Rates» que el motor ignora.
Cada SKU ejercita un caso de prueba del manual (T-01 a T-10)."""
import datetime as dt
import sys
from pathlib import Path

import openpyxl

HEAD = ["ID_LEVEL", "MOVE TYPE", "LOADING", "POL", "POD", "DELIVERY", "DESTINATION COUNTRY", "CONT. TYPE",
        "Destination Free Time Required", "Volume (TEUS) Per Quarter", "SNETOR Remarks", "CURRENCY", "BL COST", "AES COST",
        "FREIGHT RATE", "CARRIER", "Origin Free Time", "Destination Free Time", "Transit Time", "FF Remarks",
        "VALIDITY FROM", "VALIDITY TO"]
RESTR = "We can not accept ONE and ZIM - MSC for specific cases"
TENDER = [
    # sku, move, loading, pol, pod, delivery, country, cont, dft_req, teu, remarks
    ("US_001", "PORT TO PORT", "HOUSTON", "HOUSTON", "BUENAVENTURA", "BUENAVENTURA", "COLOMBIA", "40HC", 21, 50, RESTR),
    ("US_002", "PORT TO PORT", "HOUSTON", "HOUSTON", "CARTAGENA", "CARTAGENA", "COLOMBIA", "40HC", 14, 80, "Preferred Carrier: Maersk"),
    ("US_003", "PORT TO DOOR", "HOUSTON", "HOUSTON", "CALLAO", "LIMA", "PERU", "20DV", 14, 30, None),
    ("US_004", "PORT TO DOOR", "SAVANNAH", "SAVANNAH", "CALLAO", "LIMA", "PERU", "40HC", 14, 30, None),
    ("US_005", "PORT TO PORT", "NEW ORLEANS", "NEW ORLEANS", "GUAYAQUIL", "GUAYAQUIL", "ECUADOR", "40HC", 21, None, None),
    ("US_006", "PORT TO PORT", "SAVANNAH", "SAVANNAH", "SAN ANTONIO", "SAN ANTONIO", "CHILE", "40HC", 14, 20, None),
    ("US_007", "PORT TO PORT", "HOUSTON", "HOUSTON", "MANZANILLO", "MANZANILLO", "MEXICO", "40HC", 14, 80, None),
    ("US_008", "PORT TO PORT", "HOUSTON", "HOUSTON", "VERACRUZ", "VERACRUZ", "MEXICO", "40HC", 21, 40, None),
    ("US_009", "PORT TO PORT", "HOUSTON", "HOUSTON", "BUENAVENTURA", "BUENAVENTURA", "COLOMBIA", "20DV", 21, 10, RESTR),
    ("US_010", "PORT TO PORT", "SAVANNAH", "SAVANNAH", "CARTAGENA", "CARTAGENA", "COLOMBIA", "40HC", 14, 60, None),
    ("US_011", "PORT TO PORT", "HOUSTON", "HOUSTON", "SANTOS", "SANTOS", "BRAZIL", "40HC", 14, 25, None),
    ("US_012", "PORT TO PORT", "HOUSTON", "HOUSTON", "BUENOS AIRES", "BUENOS AIRES", "ARGENTINA", "40HC", 14, 70, None),
]
Q_FROM, Q_TO = dt.datetime(2026, 7, 1), dt.datetime(2026, 9, 30)


def _wb(rows_by_sku=None):
    wb = openpyxl.Workbook()
    rc = wb.active
    rc.title = "Rules & Conditions"
    rc["A1"] = "General rules (ignored by the agent)"
    ws = wb.create_sheet("OFR Rates")
    ws["A1"] = "RFQ USA - SIMULATED DATA"
    for j, h in enumerate(HEAD, 1):
        ws.cell(row=5, column=j, value=h)
    r = 6
    t = {x[0]: x for x in TENDER}
    for sku, offer in (rows_by_sku or [(x[0], {}) for x in TENDER]):
        base = list(t.get(sku, (sku, "PORT TO PORT", "X", "X", "X", "X", "X", "40HC", 14, 1, None)))
        rec = dict(zip(HEAD[:11], base))
        rec.update({"CURRENCY": "USD", "BL COST": 50, "AES COST": 35})
        rec.update(offer)
        for j, h in enumerate(HEAD, 1):
            ws.cell(row=r, column=j, value=rec.get(h))
        r += 1
    wb.create_sheet("Drayage Rates")["A1"] = "ignored"
    return wb


def o(rate, carrier, dft, tt=18, ff=None, vf=Q_FROM, vt=Q_TO, **extra):
    d = {"FREIGHT RATE": rate, "CARRIER": carrier, "Destination Free Time": dft, "Origin Free Time": 7,
         "Transit Time": tt, "FF Remarks": ff, "VALIDITY FROM": vf, "VALIDITY TO": vt}
    d.update(extra)
    return d


def make(outdir: Path):
    outdir.mkdir(parents=True, exist_ok=True)
    _wb().save(outdir / "RFQ USA - Q3_2026 (Tender).xlsx")
    tvs1 = [
        ("US_001", o(1000, "MSC", 21)), ("US_001", o(1100, "Maersk", 21)), ("US_001", o(900, "ONE", 21)),
        ("US_002", o(1200, "undefined", 14, ff="Rate valid for MSC, Maersk and CMA")),
        ("US_003", o(1500, "MSC", 14, ff="DTHC USD 150 per container")),
        ("US_004", o(1400, "Maersk", 14)),
        ("US_005", o(950, "undefined", 21, tt=None)),
        ("US_006", o(None, None, None)),
        ("US_007", o(800, "MSC", 14)),
        ("US_008", o(700, "MSC", 21)), ("US_008", o(750, "MSC", 21)),
        ("US_009", o(400, "MSC", 21)),
        ("US_010", o(500, "MSC", 7)),
        ("US_011", o(600, "MSC", 14, POD="CARTAGENA")),
        ("US_012", o(535, "MSC", 14, vt=dt.datetime(2026, 8, 20))),
        ("US_012", o(865, "MSC", 14, vf=dt.datetime(2026, 8, 21))),
    ]
    _wb(tvs1).save(outdir / "RFQ USA - Q3_2026 - TVS.xlsx")
    uc1 = [
        ("US_001", o(1100, "Maersk", 21)),
        ("US_002", o(1150, "Hapag", "14 det + 5 dem")),
        ("US_003", o(1600, "CMA", 14, ff="DTHC included")),
        ("US_005", o(1000, "Zim", 21, vf=None)),
        ("US_007", o(800, "Maersk", 14)),
        ("US_008", o(760, "CMA CGM", 21)), ("US_008", o(760, "CMA CGM", 21)),
    ]
    _wb(uc1).save(outdir / "RFQ - USA - Q3_2026 - UC.xlsx")
    al1 = [("US_002", o(1250, "Maersk", 14, ff="Subject to space availability")), ("US_007", o(820, "Hapag Lloyd", 14))]
    _wb(al1).save(outdir / "RFQ - USA - Q3_2026 - Alianza V1.xlsx")
    ku1 = [("US_001", o(1050, "Maersk", 21)), ("US_099", o(999, "MSC", 21))]
    _wb(ku1).save(outdir / "RFQ - USA - Q3_2026 - Kuehne V1.xlsx")
    tvs2 = [
        ("US_001", o(1000, "MSC", 21)), ("US_001", o(1080, "Maersk", 21)),
        ("US_002", o(1200, "undefined", 14, ff="Rate valid for MSC, Maersk and CMA")),
        ("US_003", o(1500, "MSC", 14, ff="DTHC USD 150 per container")),
        ("US_005", o(950, "undefined", 21, tt=None)),
        ("US_007", o(800, "MSC", 10)),
        ("US_008", o(700, "MSC", 21)),
        ("US_009", o(400, "MSC", 21)),
        ("US_010", o(500, "MSC", 21)),
        ("US_011", o(600, "MSC", 14, POD="CARTAGENA")),
        ("US_012", o(865, "MSC", 14)),
    ]
    _wb(tvs2).save(outdir / "RFQ USA_Q3_2026_TVS_3rd Round.xlsx")
    return outdir


if __name__ == "__main__":
    print(make(Path(sys.argv[1] if len(sys.argv) > 1 else "sample_data")))
