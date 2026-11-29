"""Freight Tender AI Agent — app Streamlit.

Motor de reglas determinístico (Manual Maestro v2.3) + agente conversacional con Gemini
(directo o a través de un webhook de n8n). Ejecutar:  streamlit run app.py
"""
from __future__ import annotations

import datetime as dt
import os
import uuid

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from ft_engine.ai import DEFAULT_MODEL, ask_gemini, ask_n8n, build_context, list_gemini_models, replace_names
from ft_engine.config import MSG, OFFER_REQUIRED
from ft_engine.engine import Settings
from ft_engine.loader import read_state, read_workbook
from ft_engine.outputs import (DISCLAIMER, changes_to_excel, dashboard_html, detail_sheet, exercise_conclusion,
                               main_sheet, other_sheet, to_excel, top50)
from ft_engine.parsers import parse_filename, quarter_bounds
from ft_engine.pipeline import OfferFile, run

st.set_page_config(page_title="Freight Tender AI Agent", page_icon="🚢", layout="wide")

CSS = {"green": "#C6EFCE", "yellow": "#FFEB9C", "red": "#FFC7CE", "grey": "#E7E6E6", "orange": "#F8CBAD", "white": "#FFFFFF", "blue": "#DDEBF7"}
KEY_LABELS = {"sku": "SKU / ID_LEVEL", "rate": "Freight Rate", "carrier": "Carrier", "dft": "Destination Free Time",
              "valid_from": "Validity From", "valid_to": "Validity To", "ff_remarks": "FF Remarks", "tt": "Transit Time"}


def secret(name, default=""):
    try:
        return st.secrets.get(name, os.getenv(name, default))
    except StreamlitSecretNotFoundError:
        return os.getenv(name, default)


# ------------------------------------------------------------------ acceso opcional con contraseña
pwd = secret("APP_PASSWORD")
if pwd and not st.session_state.get("auth_ok"):
    st.title("🚢 Freight Tender AI Agent")
    p = st.text_input("Contraseña de acceso", type="password")
    if p:
        if p == pwd:
            st.session_state.auth_ok = True
            st.rerun()
        else:
            st.error("Contraseña incorrecta")
    st.stop()

ss = st.session_state
ss.setdefault("session_id", str(uuid.uuid4()))
ss.setdefault("chat", [])
ss.setdefault("result", None)
ss.setdefault("overrides", {})

# ------------------------------------------------------------------ barra lateral
with st.sidebar:
    st.header("⚙️ Configuración")
    main_agents = [x.strip() for x in st.text_input("Agentes principales", "TVS, Alianza, UC",
                                                     help="El resto se trata como spot / otros agentes. No son constantes del agente (N-02).").split(",") if x.strip()]
    st.subheader("Trimestre del tender")
    qcol1, qcol2 = st.columns(2)
    q = qcol1.selectbox("Trimestre", [1, 2, 3, 4], index=2, key="q")
    y = qcol2.number_input("Año", 2024, 2035, dt.date.today().year, key="y")
    period = quarter_bounds(int(q), int(y))
    st.caption(f"Vigencia exigida: {period[0]:%d/%m/%Y} – {period[1]:%d/%m/%Y} (N-05)")
    threshold = st.number_input("Aviso diferencia entre navieras (USD)", 0, 5000, 200, step=50, help="A-08: solo aviso")

    st.divider()
    st.subheader("🤖 Agente IA")
    backend = st.radio("Motor de respuesta", ["Gemini directo", "n8n (webhook)"], horizontal=False)
    api_key = secret("GEMINI_API_KEY") or st.text_input("Gemini API key", type="password",
                                                        help="Gratis en https://aistudio.google.com/apikey")
    model = st.text_input("Modelo Gemini", secret("GEMINI_MODEL", DEFAULT_MODEL),
                          help="Si Gemini responde con un error 503, la app reintenta una vez automáticamente.")
    if api_key and st.button("Probar Gemini / ver modelos"):
        try:
            ms = list_gemini_models(api_key)
            st.success(f"Conectado. {len(ms)} modelos disponibles.")
            st.caption(", ".join(ms[:25]))
        except Exception as e:
            st.error(f"No conecta: {e}")
    n8n_url = secret("N8N_WEBHOOK_URL") or (st.text_input("URL del webhook n8n") if backend.startswith("n8n") else "")
    anonymize = st.checkbox("Anonimizar proveedores al enviar a la IA", value=True,
                            help="El plan gratuito de Gemini puede usar los datos para mejorar productos de Google. Ver N-26.")
    st.divider()
    st.caption(DISCLAIMER)

