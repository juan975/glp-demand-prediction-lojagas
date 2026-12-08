"""ingesta.py — artefacto del «Contenedor Ingesta» (diagrama de despliegue).

Extrae de ERP Odoo (API) y Fuentes Externas (HTTPS 443) y escribe en la zona Raw
tal cual llega, con metadatos de extracción. No limpia ni anonimiza: eso es
responsabilidad del Contenedor Procesamiento.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime

import pandas as pd

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.ingesta import odoo_api
from lojagas.ingesta.externas import ecu911_vias
from lojagas.ingesta.externas.calendario import CalendarioEventos
from lojagas.ingesta.externas.era5_land import ERA5Land
from lojagas.ingesta.externas.petroecuador import PreciosPetroecuador
from lojagas.ingesta.externas.precios_mag import PreciosProductorMAG

log = logging.getLogger(__name__)


def _con_metadatos(df: pd.DataFrame, fuente: str, periodo: str) -> pd.DataFrame:
    out = df.copy()
    out["_fuente"] = fuente
    out["_periodo"] = periodo
    out["_extraido_en"] = datetime.now(UTC)
    return out


# Cada corrida vuelve a bajar los meses anteriores: una nota de crédito o una factura
# publicada tarde con fecha de un mes ya cerrado entra en la corrida siguiente
MESES_REVISADOS = 3


def meses_de(desde: date, hasta: date) -> list[str]:
    """Primer día de cada mes entre `desde` y `hasta` (los dos incluidos)."""
    return [m.date().isoformat() for m in pd.date_range(desde, hasta, freq="MS")]


def ejecutar_odoo_rango(cfg: Config, desde: str, hasta: str) -> dict[str, int]:
    """Baja de Odoo los meses [desde, hasta] y reemplaza cada uno en Raw.

    Sirve para la corrida mensual y para cargar el histórico (scripts/historico_odoo.py).
    Un mes sin facturas no se escribe y queda en el log: para Lojagas no es un mes real,
    sino un rango pedido antes del inicio de los datos o una falla de la API.
    """
    inicio = date.fromisoformat(desde)
    fin = (pd.Timestamp(hasta) + pd.offsets.MonthEnd(0)).date()
    lineas = odoo_api.extraer_facturas(cfg, inicio, fin)
    mes = pd.to_datetime(lineas["fecha_factura"]).dt.to_period("M").dt.to_timestamp()
    versiones = {}
    for periodo in meses_de(inicio, fin):
        del_mes = lineas[mes == pd.Timestamp(periodo)]
        if del_mes.empty:
            log.warning("Odoo: %s sin facturas, no se escribe en Raw", periodo)
            continue
        # Reemplaza el mes en vez de agregarlo: un reintento de Airflow no duplica facturas
        versiones[periodo] = lakehouse.reemplazar_periodo(
            _con_metadatos(del_mes, "odoo", periodo),
            cfg.lakehouse,
            "raw",
            "ventas_lineas",
            columna="_periodo",
            valor=periodo,
        )
    return versiones


def ejecutar_odoo(cfg: Config, periodo: str) -> dict[str, int]:
    """Corrida mensual: el período y los dos meses anteriores."""
    desde = (pd.Timestamp(periodo) - pd.DateOffset(months=MESES_REVISADOS - 1)).date()
    return ejecutar_odoo_rango(cfg, desde.isoformat(), periodo)


def ejecutar_externas(cfg: Config, periodo: str) -> dict[str, int]:
    versiones = {}
    # ERA5-Land al final: es la única que depende de un servicio externo (Copernicus)
    for fuente in (CalendarioEventos(), PreciosPetroecuador(), PreciosProductorMAG(), ERA5Land()):
        datos = fuente.extraer(periodo)
        versiones[fuente.nombre] = lakehouse.escribir(
            _con_metadatos(datos, fuente.nombre, periodo),
            cfg.lakehouse,
            "raw",
            fuente.nombre,
            modo="overwrite",
        )
    return versiones


def ejecutar_vias(cfg: Config) -> int:
    """Foto del día del estado de vías (ECU911). Corre a diario, aparte del DAG mensual.

    Reemplaza el día en vez de agregarlo: un reintento el mismo día no duplica filas.
    """
    foto = ecu911_vias.foto_diaria()
    fecha = foto["fecha"].iloc[0]
    return lakehouse.reemplazar_periodo(
        _con_metadatos(foto, "ecu911_vias", fecha),
        cfg.lakehouse,
        "raw",
        "ecu911_vias",
        columna="fecha",
        valor=fecha,
    )
