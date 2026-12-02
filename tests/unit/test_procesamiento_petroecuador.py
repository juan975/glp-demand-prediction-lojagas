"""Procesamiento de Petroecuador: promedio mensual ponderado por días, ratio y variables."""

import numpy as np
import pandas as pd
import pytest

from lojagas.procesamiento.contratos import petroecuador_mensual_curated
from lojagas.procesamiento.ingenieria_caracteristicas import construir
from lojagas.procesamiento.petroecuador import (
    MJ_POR_GALON_DIESEL,
    MJ_POR_KG_GLP,
    petroecuador_mensual,
    variables_petroecuador,
)


def _periodos(filas):
    return pd.DataFrame(
        [
            {
                "vigencia_desde": pd.Timestamp(d),
                "vigencia_hasta": pd.Timestamp(h),
                "glp_industrial_usd_kg": glp,
                "diesel_premium_industrial_usd_gal": diesel,
            }
            for d, h, glp, diesel in filas
        ]
    )


def test_promedio_del_mes_pondera_por_dias():
    # Marzo de 2024: del 1 al 11 rige el período de febrero y del 12 al 31 el de marzo
    raw = _periodos(
        [
            ("2024-02-12", "2024-03-11", 0.80, 3.0),
            ("2024-03-12", "2024-04-11", 0.90, 3.4),
        ]
    )
    m = petroecuador_mensual_curated.validate(petroecuador_mensual(raw, "2024-12-01"))
    # Febrero y abril quedan a medio cubrir: no entran
    assert m["mes"].tolist() == [pd.Timestamp("2024-03-01")]
    assert m.loc[0, "glp_industrial_usd_kg"] == pytest.approx((11 * 0.80 + 20 * 0.90) / 31)
    assert m.loc[0, "diesel_premium_industrial_usd_gal"] == pytest.approx(
        (11 * 3.0 + 20 * 3.4) / 31
    )


def test_solo_hasta_el_periodo():
    raw = _periodos(
        [
            ("2024-02-12", "2024-03-11", 0.80, 3.0),
            ("2024-03-12", "2024-04-11", 0.90, 3.4),
            ("2024-04-12", "2024-05-11", 0.95, 3.5),
        ]
    )
    m = petroecuador_mensual(raw, "2024-03-01")
    assert m["mes"].max() == pd.Timestamp("2024-03-01")  # abril está completo pero es posterior


def test_ratio_por_energia():
    # Mismo precio por MJ en los dos combustibles: ratio 1
    raw = _periodos([("2024-01-01", "2024-01-31", MJ_POR_KG_GLP / 100, MJ_POR_GALON_DIESEL / 100)])
    assert petroecuador_mensual(raw, "2024-01-01").loc[
        0, "ratio_glp_diesel_energia"
    ] == pytest.approx(1)


def _mensual_petro(n=15):
    meses = pd.date_range("2024-01-01", periods=n, freq="MS")
    return pd.DataFrame(
        {
            "mes": meses,
            "glp_industrial_usd_kg": 0.9,
            "diesel_premium_industrial_usd_gal": 3.0,
            "ratio_glp_diesel_energia": np.linspace(0.5, 0.64, n),
        }
    )


def test_variables_petroecuador_corren_el_rezago():
    v = variables_petroecuador(_mensual_petro(), rezago=2)
    # La fila de marzo de 2024 lleva el ratio de enero
    fila = v[v["mes"] == "2024-03-01"].iloc[0]
    assert fila["petro_ratio_glp_diesel_lag2"] == pytest.approx(0.5)
    # Sin el mismo mes del año anterior, la variación queda vacía
    assert np.isnan(fila["petro_ratio_glp_diesel_var12_lag2"])
    ultima = v.iloc[-1]  # mayo de 2025 lleva marzo de 2025 frente a marzo de 2024
    assert ultima["mes"] == pd.Timestamp("2025-05-01")
    assert ultima["petro_ratio_glp_diesel_var12_lag2"] == pytest.approx(0.64 / 0.52 - 1)


def test_construir_une_los_precios_y_exige_el_rezago(serie_mensual):
    petro = _mensual_petro(46).assign(mes=pd.date_range("2023-01-01", periods=46, freq="MS"))
    df = construir(serie_mensual, horizonte=2, petroecuador=petro, rezago_petroecuador=2)
    assert "petro_ratio_glp_diesel_lag2" in df.columns
    # Las dos filas futuras (nov y dic de 2026) ya tienen el ratio: se conoce con 2 meses
    futuras = df[df["toneladas"].isna()]
    assert futuras["petro_ratio_glp_diesel_lag2"].notna().all()
    with pytest.raises(ValueError, match="rezago"):
        construir(serie_mensual, horizonte=2, petroecuador=petro)