st.title("🚢 Freight Tender AI Agent")
st.caption("Recepción, estandarización, comparación y seguimiento de ofertas de flete marítimo · Manual Maestro de Reglas v2.3")

tab_load, tab_cmp, tab_dash, tab_chg, tab_ai, tab_dl = st.tabs(
    ["1 · Cargar archivos", "2 · Comparativo por SKU", "3 · Dashboard Top 50", "4 · Cambios y alertas", "5 · Agente IA (Gemini)", "6 · Descargas"])


def _sheets(data: bytes, name: str):
    sheets, notes = read_workbook(data, name)
    return [(s.sheet, s.mapping, s.unmapped, list(s.df.columns)) for s in sheets], notes


# ------------------------------------------------------------------ 1. carga
with tab_load:
    c1, c2 = st.columns([1, 1])
    tender_up = c1.file_uploader("Tender del ciclo (RFQ …Tender.xlsx) — fuente maestra de SKU (N-01)", type=["xlsx", "xlsm", "xls"])
    prev_up = c2.file_uploader("Comparativo previo generado por el agente (opcional, requerimiento 6)", type=["xlsx"])
    offer_ups = st.file_uploader("Cotizaciones de los agentes de carga (puedes subir varias a la vez)", type=["xlsx", "xlsm", "xls"],
                                 accept_multiple_files=True)

    prev_versions = {}
    invalid_previous = False
    if prev_up:
        try:
            stt = read_state(prev_up.getvalue())
            if stt is None:
                raise ValueError("Falta la hoja «Historial Ofertas».")
            g = stt.groupby("provider")["version_num"].apply(lambda s: sorted({int(float(x)) for x in s}))
        except Exception as e:
            invalid_previous = True
            st.error(f"No se pudo leer el comparativo previo «{prev_up.name}». {e}")
        else:
            prev_versions = g.to_dict()
            st.info("Historial previo: " + " · ".join(f"{p}: V{', V'.join(map(str, v))}" for p, v in prev_versions.items()))

    meta_df = None
    invalid_offers = False
    if offer_ups:
        known = main_agents + list(prev_versions)
        rows = []
        for f in offer_ups:
            m = parse_filename(f.name, known)
            vnum = int(m.version[1:]) if m.version else None
            rows.append({"Archivo": f.name, "Proveedor": m.provider, "Versión": vnum,
                         "Tipo de actualización": "", "Navieras (si es parcial)": ", ".join(m.carrier_scope)})
        st.markdown("**Identificación de archivos** — revisa proveedor y versión. Si el nombre no trae la versión, "
                    "complétala tú: el agente no la asume por el orden de carga (N-19). Para V2 o posteriores indica si la "
                    "actualización es *Completa* o *Parcial* por naviera (N-16 a N-18).")
        meta_df = st.data_editor(
            pd.DataFrame(rows), hide_index=True, width="stretch", key="meta_editor",
            column_config={
                "Archivo": st.column_config.TextColumn(disabled=True),
                "Versión": st.column_config.NumberColumn(min_value=1, step=1, help="1 = primera versión"),
                "Tipo de actualización": st.column_config.SelectboxColumn(options=["", "Completa", "Parcial"]),
            })

        # ---- verificación de columnas (N-03)
        with st.expander("🔎 Estructura detectada en cada archivo (N-03)", expanded=False):
            for f in offer_ups:
                try:
                    info, notes = _sheets(f.getvalue(), f.name)
                except Exception as e:
                    invalid_offers = True
                    st.error(f"No se pudo leer la cotización «{f.name}». {e}")
                    continue
                for n in notes:
                    st.caption(n)
                for sheet, mapping, unmapped, cols in info:
                    missing = [k for k in OFFER_REQUIRED + ["valid_from", "valid_to"] if k not in mapping]
                    st.write(f"**{f.name}** · hoja «{sheet}» · {len(mapping)} columnas reconocidas"
                             + (f" · ⚠️ faltan: {', '.join(KEY_LABELS.get(k, k) for k in missing)}" if missing else " · ✅"))
                    if missing:
                        opts = ["(no existe)"] + [c for c in cols if c != "_row"]
                        ov = ss.overrides.setdefault(f.name, {})
                        mc = st.columns(min(len(missing), 4))
                        for i, k in enumerate(missing):
                            sel = mc[i % len(mc)].selectbox(f"{KEY_LABELS.get(k, k)} →", opts, key=f"map_{f.name}_{sheet}_{k}")
                            if sel != "(no existe)":
                                ov[k] = sel
                            else:
                                ov.pop(k, None)

    problems = []
    if meta_df is not None:
        for _, r in meta_df.iterrows():
            if pd.isna(r["Proveedor"]) or not str(r["Proveedor"]).strip():
                problems.append(f"«{r['Archivo']}»: falta el proveedor.")
            if pd.isna(r["Versión"]):
                problems.append(f"«{r['Archivo']}»: falta la versión (N-19).")
        tmp = meta_df.dropna(subset=["Versión"])
        for prov, g in tmp.groupby("Proveedor"):
            first = min(list(g["Versión"].astype(int)) + prev_versions.get(prov, [10 ** 6]))
            for _, r in g.iterrows():
                if int(r["Versión"]) > first and (pd.isna(r["Tipo de actualización"]) or not r["Tipo de actualización"]):
                    problems.append(f"«{r['Archivo']}» es V{int(r['Versión'])} de {prov}: indica si la actualización es Completa o Parcial (N-18).")
            if g["Versión"].astype(int).duplicated().any():
                problems.append(f"{prov}: hay dos archivos con la misma versión.")
    for p in problems:
        st.warning(p)

    go = st.button("▶️ Procesar tender", type="primary", disabled=(
        not tender_up or not (offer_ups or prev_up) or invalid_previous or invalid_offers or bool(problems)
    ))
    if go:
        files = []
        for f in offer_ups or []:
            r = meta_df[meta_df["Archivo"] == f.name].iloc[0]
            scope_txt = r["Navieras (si es parcial)"]
            scope = [] if pd.isna(scope_txt) else [c.strip() for c in str(scope_txt).split(",") if c.strip()]
            utype = r["Tipo de actualización"]
            files.append(OfferFile(f.name, f.getvalue(), str(r["Proveedor"]).strip(), int(r["Versión"]),
                                   "" if pd.isna(utype) else str(utype), scope))
        settings = Settings(main_agents=main_agents, period_start=period[0], period_end=period[1], carrier_diff_threshold=float(threshold))
        with st.spinner("Estandarizando, validando y comparando…"):
            try:
                ss.result = run((tender_up.getvalue(), tender_up.name), files, settings,
                                previous_state=prev_up.getvalue() if prev_up else None, column_overrides=ss.overrides)
                ss.tender_name = tender_up.name
                ss.chat = []
                ss.pop("ctx", None)
            except Exception as e:
                st.exception(e)
    res = ss.result
    if res is not None:
        with st.expander("Bitácora de lectura", expanded=False):
            for n in res.notes:
                st.caption("• " + n)
        s = res.skus
        k = st.columns(6)
        k[0].metric("Rutas del tender", len(s))
        k[1].metric("Cotizadas", int((s.n_offers > 0).sum()))
        k[2].metric("🟢 Con recomendación", int((s.color == "green").sum()))
        k[3].metric("🟡 Pendientes de validación", int((s.color == "yellow").sum()))
        k[4].metric("🔴 Sin ofertas válidas", int((s.color == "red").sum()))
        k[5].metric("⚪ Sin cotización", int((s.color == "grey").sum()))
        st.success("Listo. Revisa las pestañas 2 a 6. Recuerda: el agente recomienda; la adjudicación es tuya (G-02).")


