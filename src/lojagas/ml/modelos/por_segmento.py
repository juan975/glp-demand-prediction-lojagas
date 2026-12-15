"""Configuración congelada del modelo (notebook 17): un método por segmento.

- **doméstico:** configuración A (notebook 06), elastic net sobre la escala relativa;
- **industrial y agroindustrial:** estacional ingenuo ajustado por días de venta.

Ninguna variable externa entró: no cumplieron la regla de adopción en ningún segmento
(experimento B, notebooks 08 a 16). Cambiar un método es una decisión de modelado: se
documenta y se vuelve a medir con el walk-forward (`pipeline_entrenamiento.py`).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.compose import TransformedTargetRegressor
from sklearn.linear_model import ElasticNet
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from lojagas.ml.modelos.baselines import EstacionalDias, EstacionalIngenuo

SEMILLA = 42
DIAS_MES_MEDIO = 30.4375
NIVEL = "media_12"  # nivel del último año cerrado: divide todo en la escala relativa
LAGS = (2, 3, 12)  # elegidos en el notebook 03 (autocorrelación por segmento)
ESTACION = ["mes_sin", "mes_cos", "mes_sin2", "mes_cos2"]
VARIABLES_A = [*(f"lag_{k}_rel" for k in LAGS), "media_3_rel", "dias_rel", *ESTACION]

# Columnas de la zona Feature que usa cualquiera de los métodos. Una fila sin alguna de
# ellas no entra al entrenamiento ni se predice: así todos los métodos se comparan sobre
# los mismos meses, como en los notebooks.
COLUMNAS = [
    "segmento",
    *(f"lag_{k}" for k in LAGS),
    "media_3",
    NIVEL,
    "dias_venta",
    "estacional_dias",
    *ESTACION,
]


def escala_relativa(X: pd.DataFrame) -> pd.DataFrame:
    """Variables de A: rezagos y media de 3 meses divididos por el nivel del último año
    cerrado, y los días de venta divididos por los de un mes medio. Así los segmentos quedan
    comparables y el target es estable aunque la serie tenga tendencia."""
    nivel = X[NIVEL].astype(float)
    rel = pd.DataFrame(
        {f"{c}_rel": X[c] / nivel for c in [*(f"lag_{k}" for k in LAGS), "media_3"]},
        index=X.index,
    )
    rel["dias_rel"] = X["dias_venta"] / DIAS_MES_MEDIO
    rel[ESTACION] = X[ESTACION]
    return rel[VARIABLES_A].astype(float)


class ElasticNetRelativo(RegressorMixin, BaseEstimator):
    """Configuración A del notebook 06, sin ajuste de hiperparámetros (los del catálogo).

    Se ajusta y predice en toneladas; por dentro, el target es toneladas / nivel y las
    variables, las de `escala_relativa`. Variables y target se estandarizan: sin eso, el
    alpha del catálogo anula todos los coeficientes en escala relativa.
    """

    def __init__(self, alpha: float = 0.1, l1_ratio: float = 0.5):
        self.alpha = alpha
        self.l1_ratio = l1_ratio

    def fit(self, X: pd.DataFrame, y):
        regresor = make_pipeline(
            StandardScaler(),
            ElasticNet(alpha=self.alpha, l1_ratio=self.l1_ratio, random_state=SEMILLA),
        )
        self.modelo_ = TransformedTargetRegressor(regressor=regresor, transformer=StandardScaler())
        self.modelo_.fit(escala_relativa(X), np.asarray(y, float) / X[NIVEL].to_numpy(float))
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return self.modelo_.predict(escala_relativa(X)) * X[NIVEL].to_numpy(float)

    def contribuciones(self, X: pd.DataFrame) -> pd.DataFrame:
        """Valores SHAP en toneladas: cuánto aleja cada variable la predicción de la del mes
        promedio del entrenamiento. En un modelo lineal son exactos (coeficiente por
        desviación de la media), así que no hace falta la librería shap."""
        escalador, red = self.modelo_.regressor_[0], self.modelo_.regressor_[-1]
        pesos = red.coef_ / escalador.scale_ * self.modelo_.transformer_.scale_[0]
        relativas = (escala_relativa(X) - escalador.mean_) * pesos
        return relativas.mul(X[NIVEL].to_numpy(float), axis=0)


METODOS = {
    "elastic_net_relativo": ElasticNetRelativo,
    "estacional_dias": EstacionalDias,
    "estacional_ingenuo": EstacionalIngenuo,
}

CONGELADA = {
    "domestico": "elastic_net_relativo",
    "industrial": "estacional_dias",
    "agroindustrial": "estacional_dias",
}


class PorSegmento(RegressorMixin, BaseEstimator):
    """Un estimador por segmento, entrenado solo con las filas de su segmento.

    Recibe y devuelve toneladas. `X` lleva la columna `segmento` y las de `COLUMNAS`. Un
    segmento sin método detiene el ajuste: si aparece uno nuevo, primero hay que decidir
    cómo se predice. `por_defecto` aplica un mismo método a todos (las referencias).
    """

    def __init__(self, metodos: dict[str, str] | None = None, por_defecto: str | None = None):
        self.metodos = metodos
        self.por_defecto = por_defecto

    def metodo(self, segmento: str) -> str:
        metodo = (self.metodos or {}).get(segmento, self.por_defecto)
        if metodo is None:
            raise ValueError(f"El segmento '{segmento}' no tiene método asignado")
        return metodo

    def fit(self, X: pd.DataFrame, y):
        y = np.asarray(y, float)
        self.estimadores_ = {
            segmento: METODOS[self.metodo(segmento)]().fit(X.iloc[filas], y[filas])
            for segmento, filas in X.groupby("segmento").indices.items()
        }
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        pred = np.full(len(X), np.nan)
        for segmento, filas in X.groupby("segmento").indices.items():
            if segmento not in self.estimadores_:
                raise ValueError(f"El modelo no se entrenó para el segmento '{segmento}'")
            pred[filas] = self.estimadores_[segmento].predict(X.iloc[filas])
        return pred


# Clases propias que MLflow puede reconstruir al cargar el modelo. MLflow guarda con skops,
# que no ejecuta código arbitrario como pickle, y por eso solo confía en las clases que se
# declaran al guardar (además de las de scikit-learn).
TIPOS_CONFIABLES = [f"{c.__module__}.{c.__qualname__}" for c in (PorSegmento, *METODOS.values())]
