"""Pruebas sobre datos SIMULADOS que ejercitan los casos T-01 a T-10 del Manual v2.3."""
import datetime as dt
import io
from pathlib import Path

import openpyxl
import pytest

from ft_engine.engine import Settings
from ft_engine.outputs import changes_to_excel, dashboard_html, to_excel, top50
from ft_engine.parsers import parse_days, parse_dthc, parse_filename, parse_snetor_remarks
from ft_engine.pipeline import OfferFile, run
from tests.make_sample_data import make

D = Path(__file__).parent / "_data"


@pytest.fixture(scope="module")
def res():
    make(D)
    files = [("RFQ USA - Q3_2026 - TVS.xlsx", "TVS", 1, ""), ("RFQ - USA - Q3_2026 - UC.xlsx", "UC", 1, ""),
             ("RFQ - USA - Q3_2026 - Alianza V1.xlsx", "Alianza", 1, ""), ("RFQ - USA - Q3_2026 - Kuehne V1.xlsx", "Kuehne", 1, ""),
             ("RFQ USA_Q3_2026_TVS_3rd Round.xlsx", "TVS", 2, "Completa")]
    of = [OfferFile(n, (D / n).read_bytes(), p, v, u) for n, p, v, u in files]
    s = Settings(period_start=dt.date(2026, 7, 1), period_end=dt.date(2026, 9, 30))
    return run(((D / "RFQ USA - Q3_2026 (Tender).xlsx").read_bytes(), "RFQ USA - Q3_2026 (Tender).xlsx"), of, s)


def offer(res, sku, prov, car):
    o = res.offers
    r = o[(o.sku == sku) & (o.provider == prov) & (o.carrier == car)]
    assert len(r) >= 1, (sku, prov, car)
    return r.iloc[0]


def sku(res, s):
    return res.skus.set_index("sku").loc[s]


# ---------------------------------------------------------------- parsers
def test_parsers():
    assert parse_days("14 det + 5 dem").days == 19
    assert parse_days(None).days is None
    assert parse_dthc("DTHC USD 150 per container").amount == 150
    assert parse_dthc("Destination THC: 150 USD").amount == 150
    assert parse_dthc("DTHC included").status == "included"
    assert parse_dthc("Subject to space").status == "missing"
    rr = parse_snetor_remarks("We can not accept ONE and ZIM - MSC for specific cases")
    assert rr.restricted == ["ONE", "ZIM"] and rr.conditional == ["MSC"]
    assert parse_snetor_remarks("Preferred carriers: Maersk & CMA").preferred == ["Maersk", "CMA-CGM"]
    m = parse_filename("RFQ USA_Q3_2026_TVS_3rd Round (1).xlsx", ["TVS", "UC", "Alianza"])
    assert m.provider == "TVS" and m.version == "" and (m.quarter, m.year) == (3, 2026)  # N-19: ronda ≠ versión
    m = parse_filename("RFQ - USA - Q4_2027_TVS_MSC_V2.xlsx", ["TVS"])
    assert m.version == "V2" and m.carrier_scope == ["MSC"] and m.quarter == 4  # A-04 / N-20 / N-21


# ---------------------------------------------------------------- reglas
def test_T01_restrictions_and_conditional(res):
    assert sku(res, "US_001")["winner"] == "Kuehne"                     # menor válida no condicionada
    assert offer(res, "US_001", "TVS", "MSC")["elig_code"] == "conditional"
    assert offer(res, "US_001", "TVS", "MSC")["position"] == 1          # O-06 líder condicionado
    assert offer(res, "US_001", "TVS", "Maersk")["diff_display"] == "+30"  # A-06


def test_T02_multi_carrier_from_remarks(res):
    rows = res.offers[(res.offers.sku == "US_002") & (res.offers.provider == "TVS")]
    assert set(rows.carrier) == {"MSC", "Maersk", "CMA-CGM"} and set(rows.position) == {2}


def test_T03_undefined_carrier_stays_ranked(res):
    r = offer(res, "US_005", "TVS", "No hay Carrier informado")
    assert r["position"] == 1 and "No hay Carrier informado" in r["alerts"] and r["tt"] == "No TT"


def test_T04_dthc(res):
    assert offer(res, "US_003", "TVS", "MSC")["comparable_cost"] == 1650
    assert offer(res, "US_003", "UC", "CMA-CGM")["comparable_cost"] == 1600
    assert sku(res, "US_003")["winner"] == "UC"
    assert offer(res, "US_004", "TVS", "Maersk")["elig_code"] == "no_position"


def test_T05_dft_below_min_after_update(res):
    assert offer(res, "US_007", "TVS", "MSC")["elig_code"] == "excluded"
    assert ((res.change_alerts.sku == "US_007") & (res.change_alerts.tipo == "Crítica")).any()


def test_T06_omitted_sku_and_carrier(res):
    assert "SKU omitido" in offer(res, "US_004", "TVS", "Maersk")["alerts"]
    assert offer(res, "US_001", "TVS", "ONE")["elig_code"] == "historic"   # N-17


def test_T07_ties(res):
    pos = res.offers[(res.offers.sku == "US_007") & res.offers.position.notna()]
    assert list(pos.position) == [1, 2]
    assert sku(res, "US_001")["n_offers"] >= 4


def test_T08_duplicates(res):
    uc = res.offers[(res.offers.sku == "US_008") & (res.offers.provider == "UC")]
    assert len(uc) == 1 and "I-04" in uc.iloc[0]["alerts"]


def test_T09_master_data_and_unknown_sku(res):
    assert offer(res, "US_011", "TVS", "MSC")["elig_code"] == "no_position"
    assert offer(res, "US_099", "Kuehne", "MSC")["elig_code"] == "not_in_tender"


def test_no_quote_and_all_conditional(res):
    assert sku(res, "US_006")["color"] == "grey"
    assert sku(res, "US_009")["color"] == "red" and "N-12" in sku(res, "US_009")["status"]
    assert offer(res, "US_005", "UC", "ZIM")["elig_code"] == "excluded"      # N-04


def test_N35_versions(res):
    c = res.changes[(res.changes.sku == "US_012")]
    assert sorted(c.variacion_usd.tolist()) == [0, 330] and set(c.regla) == {"N-35"}


def test_outputs(res):
    x = to_excel(res)
    wb = openpyxl.load_workbook(io.BytesIO(x))
    for s in ["Main Agents Comparison", "Other Agents Comparison", "Route Requirements", "Tender Summary"]:
        assert s in wb.sheetnames
    assert "Historial Ofertas" in wb.sheetnames
    assert len(top50(res)) == 12 and top50(res).iloc[-1]["sku"] == "US_005"   # sin volumen al final (N-23)
    assert "<table>" in dashboard_html(res)
    assert changes_to_excel(res)[:2] == b"PK"


def test_reload_previous_comparativo(res):
    """Requerimiento 6: cargar el comparativo previo + archivo nuevo reproduce el mismo estado."""
    prev = to_excel(res)
    s = res.settings
    r2 = run(((D / "RFQ USA - Q3_2026 (Tender).xlsx").read_bytes(), "t.xlsx"), [], s, previous_state=prev)
    assert r2.skus.set_index("sku")["best_valid_cost"].fillna(-1).equals(res.skus.set_index("sku")["best_valid_cost"].fillna(-1))
