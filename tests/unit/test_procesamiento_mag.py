"""Procesamiento de los precios al productor del MAG: variación interanual con rezago."""

import numpy as np
import pandas as pd
import pytest

from lojagas.procesamiento.contratos import precios_mag_mensual_curated
from lojagas.procesamiento.ingenieria_caracteristicas import construir
from lojagas.procesamiento.precios_mag import precios_mag_mensual, variables_mag


def _raw_mag(filas):
    return pd.DataFrame(
        [
            {"mes": pd.Timestamp(m), "provincia": "LOJA", "producto": p, "precio_usd": v}
            for m, p, v in filas
        ]
    )


def test_mag_variacion_interanual_y_huecos():
    raw = _raw_mag(
        [
            ("2024-03-01", "arroz", 40.0),
            ("2025-03-01", "arroz", 30.0),
            ("2024-04-01", "arroz", 45.0),  # abril de 2025 sin dato
            ("2025-05-01", "arroz", 33.0),  # mayo de 2024 sin dato
        ]
    )
    mensual = precios_mag_mensual_curated.validate(precios_mag_mensual(raw, "2025-12-01"))
    v = variables_mag(mensual, rezago=3).set_index("mes")["mag_arroz_var12_lag3"]
    assert v[pd.Timestamp("2025-06-01")] == pytest.approx(30 / 40 - 1)  # marzo, 3 meses después
    assert np.isnan(v[pd.Timestamp("2025-07-01")])  # abril de 2025 faltante: no se rellena
    assert np.isnan(v[pd.Timestamp("2025-08-01")])  # mayo de 2024 faltante


def test_mag_solo_hasta_el_periodo():
    raw = _raw_mag([("2025-09-01", "cafe", 290.0), ("2025-10-01", "cafe", 305.0)])
    assert precios_mag_mensual(raw, "2025-09-01")["mes"].max() == pd.Timestamp("2025-09-01")


def test_construir_une_el_mag_y_exige_el_rezago(serie_mensual):
    filas = [
        (m.strftime("%Y-%m-%d"), "maiz_duro_seco", 18.0 + i % 5)
        for i, m in enumerate(pd.date_range("2023-01-01", "2026-10-01", freq="MS"))
    ]
    mag = precios_mag_mensual(_raw_mag(filas), "2026-10-01")
    df = construir(serie_mensual, horizonte=2, mag=mag, rezago_mag=3)
    assert "mag_maiz_duro_seco_var12_lag3" in df.columns
    assert df[df["toneladas"].isna()]["mag_maiz_duro_seco_var12_lag3"].notna().all()
    with pytest.raises(ValueError, match="rezago"):
        construir(serie_mensual, horizonte=2, mag=mag)
