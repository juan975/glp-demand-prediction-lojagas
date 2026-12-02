"""Precios de Petroecuador (combustibles): Raw → Curated mensual y variables con rezago.

Para la configuración B, sobre todo los segmentos industrial y agroindustrial: el GLP doméstico
y el agrícola tienen precio fijo por decreto, así que solo se mueven el GLP industrial y el
diésel, y lo que compara un secadero es cuánto cuesta uno frente al otro.
"""

from __future__ import annotations

import pandas as pd

from lojagas.procesamiento.temporales import correr_meses

# Poder calorífico inferior, valores por defecto del IPCC 2006 (vol. 2, cap. 1, cuadro 1.2):
# GLP 47,3 MJ/kg y gas/diésel oil 43,0 MJ/kg; densidad del diésel ~0,84 kg/L
MJ_POR_KG_GLP = 47.3
MJ_POR_GALON_DIESEL = 43.0 * 0.84 * 3.785411784


def petroecuador_mensual(raw: pd.DataFrame, periodo: str) -> pd.DataFrame:
    """Períodos de vigencia (del 12 al 11) → precio medio de cada mes calendario.

    El promedio pondera por los días de cada período, así que un mes con dos estructuras
    (cambio de IVA, decretos) queda bien. Solo meses con precio todos los días y hasta el
    período: un mes a medio cubrir daría un promedio que no representa al mes.
    """
    dias = []
    for p in raw.itertuples(index=False):
        rango = pd.date_range(p.vigencia_desde, p.vigencia_hasta, freq="D")
        dias.append(
            pd.DataFrame(
                {
                    "dia": rango,
                    "glp_industrial_usd_kg": p.glp_industrial_usd_kg,
                    "diesel_premium_industrial_usd_gal": p.diesel_premium_industrial_usd_gal,
                }
            )
        )
    diario = pd.concat(dias, ignore_index=True).drop_duplicates("dia", keep="last")
    diario["mes"] = diario["dia"].dt.to_period("M").dt.to_timestamp()
    mensual = diario.groupby("mes").agg(
        glp_industrial_usd_kg=("glp_industrial_usd_kg", "mean"),
        diesel_premium_industrial_usd_gal=("diesel_premium_industrial_usd_gal", "mean"),
        dias=("dia", "nunique"),
    )
    completo = mensual["dias"] == mensual.index.days_in_month
    mensual = mensual[completo & (mensual.index <= pd.Timestamp(periodo))].drop(columns="dias")
    # Cuánto más caro (>1) o barato (<1) es el GLP industrial que el diésel por unidad de
    # energía: es lo que compara un secadero que puede usar cualquiera de los dos
    mensual["ratio_glp_diesel_energia"] = (mensual["glp_industrial_usd_kg"] / MJ_POR_KG_GLP) / (
        mensual["diesel_premium_industrial_usd_gal"] / MJ_POR_GALON_DIESEL
    )
    return mensual.reset_index()


def variables_petroecuador(mensual: pd.DataFrame, rezago: int) -> pd.DataFrame:
    """Ratio GLP/diésel por energía y su variación frente al mismo mes del año anterior.

    La variación interanual quita el nivel, que con pocos años de datos el modelo confundiría
    con la tendencia. Los precios en dólares no entran: el ratio ya resume lo que importa.
    """
    df = mensual.set_index("mes").asfreq("MS")  # meses faltantes como NA, no se saltan
    out = pd.DataFrame(index=df.index)
    out[f"petro_ratio_glp_diesel_lag{rezago}"] = df["ratio_glp_diesel_energia"]
    out[f"petro_ratio_glp_diesel_var12_lag{rezago}"] = (
        df["ratio_glp_diesel_energia"] / df["ratio_glp_diesel_energia"].shift(12) - 1
    )
    return correr_meses(out.reset_index(), rezago)