def _color_rows(df, colors):
    css = colors.map(lambda c: f"background-color: {CSS.get(c, '#fff')}")
    return df.style.apply(lambda r: [css.loc[r.name]] * len(r), axis=1)


# ------------------------------------------------------------------ 2. comparativo
with tab_cmp:
    res = ss.result
    if res is None:
        st.info("Procesa un tender en la pestaña 1.")
    else:
        view = st.radio("Vista", ["Main Agents Comparison", "Other Agents Comparison", "Todas las alternativas por SKU"], horizontal=True)
        if view == "Main Agents Comparison":
            m = main_sheet(res)
            fsel = st.multiselect("Filtrar estado", sorted(m["Estado"].unique()))
            mv = m[m["Estado"].isin(fsel)] if fsel else m
            st.dataframe(_color_rows(mv.drop(columns="_color"), mv["_color"]), width="stretch", height=560, hide_index=True)
        elif view == "Other Agents Comparison":
            o = other_sheet(res)
            if o.empty:
                st.info("Ningún otro agente presentó alternativas válidas.")
            else:
                st.dataframe(_color_rows(o.drop(columns="_color"), o["_color"]), width="stretch", hide_index=True)
        else:
            s = res.skus.sort_values("order")
            pick = st.selectbox("SKU", s["sku"], format_func=lambda x: f"{x} · {s.set_index('sku').loc[x, 'pol']} → {s.set_index('sku').loc[x, 'pod']} · {s.set_index('sku').loc[x, 'status']}")
            r = s.set_index("sku").loc[pick]
            st.markdown(f"**{pick}** · {r['move_type']} · {r['cont_type']} · {r['pol']} → {r['pod']} · Delivery: {r['delivery']} · "
                        f"Días libres mínimos: **{r['dft_required']:g}**" if pd.notna(r["dft_required"]) else f"**{pick}**")
            if r["snetor_remarks"]:
                st.caption(f"SNETOR Remarks: {r['snetor_remarks']}")
            st.markdown(f"Estado del SKU: :{'green' if r['color'] == 'green' else 'red' if r['color'] == 'red' else 'orange' if r['color'] == 'yellow' else 'gray'}[{r['status']}]")
            d = detail_sheet(res)
            d = d[d["SKU"] == pick]
            st.dataframe(_color_rows(d.drop(columns="_color"), d["_color"]), width="stretch", hide_index=True)
        # entrada adicional para SKU fuera del tender (I-03)
        extra = res.offers[res.offers.elig_code == "not_in_tender"]
        if not extra.empty:
            with st.expander(f"⚠️ {len(extra)} oferta(s) con SKU no encontrado en el tender (I-03)"):
                st.dataframe(extra[["sku", "provider", "version", "carrier", "rate", "file", "row"]], hide_index=True)

