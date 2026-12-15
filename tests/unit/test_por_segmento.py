import numpy as np
import pandas as pd
import pytest

from lojagas.ml.modelos.baselines import EstacionalDias
from lojagas.ml.modelos.por_segmento import (
    COLUMNAS,
    CONGELADA,
    ElasticNetRelativo,
    PorSegmento,
)


def _filas(n: int = 30, segmento: str = "domestico", escala: float = 1.0) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    mes = pd.date_range("2024-01-01", periods=n, freq="MS")
    nivel = escala * (100 + np.arange(n))
    df = pd.DataFrame(
        {
            "segmento": segmento,
            "lag_2": nivel * rng.uniform(0.9, 1.1, n),
            "lag_3": nivel * rng.uniform(0.9, 1.1, n),
            "lag_12": nivel * rng.uniform(0.9, 1.1, n),
            "media_3": nivel * rng.uniform(0.95, 1.05, n),
            "media_12": nivel,
            "dias_venta": rng.uniform(24, 28, n),
            "mes_sin": np.sin(2 * np.pi * mes.month / 12),
            "mes_cos": np.cos(2 * np.pi * mes.month / 12),
            "mes_sin2": np.sin(4 * np.pi * mes.month / 12),
            "mes_cos2": np.cos(4 * np.pi * mes.month / 12),
        }
    )
    df["estacional_dias"] = df["lag_12"] * 1.02
    df["toneladas"] = nivel * (1 + 0.1 * df["mes_sin"]) * df["dias_venta"] / 26
    return df


def test_estacional_dias_copia_su_columna():
    X = _filas(5)
    assert np.allclose(EstacionalDias().fit(X).predict(X), X["estacional_dias"])


def test_elastic_net_relativo_predice_en_toneladas_y_no_depende_de_la_escala():
    """En escala relativa, multiplicar todas las toneladas por 10 multiplica la predicción
    por 10: el modelo aprende la forma de la serie, no su tamaño."""
    chico, grande = _filas(escala=1.0), _filas(escala=10.0)
    en_toneladas = ["lag_2", "lag_3", "lag_12", "media_3", "media_12", "toneladas"]
    assert np.allclose(chico[en_toneladas] * 10, grande[en_toneladas])

    p_chico = ElasticNetRelativo().fit(chico, chico["toneladas"]).predict(chico)
    p_grande = ElasticNetRelativo().fit(grande, grande["toneladas"]).predict(grande)
    assert np.allclose(p_grande, p_chico * 10)


def test_contribuciones_suman_la_prediccion():
    """SHAP de un modelo lineal: predicción = valor base + suma de contribuciones. En escala
    relativa el valor base es una constante por unidad de nivel."""
    X = _filas()
    modelo = ElasticNetRelativo().fit(X, X["toneladas"])
    resto = modelo.predict(X) - modelo.contribuciones(X).sum(axis=1)
    base_relativa = resto / X["media_12"]
    assert np.allclose(base_relativa, base_relativa.iloc[0])
    assert modelo.contribuciones(X).abs().sum().sum() > 0


def test_por_segmento_usa_el_metodo_de_cada_segmento():
    X = pd.concat(
        [_filas(segmento="domestico"), _filas(segmento="industrial", escala=0.1)],
        ignore_index=True,
    )
    modelo = PorSegmento(CONGELADA).fit(X[COLUMNAS], X["toneladas"])
    industrial = X["segmento"] == "industrial"
    pred = modelo.predict(X[COLUMNAS])
    assert np.allclose(pred[industrial], X.loc[industrial, "estacional_dias"])
    assert isinstance(modelo.estimadores_["domestico"], ElasticNetRelativo)
    assert modelo.metodo("agroindustrial") == "estacional_dias"


def test_un_segmento_sin_metodo_detiene_el_ajuste():
    X = _filas(segmento="granel")
    with pytest.raises(ValueError, match="no tiene método"):
        PorSegmento(CONGELADA).fit(X[COLUMNAS], X["toneladas"])


def test_no_predice_un_segmento_que_no_vio():
    X = _filas()
    modelo = PorSegmento(CONGELADA).fit(X[COLUMNAS], X["toneladas"])
    with pytest.raises(ValueError, match="no se entrenó"):
        modelo.predict(X.assign(segmento="industrial")[COLUMNAS])
