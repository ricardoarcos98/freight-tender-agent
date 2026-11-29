"""Control de versiones por proveedor (H-01, H-02, A-04, A-05, N-16 a N-19).

update_type de cada versión posterior a la primera:
  - "Completa": reemplaza todo el conjunto del proveedor (N-17 para navieras ausentes).
  - "Parcial": reemplaza solo las navieras de `carrier_scope` (A-04 / N-16).
Si no se sabe, la app obliga a elegir antes de procesar (N-18 / N-19)."""
from __future__ import annotations

from collections import defaultdict


def _key(r):
    return (r["sku"], r.get("carrier") or "")


def assemble(records: list[dict], drop_latest: bool = False) -> tuple[list[dict], list[dict]]:
    """Conjunto vigente de ofertas.

    Devuelve (vigentes, historico_fuera_de_ranking). Las vigentes pueden traer
    `_omitted_sku=True` (H-02/A-05: visibles sin posición definitiva).
    Con drop_latest=True se excluye la última versión de cada proveedor (estado anterior)."""
    by_prov = defaultdict(lambda: defaultdict(list))
    for r in records:
        by_prov[r["provider"]][int(r["version_num"])].append(r)
    current_all, history_out = [], []
    for prov, versions in by_prov.items():
        vnums = sorted(versions)
        if drop_latest and len(vnums) >= 2:
            vnums = vnums[:-1]  # proveedores con una sola versión quedan iguales en el estado anterior
        current: dict[tuple, list[dict]] = {}
        for i, vn in enumerate(vnums):
            recs = versions[vn]
            new_groups = defaultdict(list)
            for r in recs:
                new_groups[_key(r)].append(dict(r, _omitted_sku=False))
            if i == 0:
                current = dict(new_groups)
                continue
            utype = (recs[0].get("update_type") or "").lower()
            if utype.startswith("parc"):
                scope = {c.strip() for c in str(recs[0].get("carrier_scope") or "").split(",") if c.strip()}
                if not scope:
                    scope = {k[1] for k in new_groups}
                for k in list(current):
                    if k[1] in scope:
                        if k in new_groups or all(r.get("rate") is None for r in current[k]):
                            current.pop(k)
                        else:  # SKU omitido dentro de una naviera que sigue vigente (H-02/A-05)
                            current[k] = [dict(r, _omitted_sku=True) for r in current[k]]
                current.update(new_groups)
            else:  # completa
                new_carriers = {k[1] for k in new_groups}
                kept = {}
                for k, rs in current.items():
                    if k in new_groups or all(r.get("rate") is None for r in rs):
                        continue  # una fila sin tarifa no es un SKU "previamente cotizado" (H-02)
                    if k[1] not in new_carriers:  # N-17: naviera omitida -> histórico, fuera del ranking
                        history_out.extend(dict(r, _carrier_omitted=True) for r in rs)
                    else:  # H-02 / A-05
                        kept[k] = [dict(r, _omitted_sku=True) for r in rs]
                current = dict(new_groups)
                current.update(kept)
        for rs in current.values():
            current_all.extend(rs)
    return current_all, history_out


def latest_versions(records: list[dict]) -> dict:
    out = defaultdict(set)
    for r in records:
        out[r["provider"]].add(int(r["version_num"]))
    return {p: sorted(v) for p, v in out.items()}