# ------------------------------------------------------------------ 3. dashboard
with tab_dash:
    res = ss.result
    if res is None:
        st.info("Procesa un tender en la pestaña 1.")
    else:
        page = dashboard_html(res)
        try:
            st.iframe(page, height=1400)  # Streamlit reciente
        except Exception:
            import streamlit.components.v1 as components  # versiones anteriores
            components.html(page, height=1400, scrolling=True)

# ------------------------------------------------------------------ 4. cambios
with tab_chg:
    res = ss.result
    if res is None:
        st.info("Procesa un tender en la pestaña 1.")
    else:
        if res.changes.empty:
            st.info("Solo hay una versión por proveedor: aún no hay cambios que comparar. Sube una V2 (o el comparativo previo + la nueva versión).")
        else:
            ch = res.changes
            colors = ch["resultado"].map({MSG["IMPROVED"]: "green", MSG["INCREASED"]: "red", MSG["UNCHANGED"]: "grey"}).fillna("yellow")
            c = st.columns(4)
            c[0].metric("Mejoras", int((ch.resultado == MSG["IMPROVED"]).sum()))
            c[1].metric("Incrementos", int((ch.resultado == MSG["INCREASED"]).sum()))
            c[2].metric("Sin cambios", int((ch.resultado == MSG["UNCHANGED"]).sum()))
            c[3].metric("Omitidos / revisión", int((~ch.resultado.isin([MSG["IMPROVED"], MSG["INCREASED"], MSG["UNCHANGED"]])).sum()))
            st.dataframe(_color_rows(ch, colors), width="stretch", hide_index=True, height=380)
        st.subheader("Alertas")
        al = pd.concat([res.change_alerts, res.alerts], ignore_index=True)
        tipos = st.multiselect("Tipo", ["Crítica", "Oportunidad", "Revisión", "Informativa", "Seguimiento"], default=["Crítica", "Oportunidad", "Revisión"])
        st.dataframe(al[al["tipo"].isin(tipos)], width="stretch", hide_index=True, height=420)

