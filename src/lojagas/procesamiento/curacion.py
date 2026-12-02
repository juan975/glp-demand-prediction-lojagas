"""curacion.py — Raw → Curated. Orden obligatorio, no se altera:

1. Contrato Raw (si falla, el DAG se detiene).
2. Solo meses cerrados: se descarta todo lo posterior al período (último mes cerrado).
3. Seudonimización con lista blanca (ninguna PII llega a Curated).
4. Agregación a toneladas por mes y segmento.
5. Contrato Curated.
6. Pesos de los días de la semana (días de venta), desde las líneas ya seudonimizadas.
7. Calendario de eventos y clima por provincia (ERA5-Land), también solo hasta el período.
8. Fuentes externas de precios, cada una opcional y solo hasta el período: Petroecuador y MAG.
9. Alertas de vías por corredor (ECU911): no son variables; sirven para avisar a Lojagas
   y para revisar los meses con ventas censuradas.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.procesamiento.agregacion import a_mensual, cargar_mapa_segmentos
from lojagas.procesamiento.anonimizacion import seudonimizar
from lojagas.procesamiento.clima import cargar_provincias, clima_mensual
from lojagas.procesamiento.contratos import (
    actividad_dia_semana_curated,
    alertas_vias_curated,
    clima_mensual_curated,
    petroecuador_mensual_curated,
    precios_mag_mensual_curated,
    ventas_mensual_curated,
    ventas_raw,
    vias_mensual_curated,
)
from lojagas.procesamiento.dias_venta import pesos_dia_semana
from lojagas.procesamiento.petroecuador import petroecuador_mensual
from lojagas.procesamiento.precios_mag import precios_mag_mensual
from lojagas.procesamiento.vias import cargar_corredores, estado_corredores, vias_mensual

MAPA_SEGMENTOS = Path("referencias/mapa_segmentos.csv")
TABLA_PESOS = "actividad_dia_semana"
TABLA_CLIMA = "clima_mensual"
TABLA_PETROECUADOR = "petroecuador_mensual"
TABLA_MAG = "precios_mag_mensual"
TABLA_ALERTAS_VIAS = "alertas_vias"
TABLA_VIAS_MENSUAL = "vias_mensual"


def hasta_periodo(lineas: pd.DataFrame, periodo: str) -> pd.DataFrame:
    """Líneas hasta el último día del período. Un mes en curso o incompleto (p. ej., una
    exportación cortada a mitad de mes) parecería una caída de la demanda."""
    limite = pd.Timestamp(periodo) + pd.offsets.MonthBegin(1)
    return lineas[pd.to_datetime(lineas["fecha_factura"]) < limite]


def ejecutar(cfg: Config, periodo: str) -> dict[str, int | str]:
    raw = lakehouse.leer(cfg.lakehouse, "raw", "ventas_lineas")
    version_raw = lakehouse.version_actual(cfg.lakehouse, "raw", "ventas_lineas")

    ventas_raw.validate(raw, lazy=True)
    lineas = seudonimizar(hasta_periodo(raw, periodo), cfg.pii_salt)
    lakehouse.escribir(lineas, cfg.lakehouse, "curated", "ventas_lineas", modo="overwrite")

    mapa = cargar_mapa_segmentos(MAPA_SEGMENTOS)
    mensual = ventas_mensual_curated.validate(a_mensual(lineas, mapa))
    version = lakehouse.escribir(
        mensual, cfg.lakehouse, "curated", "ventas_mensual", modo="overwrite"
    )

    pesos = actividad_dia_semana_curated.validate(pesos_dia_semana(lineas, mapa))
    version_pesos = lakehouse.escribir(
        pesos, cfg.lakehouse, "curated", TABLA_PESOS, modo="overwrite"
    )

    # El calendario no tiene PII, pero pasa igual por Curated: Feature solo lee de Curated
    eventos = lakehouse.leer(cfg.lakehouse, "raw", "calendario_eventos")
    lakehouse.escribir(eventos, cfg.lakehouse, "curated", "calendario_eventos", modo="overwrite")
    versiones: dict[str, int | str] = {
        "raw.ventas_lineas": version_raw,
        "curated.ventas_mensual": version,
        f"curated.{TABLA_PESOS}": version_pesos,
    }

    # El clima es opcional: si la ingesta de Copernicus nunca corrió no hay tabla, y la
    # configuración A no lo necesita. Si una corrida de CDS falló, Raw conserva la anterior.
    if lakehouse.existe(cfg.lakehouse, "raw", "era5_land"):
        raw_clima = lakehouse.leer(cfg.lakehouse, "raw", "era5_land")
        clima = clima_mensual_curated.validate(
            clima_mensual(raw_clima, periodo, cargar_provincias())
        )
        versiones[f"curated.{TABLA_CLIMA}"] = lakehouse.escribir(
            clima, cfg.lakehouse, "curated", TABLA_CLIMA, modo="overwrite"
        )
        # Queda en el log de Airflow: muestra si el clima quedó atrasado
        versiones["clima_hasta"] = clima["mes"].max().strftime("%Y-%m")

    # Petroecuador: opcional como el clima (la configuración A no lo usa)
    if lakehouse.existe(cfg.lakehouse, "raw", "petroecuador_precios"):
        raw_petro = lakehouse.leer(cfg.lakehouse, "raw", "petroecuador_precios")
        petro = petroecuador_mensual_curated.validate(petroecuador_mensual(raw_petro, periodo))
        versiones[f"curated.{TABLA_PETROECUADOR}"] = lakehouse.escribir(
            petro, cfg.lakehouse, "curated", TABLA_PETROECUADOR, modo="overwrite"
        )

    # MAG: opcional; si el CSV de referencias se atrasa, la ingesta ya lo avisa
    if lakehouse.existe(cfg.lakehouse, "raw", "precios_productor_mag"):
        raw_mag = lakehouse.leer(cfg.lakehouse, "raw", "precios_productor_mag")
        mag = precios_mag_mensual_curated.validate(precios_mag_mensual(raw_mag, periodo))
        versiones[f"curated.{TABLA_MAG}"] = lakehouse.escribir(
            mag, cfg.lakehouse, "curated", TABLA_MAG, modo="overwrite"
        )

    # Vías: las fotos diarias existen desde que corre el DAG vias_diario. Las alertas llegan
    # hasta la última foto (son para hoy); el resumen mensual, solo hasta el período
    if lakehouse.existe(cfg.lakehouse, "raw", "ecu911_vias"):
        fotos = lakehouse.leer(cfg.lakehouse, "raw", "ecu911_vias")
        alertas = alertas_vias_curated.validate(estado_corredores(fotos, cargar_corredores()))
        versiones[f"curated.{TABLA_ALERTAS_VIAS}"] = lakehouse.escribir(
            alertas, cfg.lakehouse, "curated", TABLA_ALERTAS_VIAS, modo="overwrite"
        )
        mensual_vias = vias_mensual_curated.validate(vias_mensual(alertas, periodo))
        versiones[f"curated.{TABLA_VIAS_MENSUAL}"] = lakehouse.escribir(
            mensual_vias, cfg.lakehouse, "curated", TABLA_VIAS_MENSUAL, modo="overwrite"
        )
    return versiones
