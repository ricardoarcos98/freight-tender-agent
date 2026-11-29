"""Configuración del motor: sinónimos de columnas, navieras y mensajes literales del Manual v2.3.

Nada de lo que hay aquí es específico del tender Q3 2026 (N-01/N-02): los proveedores
principales, el trimestre y las navieras se configuran desde la app.
"""
import re

# ---------------------------------------------------------------- columnas
# clave interna -> sinónimos (se comparan en minúsculas y sin signos)
COLUMN_SYNONYMS = {
    "sku": ["id_level", "idlevel", "sku", "id level", "route id", "id"],
    "move_type": ["move type", "movement type", "tipo de movimiento", "move"],
    "loading": ["loading", "place of loading", "lugar de cargue", "place of receipt"],
    "pol": ["pol", "port of loading", "puerto de cargue", "origin port"],
    "pod": ["pod", "port of discharge", "puerto de destino", "destination port"],
    "delivery": ["delivery", "place of delivery", "lugar de entrega"],
    "country": ["destination country", "country", "pais de entrega", "delivery country"],
    "cont_type": ["cont. type", "cont type", "container type", "tipo de contenedor", "equipment"],
    "dft_required": ["destination free time required", "dft required", "free time required",
                     "dias libres requeridos", "min destination free time"],
    "volume_teu": ["volume (teus) per quarter", "volume teus per quarter", "volume teus", "teus", "volume"],
    "snetor_remarks": ["snetor remarks", "snetor remark", "client remarks"],
    "currency": ["currency", "moneda"],
    "bl_cost": ["bl cost", "bl", "b/l cost", "bl fee"],
    "aes_cost": ["aes cost", "aes", "aes fee"],
    "rate": ["freight rate", "ocean freight", "rate", "flete", "ofr"],
    "carrier": ["carrier", "naviera", "shipping line"],
    "oft": ["origin free time", "oft", "dias libres origen"],
    "dft": ["destination free time", "dft", "dias libres destino"],
    "tt": ["transit time", "tt", "tiempo de transito"],
    "ff_remarks": ["ff remarks", "forwarder remarks", "agent remarks", "remarks ff", "comentarios agente"],
    "valid_from": ["validity from", "valid from", "vigencia desde", "from"],
    "valid_to": ["validity to", "valid to", "vigencia hasta", "to", "valid until"],
    "detention": ["detention", "det"],
    "demurrage": ["demurrage", "dem"],
}

# columnas que deben existir en el tender / en una oferta para procesar sin confirmación (N-03)
TENDER_REQUIRED = ["sku", "move_type", "pol", "pod", "cont_type", "dft_required"]
OFFER_REQUIRED = ["sku", "rate", "carrier", "dft"]

# datos maestros del SKU que se comparan contra el tender (I-01). Volumen (N-33) y
# SNETOR Remarks de la oferta (N-32) NO se comparan.
MASTER_FIELDS = ["move_type", "loading", "pol", "pod", "delivery", "country", "cont_type", "dft_required"]

# hojas que nunca se procesan (B-02, N-07, X-05)
EXCLUDED_SHEETS = ["rules & conditions", "rules and conditions", "drayage rates", "drayage"]
PREFERRED_SHEET = "ofr rates"
STATE_SHEET = "Historial Ofertas"

# ---------------------------------------------------------------- navieras (N-34)
# canónico -> alias (regex, sin distinguir mayúsculas salvo ONE)
CARRIERS = {
    "MSC": [r"msc", r"mediterranean shipping"],
    "Maersk": [r"maersk", r"maersk line", r"sealand"],
    "CMA-CGM": [r"cma[\s\-/]*cgm", r"cma"],
    "Hapag Lloyd": [r"hapag[\s\-]*lloyd", r"hapag", r"hlag"],
    "ZIM": [r"zim"],
    "ONE": [r"ocean network express"],  # 'ONE' se busca aparte en mayúsculas
    "COSCO": [r"cosco"],
    "Evergreen": [r"evergreen", r"emc"],
    "HMM": [r"hmm", r"hyundai merchant"],
    "Yang Ming": [r"yang[\s\-]*ming", r"yml"],
    "OOCL": [r"oocl"],
    "Seaboard": [r"seaboard"],
    "Crowley": [r"crowley"],
    "PIL": [r"pil", r"pacific international lines"],
    "Wan Hai": [r"wan[\s\-]*hai"],
    "King Ocean": [r"king[\s\-]*ocean"],
}
UNDEFINED_CARRIER_VALUES = {"", "undefined", "n/a", "na", "tbd", "tba", "-", "--", "?", "none", "null",
                            "por definir", "sin naviera", "any", "various", "varios"}

# ---------------------------------------------------------------- mensajes literales aprobados
MSG = {
    "NO_RATE": "No hay tarifa",                                                   # V-06 / A-11
    "NO_QUOTE_STATE": "Sin cotización",                                           # A-11
    "NO_CARRIER": "No hay Carrier informado",                                     # R-05 / A-12
    "DTHC_MISSING": "DTHC no informado — costo total pendiente de validación",    # C-06
    "DTHC_INCLUDED": "DTHC incluido en el flete",                                 # C-04
    "SKU_OMITTED": "SKU omitido en la última versión — confirmar vigencia de tarifa",  # H-02
    "MASTER_MODIFIED": "Datos del SKU modificados — revisar",                     # I-01
    "SKU_NOT_FOUND": "SKU no encontrado en el tender original",                   # I-03
    "DUP_RATES": "Tarifas duplicadas — confirmar valor correcto",                 # I-05
    "DUP_CONDITIONS": "Condiciones diferentes para la misma tarifa — confirmar información",  # I-06
    "DFT_BELOW": "No cumple días libres mínimos en destino",                      # V-01
    "DFT_LOST": "La oferta dejó de cumplir los días libres mínimos",              # V-10 (revisión de versión)
    "RESTRICTED": "Naviera restringida para esta ruta",                           # V-02
    "NO_TT": "No TT",                                                              # V-09
    "CONSIGNEE": "Mejor tarifa económica condicionada a validación de consignatario",  # V-04 / N-10
    "MISSING_INFO": "Tarifa sin información requerida",                           # V-07 / V-08
    "NO_VALID": "Sin ofertas válidas — requiere gestión con proveedores",         # A-01
    "PARTIAL_VALIDITY": "No es valida por el periodo solicitado",                 # N-05 (texto literal aprobado)
    "VALIDITY_MISSING": "Información de vigencia faltante",                       # N-04
    "NEW_BEST": "Nueva mejor tarifa disponible — revisar adjudicación",           # H-05
    "CARRIER_OMITTED": "Naviera omitida en la última versión — revisar",          # N-17
    "NO_REFERENCE": "Sin referencia",                                             # N-13
    "IMPROVED": "Tarifa mejorada",                                                # H-04
    "INCREASED": "Incremento de tarifa",                                          # H-04
    "UNCHANGED": "Sin cambios",                                                   # H-04
}

# ---------------------------------------------------------------- colores (semáforo O-07)
COLORS = {
    "green": "C6EFCE", "yellow": "FFEB9C", "red": "FFC7CE", "grey": "D9D9D9",
    "blue": "DDEBF7", "white": "FFFFFF", "orange": "F8CBAD",
}


def norm_text(s) -> str:
    """minúsculas, sin acentos simples ni signos, espacios colapsados"""
    if s is None:
        return ""
    s = str(s).strip().lower()
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u"), ("ñ", "n")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()
