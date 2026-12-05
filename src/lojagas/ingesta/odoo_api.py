"""Ingesta desde Odoo (en la nube) hacia la zona Raw, por la API de datasets de Lojagas.

ADR-0005, opción B: Lojagas expuso en su Odoo un endpoint que devuelve el dataset ya armado
(los joins de `ventas_ml_dataset.md` corren del lado de Odoo), en CSV:

    GET {ODOO_URL}/lojagas/ml/dataset/ventas?fecha_desde=AAAA-MM-DD&fecha_hasta=AAAA-MM-DD
    GET {ODOO_URL}/lojagas/ml/dataset/compras?...

- Autenticación: token Bearer propio de esta API (prefijo `lgml_`), en `ODOO_API_KEY`. Lo
  entrega y lo revoca Lojagas. Va solo en la cabecera, nunca en la URL ni en un log.
- Máximo 12 meses calendario por petición. Las fechas son de factura y los dos extremos
  entran. Si no hay datos en el rango, llega solo la cabecera.
- Con `Accept-Encoding: gzip` el CSV llega unas 10 veces más chico; requests lo
  descomprime solo.
- 500/503: el servidor no alcanzó a generar el archivo. Se reintenta partiendo el rango.

Regla de Raw: se guarda tal cual llega (más metadatos de extracción), sin limpiar. Todo se
lee como texto, salvo las columnas numéricas que usa Procesamiento: así el esquema de la
tabla Delta no cambia de un mes a otro cuando una columna viene vacía. La seudonimización
ocurre en Raw → Curated, y Raw vive solo en el servidor on-premise: el CSV trae nombres e
identificaciones de clientes, así que nunca se imprime ni se guarda fuera del lakehouse.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Callable
from datetime import date, timedelta

import pandas as pd

from lojagas.comun.config import Config

log = logging.getLogger(__name__)

RUTA = "/lojagas/ml/dataset/{dataset}"
DATASETS = ("ventas", "compras")
PREFIJO_KEY = "lgml_"
MAX_MESES = 12
# Ventas de 12 meses tarda ~20 s en empezar a llegar; el documento pide al menos 120 s
TIMEOUT = (10, 300)
REINTENTABLES = {500, 502, 503, 504}

CLAVE = "linea_id"
# Lo que Procesamiento necesita de cada dataset: si la API cambia un nombre, se detiene aquí
# y no en la curación con un error menos claro
REQUERIDAS = {
    "ventas": [CLAVE, "fecha_factura", "move_type", "categoria", "kg_glp"],
    "compras": [CLAVE, "kg_glp"],
}
ENTEROS = ["linea_id", "factura_id"]
NUMERICAS = [
    "cantidad",
    "kg_glp",
    "peso_unitario_kg",
    "partner_latitude",
    "partner_longitude",
]

# (url, params, headers) → (código HTTP, contenido)
Get = Callable[[str, dict, dict], tuple[int, bytes]]


class ErrorOdoo(RuntimeError):
    """La API respondió con un error que reintentar no arregla."""


def _get(url: str, params: dict, headers: dict) -> tuple[int, bytes]:
    """Única función que sale a internet."""
    import requests

    try:
        r = requests.get(url, params=params, headers=headers, timeout=TIMEOUT)
    except requests.Timeout:
        # Se trata como un 504: el rango se parte y se vuelve a pedir
        return 504, b"tiempo de espera agotado"
    return r.status_code, r.content


def _inicio_de_mes(d: date, meses: int) -> date:
    """Día 1 del mes que está `meses` meses después del de `d`."""
    total = d.month - 1 + meses
    return date(d.year + total // 12, total % 12 + 1, 1)


def tramos(desde: date, hasta: date, max_meses: int = MAX_MESES) -> list[tuple[date, date]]:
    """Parte [desde, hasta] en tramos de hasta `max_meses` meses calendario.

    La API cuenta meses calendario: un tramo que empieza a mitad de mes termina al cierre del
    mes once meses después. Cada tramo termina el día anterior a que empiece el siguiente,
    así que no se repiten facturas entre tramos.
    """
    if desde > hasta:
        raise ValueError(f"fecha_desde ({desde}) es posterior a fecha_hasta ({hasta})")
    out = []
    inicio = desde
    while inicio <= hasta:
        fin = min(_inicio_de_mes(inicio, max_meses) - timedelta(days=1), hasta)
        out.append((inicio, fin))
        inicio = fin + timedelta(days=1)
    return out


def _mitades(desde: date, hasta: date) -> tuple[tuple[date, date], tuple[date, date]] | None:
    """Parte un rango en dos por la mitad; None si es de un solo día."""
    if desde >= hasta:
        return None
    medio = desde + (hasta - desde) // 2
    return (desde, medio), (medio + timedelta(days=1), hasta)


def _cabeceras(cfg: Config) -> dict:
    key = cfg.odoo_api_key.strip()
    if not key.startswith(PREFIJO_KEY):
        # Sin mostrar la key: ni siquiera una parte
        raise ErrorOdoo(
            f"ODOO_API_KEY no es una key de la API de datasets (debe empezar con "
            f"'{PREFIJO_KEY}'). Las API keys de usuario de Odoo no sirven."
        )
    return {"Authorization": f"Bearer {key}", "Accept-Encoding": "gzip"}


def _leer_csv(contenido: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(contenido), dtype=str, keep_default_na=False, na_values=[""])
    # "string" y no object: una columna vacía en todo el mes sigue siendo texto para Delta
    tipos = {c: "Int64" if c in ENTEROS else "float64" if c in NUMERICAS else "string" for c in df}
    return df.astype(tipos)


def _pedir(
    cfg: Config, dataset: str, desde: date, hasta: date, get: Get, headers: dict
) -> list[pd.DataFrame]:
    url = cfg.odoo_url.rstrip("/") + RUTA.format(dataset=dataset)
    params = {"fecha_desde": desde.isoformat(), "fecha_hasta": hasta.isoformat()}
    codigo, contenido = get(url, params, headers)
    if codigo == 200:
        return [_leer_csv(contenido)]
    mensaje = contenido[:300].decode("utf-8", "replace").strip()
    if codigo in REINTENTABLES:
        partes = _mitades(desde, hasta)
        if partes is None:
            raise ErrorOdoo(f"{dataset} {desde}: el servidor respondió {codigo} ({mensaje})")
        log.warning(
            "Odoo %s %s → %s respondió %s; se pide en dos partes", dataset, desde, hasta, codigo
        )
        return [df for d, h in partes for df in _pedir(cfg, dataset, d, h, get, headers)]
    causa = {
        401: "falta la key, es inválida o Lojagas la revocó",
        403: f"la key no tiene alcance para '{dataset}'",
    }.get(codigo, mensaje)
    raise ErrorOdoo(f"API de datasets de Lojagas, {dataset}: HTTP {codigo}: {causa}")


def descargar(
    cfg: Config, dataset: str, desde: date, hasta: date, get: Get | None = None
) -> pd.DataFrame:
    """Líneas del dataset con fecha de factura en [desde, hasta], en tramos de 12 meses."""
    if dataset not in DATASETS:
        raise ValueError(f"Dataset desconocido: {dataset} (hay {', '.join(DATASETS)})")
    if not cfg.odoo_url:
        raise ErrorOdoo("Falta ODOO_URL (p. ej., https://lojagasv17.odoo.com)")
    headers = _cabeceras(cfg)
    get = get or _get
    partes = [
        df for d, h in tramos(desde, hasta) for df in _pedir(cfg, dataset, d, h, get, headers)
    ]
    out = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()

    faltan = [c for c in REQUERIDAS[dataset] if c not in out.columns]
    if faltan:
        raise ErrorOdoo(f"La API de {dataset} ya no trae las columnas {faltan}")
    if out[CLAVE].duplicated().any():
        raise ErrorOdoo(f"{dataset}: {CLAVE} repetido entre tramos o dentro de un tramo")
    return out


def extraer_facturas(cfg: Config, desde: date, hasta: date, get: Get | None = None) -> pd.DataFrame:
    """Líneas de factura y nota de crédito de cliente publicadas, de Lojagas."""
    return descargar(cfg, "ventas", desde, hasta, get)


def extraer_compras(cfg: Config, desde: date, hasta: date, get: Get | None = None) -> pd.DataFrame:
    """Líneas de factura de proveedor de compra de GLP (doméstico, industrial, agro)."""
    return descargar(cfg, "compras", desde, hasta, get)