# ------------------------------------------------------------------ 5. agente IA
with tab_ai:
    res = ss.result
    if res is None:
        st.info("Procesa un tender en la pestaña 1 para que el agente tenga contexto.")
    else:
        if "ctx" not in ss or ss.get("ctx_anon") != anonymize:
            alias = {}
            if anonymize:
                providers = set(res.offers["provider"]).union(res.settings.main_agents)
                alias = {provider: f"Agente_{i}" for i, provider in enumerate(sorted(providers), start=1)}
            ss.ctx, ss.alias, ss.ctx_anon = build_context(res, aliases=alias), alias, anonymize
        st.caption(f"Contexto enviado: ~{len(ss.ctx) // 4:,} tokens · motor: {backend}"
                   + (" · proveedores anonimizados: " + ", ".join(f"{v}={k}" for k, v in ss.alias.items()) if ss.alias else ""))
        quick = st.columns(4)
        prompts = ["Resume el estado del tender en 5 viñetas", "¿Qué rutas requieren gestión con proveedores y por qué?",
                   "¿Dónde la tarifa más baja no es la mejor válida?", "¿Qué cambió en la última versión y qué alertas son críticas?"]
        clicked = None
        for i, ptxt in enumerate(prompts):
            if quick[i].button(ptxt, width="stretch"):
                clicked = ptxt
        for m in ss.chat:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
        q_in = st.chat_input("Pregunta sobre el tender (ej.: ¿Por qué US_001 no tiene ganador MSC?)")
        question = q_in or clicked
        if question:
            ss.chat.append({"role": "user", "content": question})
            with st.chat_message("user"):
                st.markdown(question)
            with st.chat_message("assistant"):
                with st.spinner("Pensando…"):
                    try:
                        q_send = replace_names(question, ss.alias)
                        if backend.startswith("n8n"):
                            if not n8n_url:
                                raise RuntimeError("Configura la URL del webhook de n8n en la barra lateral.")
                            ans = ask_n8n(n8n_url, q_send, ss.ctx, ss.session_id)
                        else:
                            if not api_key:
                                raise RuntimeError("Falta la Gemini API key (barra lateral o secrets).")
                            exchanges = zip(ss.chat[:-1:2], ss.chat[1::2])
                            history = [{**message, "content": replace_names(message["content"], ss.alias)}
                                       for user_message, reply in exchanges
                                       if not reply.get("failed", reply["content"].startswith("⚠️ "))
                                       for message in (user_message, reply)]
                            ans = ask_gemini(api_key, q_send, ss.ctx, history, model=model)
                        ans = replace_names(ans, {alias: name for name, alias in ss.alias.items()})
                    except Exception as e:
                        ans = f"⚠️ {e}"
                        failed = True
                    else:
                        failed = False
                st.markdown(ans)
            ss.chat.append({"role": "assistant", "content": ans, "failed": failed})
        if ss.chat and st.button("Limpiar conversación"):
            ss.chat = []
            st.rerun()

# ------------------------------------------------------------------ 6. descargas
with tab_dl:
    res = ss.result
    if res is None:
        st.info("Procesa un tender en la pestaña 1.")
    else:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        st.subheader("Conclusión del ejercicio")
        st.caption(f"Vigencia evaluada: {res.settings.period_start:%d/%m/%Y} – {res.settings.period_end:%d/%m/%Y}")
        for label, text in exercise_conclusion(res).items():
            st.markdown(f"**{label}**  \n{text}")
        st.markdown("Tres entregables independientes (N-24). El Excel incluye **todas** las rutas y la hoja «Historial Ofertas», "
                    "que permite cargarlo después como *comparativo previo* junto con nuevas versiones.")
        c = st.columns(3)
        c[0].download_button("📊 Excel comparativo (4 hojas + anexos)", to_excel(res), f"Freight_Tender_Comparativo_{stamp}.xlsx",
                             mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
        c[1].download_button("📈 Dashboard Top 50 (HTML)", dashboard_html(res).encode("utf-8"), f"Freight_Tender_Dashboard_{stamp}.html",
                             mime="text/html", width="stretch")
        c[2].download_button("🔁 Reporte de cambios", changes_to_excel(res), f"Freight_Tender_Cambios_{stamp}.xlsx",
                             mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
        st.caption(f"Top 50 por TEU: {len(top50(res))} rutas en el dashboard.")
