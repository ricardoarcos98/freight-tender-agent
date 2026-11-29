"""Capa de IA: Gemini (API gratuita de Google AI Studio) o un webhook de n8n que usa Gemini.

La IA solo EXPLICA y RESPONDE sobre los resultados que calculó el motor determinístico.
No recalcula ranking, no inventa datos y no adjudica (G-02, sección 18 del manual)."""
from __future__ import annotations

import json

import pandas as pd
import requests

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-flash-latest"

SYSTEM_PROMPT = """Eres el Freight Tender AI Agent del Equipo 4 (Abastecimiento Estratégico). Respondes en español, claro y breve.
Analizas ofertas de fletes marítimos desde EE. UU. usando EXCLUSIVAMENTE el CONTEXTO JSON que te entrega el motor de reglas.

Reglas que debes respetar (Manual Maestro v2.3):
- NUNCA apruebas, adjudicas ni cambias una adjudicación: recomiendas y alertas; la decisión es humana (G-02, X-03).
- El ranking es por menor costo comparable entre ofertas válidas. Puerto-puerto: Freight Rate. Puerto-puerta: Freight Rate + DTHC adicional por contenedor (C-02). BL, AES y tiempo de tránsito son informativos (G-05, G-06). La ponderación 50/30/10/10 NO se usa (X-01).
- Días libres en destino bajo el mínimo y navieras restringidas por SNETOR excluyen la oferta del ranking válido (V-01, V-02). MSC en rutas "for specific cases" es condicionada: requiere validación humana del consignatario (V-03, A-02).
- "No hay Carrier informado" sigue en el ranking con aviso amarillo (R-05, A-12). Sin tarifa = "Sin cotización", nunca USD 0 (A-11).
- La diferencia USD se calcula contra la mejor tarifa válida NO condicionada; si no existe: "Sin referencia" (A-06, N-13).
- El reparto de volumen 35/30/25/10 es tarea humana (G-04).
- No inventes navieras, tarifas, DTHC, fechas ni tiempos de tránsito. Si el contexto no tiene el dato, dilo y sugiere qué validar.
- Cita el SKU y la regla (ID) cuando expliques un resultado. Usa tablas cortas en markdown cuando compares opciones.
"""


def build_context(res, max_skus: int = 400, max_alerts: int = 150) -> str:
    """Resumen compacto en JSON para el modelo (cabe holgado en la ventana de Gemini)."""
    s, o = res.skus, res.offers
    skus = []
    for _, r in s.sort_values("order").head(max_skus).iterrows():
        alts = o[(o.sku == r["sku"]) & (o.elig_code != "historic")].head(8)
        skus.append({
            "sku": r["sku"], "ruta": f"{r['pol']}→{r['pod']} ({r['delivery']})", "mov": r["move_type"], "cont": r["cont_type"],
            "dft_min": r["dft_required"], "teu": r["volume_teu"], "restringidas": r["restricted"], "condicionadas": r["conditional"],
            "estado": r["status"], "mejor_valida": r["best_valid_cost"], "ganador": r["winner"], "naviera_ganadora": r["winner_carrier"],
            "alternativas": [{
                "pos": None if pd.isna(a["position"]) else int(a["position"]), "agente": a["provider"], "v": a["version"],
                "naviera": a["carrier"], "flete": a["rate"], "costo_comp": a["comparable_cost"], "dif": a["diff_display"],
                "dft": a["dft"], "tt": a["tt"], "estado": a["eligibility"],
                "alertas": (a["alerts"] or "")[:300]} for _, a in alts.iterrows()],
        })
    n = len(s)
    summary = {
        "rutas": n, "cotizadas": int((s.n_offers > 0).sum()), "con_recomendacion": int((s.color == "green").sum()),
        "rojas": int((s.color == "red").sum()), "pendientes_validacion": int((s.color == "yellow").sum()),
        "sin_cotizacion": int((s.color == "grey").sum()), "agentes_principales": res.settings.main_agents,
        "periodo": [str(res.settings.period_start), str(res.settings.period_end)],
    }
    ch = res.changes.head(150).to_dict("records") if not res.changes.empty else []
    al = pd.concat([res.change_alerts, res.alerts]).head(max_alerts).to_dict("records")
    ctx = {"resumen": summary, "skus": skus, "cambios_entre_versiones": ch, "alertas": al}
    return json.dumps(ctx, ensure_ascii=False, default=str)


def ask_gemini(api_key: str, question: str, context: str, history: list[dict] | None = None,
               model: str = DEFAULT_MODEL, timeout: int = 90) -> str:
    contents = []
    for m in (history or [])[-8:]:
        contents.append({"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]})
    contents.append({"role": "user", "parts": [{"text": f"CONTEXTO (JSON del motor):\n{context}\n\nPREGUNTA: {question}"}]})
    body = {"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]}, "contents": contents,
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 4096}}
    r = requests.post(GEMINI_URL.format(model=model), params={"key": api_key}, json=body, timeout=timeout)
    if r.status_code == 429:
        raise RuntimeError("Límite gratuito de Gemini alcanzado (429). Espera un minuto o cambia de modelo.")
    if r.status_code >= 400:
        raise RuntimeError(f"Gemini respondió {r.status_code}: {r.text[:400]}")
    data = r.json()
    try:
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        return f"Gemini no devolvió texto (motivo: {data.get('promptFeedback') or data.get('candidates', [{}])[0].get('finishReason')})."


def list_gemini_models(api_key: str) -> list[str]:
    r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": api_key, "pageSize": 200}, timeout=30)
    r.raise_for_status()
    return sorted(m["name"].split("/")[-1] for m in r.json().get("models", [])
                  if "generateContent" in m.get("supportedGenerationMethods", []) and "gemini" in m["name"])


def ask_n8n(webhook_url: str, question: str, context: str, session_id: str, timeout: int = 120) -> str:
    r = requests.post(webhook_url, json={"question": question, "context": context, "sessionId": session_id}, timeout=timeout)
    if r.status_code >= 400:
        raise RuntimeError(f"n8n respondió {r.status_code}: {r.text[:400]}")
    try:
        data = r.json()
    except ValueError:
        return r.text
    if isinstance(data, list) and data:
        data = data[0]
    return data.get("answer") or data.get("output") or json.dumps(data, ensure_ascii=False)
