"""Precios al productor del MAG por provincia (bloque agrícola): Raw → Curated y variables.

Para la configuración B, segmento agroindustrial: Lojagas confirmó que sus clientes de ese
segmento son secaderos de arroz, café y maíz (Loja); el cacao de Zamora queda por confirmar.
"""

from __future__ import annotations

import pandas as pd

from lojagas.procesamiento.temporales import correr_meses


def precios_mag_mensual(raw: pd.DataFrame, periodo: str) -> pd.DataFrame:
    """Precios al productor del MAG → una fila por mes, provincia y producto, hasta el período.

    Los meses sin dato (casi siempre enero y febrero) no aparecen: no se rellenan.
    """
    df = raw[["mes", "provincia", "producto", "precio_usd"]].copy()
    df["mes"] = pd.to_datetime(df["mes"])
    df = df[df["mes"] <= pd.Timestamp(periodo)]
    return df.sort_values(["provincia", "producto", "mes"]).reset_index(drop=True)


def variables_mag(mensual: pd.DataFrame, rezago: int) -> pd.DataFrame:
    """Variación interanual del precio de cada producto (precio / mismo mes del año anterior − 1).

    Interanual y no en dólares: el cacao, por ejemplo, triplicó su precio en 2024 por el
    mercado mundial, y eso no dice nada del secado en Zamora. Un mes sin dato, o sin dato
    del año anterior, queda vacío.
    """
    ancho = mensual.pivot(index="mes", columns="producto", values="precio_usd").asfreq("MS")  # noqa: PD010
    var12 = ancho / ancho.shift(12) - 1
    var12.columns = [f"mag_{p}_var12_lag{rezago}" for p in var12.columns]
    return correr_meses(var12.reset_index(), rezago)
