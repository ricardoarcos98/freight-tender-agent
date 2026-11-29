# 🚢 Freight Tender AI Agent

Agente para recibir, estandarizar, comparar y dar seguimiento a las ofertas de flete marítimo de un tender trimestral (Houston, New Orleans y Savannah). Aplica el **Manual Maestro de Reglas de Negocio v2.3** (Equipo 4, Abastecimiento Estratégico).

> La IA **compara, clasifica, recomienda y alerta**. **No aprueba ni adjudica**: la decisión comercial es del usuario (G-02).

## Arquitectura

```mermaid
flowchart LR
    U[Usuario / profesor<br/>navegador] --> S[App Streamlit<br/>Streamlit Community Cloud]
    GH[(GitHub repo)] -- despliegue automático --> S
    S --> E[Motor de reglas Python<br/>ft_engine · determinístico]
    E --> X[Excel 4 hojas + anexos]
    E --> D[Dashboard Top 50 HTML]
    E --> C[Reporte de cambios]
    S -- pregunta + contexto JSON --> G[Gemini API<br/>plan gratuito]
    S -. opcional .-> N[n8n: Webhook → AI Agent<br/>+ Gemini + memoria] --> G
```

- **El ranking lo calcula Python**, no la IA. Así se cumplen las reglas sin que el modelo pueda inventar navieras, tarifas, DTHC ni fechas (sección 18 del manual).
- **Gemini** responde preguntas sobre los resultados: por qué ganó una oferta, qué rutas requieren gestión, qué cambió entre versiones. Recibe un JSON compacto que arma el motor.
- **n8n** es un canal alternativo para el chat. El flujo `n8n/freight_tender_agente_gemini.json` usa Webhook, AI Agent, Google Gemini Chat Model y memoria. En la app se elige con *Motor de respuesta: n8n (webhook)*.

## Qué hace el motor (`ft_engine/`)

| Etapa | Reglas |
|---|---|
| Lectura flexible: encuentra la hoja operativa y la fila de encabezados aunque se muevan o renombren columnas. Ignora *Rules & Conditions* y *Drayage Rates*. | B-02, N-03, N-07 |
| Proveedor y versión desde el nombre del archivo, con confirmación del usuario. Las rondas ("3rd Round") no se convierten en versiones. | A-13, N-19, N-21 |
| Una fila por naviera; navieras tomadas de FF Remarks; "No hay Carrier informado" queda en el ranking. Homologa Hapag/CMA/Zim. | R-02, R-03, R-05, A-12, N-34 |
| Filtros obligatorios: días libres en destino (incluye "14 det + 5 dem"), navieras prohibidas por SNETOR Remarks, vigencia faltante. | V-01, V-02, N-29, N-04 |
| MSC "for specific cases" queda condicionada; las navieras preferidas solo generan aviso; las restricciones ambiguas pasan a revisión. | V-03, A-02, A-03, N-08, N-10 |
| Costo comparable: puerto-puerta suma el DTHC de FF Remarks; "DTHC included" no se suma dos veces; sin DTHC no hay posición definitiva. | C-01 a C-07, A-10 |
| Duplicados, SKU modificados y SKU fuera del tender. | I-01 a I-06, N-30, N-31 |
| Ranking con empates (1, 1, 3). Diferencia contra la mejor válida no condicionada, o "Sin referencia". | O-05, A-06, N-12, N-13, A-01, A-11 |
| Versiones completas y parciales, SKU omitido y naviera omitida. | H-01, H-02, A-04, A-05, N-16 a N-18 |
| Reporte de cambios y alertas: Oportunidad, Revisión, Crítica y Seguimiento. | H-03, H-04, N-35, V-10, 6.2 |
| Salidas: Excel de 4 hojas con todas las rutas, dashboard Top 50 por TEU y reporte de cambios. | A-07, N-22 a N-24 |

El Excel incluye la hoja **Historial Ofertas**. Si lo subes después como *comparativo previo* junto con la nueva versión de un proveedor, el agente compara sin repetir el proceso (requerimiento 6).

## Desplegar gratis (GitHub + Streamlit Community Cloud)

1. **API key de Gemini (gratis):** entra a https://aistudio.google.com/apikey y elige *Create API key*.
2. **GitHub:** crea un repositorio, idealmente privado, por ejemplo `freight-tender-agent`, y sube el contenido de esta carpeta. Para subirlo desde la terminal:
   ```bash
   git init && git add . && git commit -m "Freight Tender AI Agent"
   git branch -M main
   git remote add origin https://github.com/<tu-usuario>/freight-tender-agent.git
   git push -u origin main
   ```
   El `.gitignore` excluye todos los `.xlsx`, así que las cotizaciones reales no se suben (N-26).
3. **Streamlit Community Cloud:** entra a https://share.streamlit.io, inicia sesión con GitHub y elige *Create app*. Selecciona el repo, la rama `main` y el archivo `app.py`.
4. En *Advanced settings → Secrets*, pega el contenido de `.streamlit/secrets.toml.example` con tu key. Te recomiendo poner también `APP_PASSWORD`, porque la URL es pública.
5. Comparte la URL `https://<algo>.streamlit.app`. El profesor no tiene que instalar nada. Cada `git push` redespliega la app sola.

### n8n (opcional)
1. Importa `n8n/freight_tender_agente_gemini.json` o usa el flujo **Freight Tender – Agente Gemini** que ya está en tu n8n.
2. En el nodo *Google Gemini Chat Model*, crea la credencial **Google Gemini (PaLM) API** con la misma key.
3. Para probarlo, usa el *Chat de prueba* o *Open chat*. Para dejarlo en vivo, dale **Publish** y copia la *Production URL* del nodo Webhook en el secret `N8N_WEBHOOK_URL`.
4. En la app, elige *Motor de respuesta → n8n (webhook)*.

## Correr local
```bash
pip install -r requirements.txt
streamlit run app.py
python -m pytest -q          # pruebas con datos SIMULADOS (tests/make_sample_data.py)
```

## Privacidad
- En el plan gratuito de Gemini, Google puede usar los datos enviados para mejorar sus productos. Por eso la app **anonimiza los nombres de los proveedores** antes de enviarlos a la IA, una opción que viene activada. Antes de enviar tarifas reales, confirma que la autorización académica lo permite (N-26).
- Los archivos subidos se procesan en memoria y no se guardan en el servidor.

## Decisiones de implementación que conviene validar con el equipo
Son lecturas técnicas que el manual no fija de forma literal:
- Si un SKU solo tiene ofertas **sin posición definitiva** (por ejemplo, puerta sin DTHC), queda en **amarillo, "Pendiente de validación"**, y no en rojo A-01. Esas ofertas no son inválidas.
- En *Main Agents Comparison*, la "segunda mejor" es la mejor válida de **otro** agente principal, para facilitar el reparto humano del volumen.
- El aviso de A-08 (más de USD 200 entre navieras) usa el Freight Rate.
- Cuando la correspondencia entre versiones es ambigua, el reporte dice **"Correspondencia ambigua — revisión requerida"** y no calcula una variación (28.2).
