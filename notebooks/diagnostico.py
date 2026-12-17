"""Diagnóstico del modelo del experimento A (notebook 22).

Exploración, no código de producción. Responde a la revisión de la supervisora sobre la
configuración A (Elastic Net, un modelo por segmento, escala relativa): demanda real frente a
predicha, error de entrenamiento frente al de prueba (sobreajuste), búsqueda en rejilla de
hiperparámetros, otros métodos de escalado y normalidad de los datos y de los residuos.

**Reglas, declaradas el 16 de diciembre de 2026, antes de correr:**

- **Nivel de significancia:** α = 0,05. Cuando se comparan k alternativas contra la misma
  referencia, cada una debe tener p < 0,05 / k (Bonferroni).
- **Umbral de error:** el criterio del documento de tesis, MAPE < 10 % por segmento.
- **Sobreajuste (descriptivo):** se compara el WAPE de los meses de entrenamiento de cada
  partición con el error del mes de prueba. Se lee como sobreajuste una razón prueba /
  entrenamiento mayor que 2 en el doméstico, o una curva de validación en la que el error de
  prueba baja al regularizar más que el α del catálogo (0,1).
- **Búsqueda en rejilla:** reemplaza a los parámetros fijos solo si, en el doméstico y en el
  total, baja el WAPE en los 21 meses y en los 7 de confirmación, y el Wilcoxon del doméstico
  da p < 0,05.
- **Escalado y transformaciones:** seis alternativas al escalado actual; una se adopta solo si
  baja el WAPE del doméstico en los 21 meses y en los 7 de confirmación con p < 0,05 / 6.
- **Normalidad (descriptiva):** Shapiro-Wilk con α = 0,05; no decide nada del modelo.
"""

from __future__ import annotations

import warnings

import exp_a
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.compose import TransformedTargetRegressor
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import ElasticNet
from sklearn.model_selection import GridSearchCV
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import MinMaxScaler, PowerTransformer, RobustScaler, StandardScaler

from lojagas.ml import metricas
from lojagas.ml.walk_forward import particiones

A = ("elastic_net", "por_segmento", "relativa")
ACTUAL = exp_a.REFERENCIA  # estacional ingenuo: el método actual de Lojagas
AJUSTADO = ("estacional_dias", "referencia", "toneladas")
ALFA = 0.05
UMBRAL_MAPE = 10.0
MESES_CONFIRMACION = 7
ALFA_CATALOGO, L1_CATALOGO = 0.1, 0.5
REJILLA = {
    "regressor__elasticnet__alpha": [0.001, 0.003, 0.01, 0.03, 0.1, 0.3, 1.0],
    "regressor__elasticnet__l1_ratio": [0.1, 0.3, 0.5, 0.7, 0.9],
}
CURVA_ALFAS = (0.001, 0.003, 0.01, 0.03, 0.1, 0.3, 1.0, 3.0)
PLIEGUES_INTERNOS = 4

ESCALADORES = {
    "estandar": StandardScaler,  # el actual: media 0, desvío 1
    "minmax": MinMaxScaler,  # rango 0 a 1
    "robusto": RobustScaler,  # mediana y rango intercuartil
    "yeo_johnson": PowerTransformer,  # lleva cada variable hacia una normal
    "ninguno": None,
}

warnings.filterwarnings("ignore", category=ConvergenceWarning)


# --- Modelos -------------------------------------------------------------------------------


def elastic_net(
    escalador: str = "estandar",
    objetivo: str = "estandar",
    alpha: float = ALFA_CATALOGO,
    l1_ratio: float = L1_CATALOGO,
):
    """Elastic Net de la configuración A con el escalado de variables y del objetivo dados.

    Con escalador y objetivo «estandar» y los parámetros del catálogo es exactamente el modelo
    del experimento A.
    """
    clase = ESCALADORES[escalador]
    pasos = [clase()] if clase is not None else []
    modelo = make_pipeline(
        *pasos, ElasticNet(alpha=alpha, l1_ratio=l1_ratio, random_state=exp_a.SEMILLA)
    )
    if objetivo == "estandar":
        return TransformedTargetRegressor(regressor=modelo, transformer=StandardScaler())
    if objetivo == "ninguno":
        return modelo
    if objetivo == "log":
        interno = TransformedTargetRegressor(regressor=modelo, transformer=StandardScaler())
        return TransformedTargetRegressor(regressor=interno, func=np.log, inverse_func=np.exp)
    if objetivo == "yeo_johnson":
        return TransformedTargetRegressor(regressor=modelo, transformer=PowerTransformer())
    raise ValueError(f"Objetivo inválido: {objetivo}")


VARIANTES = {  # nombre: (escalador de variables, transformación del objetivo)
    "A (estándar, actual)": ("estandar", "estandar"),
    "Min-max": ("minmax", "estandar"),
    "Robusto": ("robusto", "estandar"),
    "Yeo-Johnson en variables": ("yeo_johnson", "estandar"),
    "Sin escalar": ("ninguno", "ninguno"),
    "Log del objetivo": ("estandar", "log"),
    "Yeo-Johnson del objetivo": ("estandar", "yeo_johnson"),
}


# --- Datos y walk-forward con error de entrenamiento ----------------------------------------


def cargar_datos() -> pd.DataFrame:
    return exp_a.tabla_modelado(exp_a.cargar_serie())


def walk_forward(
    datos: pd.DataFrame, fabrica, nombre: str, *, escala: str = "relativa"
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Como `exp_a.evaluar` (un modelo por segmento), pero guarda también el error de
    entrenamiento de cada partición. Devuelve las predicciones de prueba y una fila por
    partición y segmento con el WAPE de sus meses de entrenamiento (en toneladas)."""
    features = exp_a.variables(escala)
    X, objetivo, factor = exp_a.matrices(datos, features, "por_segmento", escala)
    segmentos = datos["segmento"].to_numpy()
    toneladas = datos["toneladas"].to_numpy()
    a_toneladas = factor.to_numpy()
    partes, entrenamiento = [], []
    folds = exp_a.particiones(datos["mes"], exp_a.MIN_ENTRENAMIENTO, horizonte=exp_a.HORIZONTE)
    for fold, (tr, te) in enumerate(folds):
        pred = pd.Series(np.nan, index=te)
        for grupo, g_te in exp_a.grupos(segmentos, te, "por_segmento"):
            g_tr = tr[segmentos[tr] == grupo]
            modelo = fabrica()
            modelo.fit(X.iloc[g_tr], objetivo.iloc[g_tr])
            pred[g_te] = modelo.predict(X.iloc[g_te])
            ajuste = modelo.predict(X.iloc[g_tr]) * a_toneladas[g_tr]
            entrenamiento.append(
                {
                    "fold": fold,
                    "mes": datos["mes"].iloc[g_te].iloc[0],
                    "segmento": grupo,
                    "meses_entrenamiento": len(g_tr),
                    "wape_entrenamiento": metricas.wape(toneladas[g_tr], ajuste),
                }
            )
        partes.append(exp_a._filas(datos, fold, tr, te, pred.to_numpy() * a_toneladas[te]))
    pred = exp_a._etiquetar(pd.concat(partes, ignore_index=True), nombre, "por_segmento", escala)
    return pred, pd.DataFrame(entrenamiento).assign(modelo=nombre)


def referencias(datos: pd.DataFrame) -> pd.DataFrame:
    """Método actual y método ajustado por días, con las mismas particiones."""
    ref = exp_a.evaluar_referencias(datos)
    return ref[ref["modelo"].isin([ACTUAL[0], AJUSTADO[0]])]


# --- Métricas y criterios ----------------------------------------------------------------


def _de(pred: pd.DataFrame, clave: tuple) -> pd.DataFrame:
    m = pd.Series(True, index=pred.index)
    for col, valor in zip(exp_a.CLAVES, clave, strict=True):
        m &= pred[col] == valor
    return pred[m]


def con_total(g: pd.DataFrame) -> pd.DataFrame:
    total = g.groupby("mes")[["y", "pred"]].sum().assign(segmento="TOTAL").reset_index()
    return pd.concat([g[["mes", "segmento", "y", "pred"]], total], ignore_index=True)


def meses_confirmacion(pred: pd.DataFrame) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(np.sort(pred["mes"].unique())[-MESES_CONFIRMACION:])


def criterios(pred: pd.DataFrame, claves: list[tuple], referencia: tuple = ACTUAL) -> pd.DataFrame:
    """WAPE y MAPE por segmento (21 meses y confirmación), umbral del MAPE y Wilcoxon contra
    la referencia, con el α que corresponde (Bonferroni por el número de claves comparadas)."""
    conf = meses_confirmacion(pred)
    comparadas = [c for c in claves if c != referencia]
    alfa = ALFA / max(len(comparadas), 1)
    filas = []
    for clave in claves:
        g = con_total(_de(pred, clave))
        p = None
        if clave != referencia:
            p = exp_a.prueba_pareada(pred, clave, referencia)["p_wilcoxon"]
        for segmento, s in g.groupby("segmento", sort=False):
            c = s[s["mes"].isin(conf)]
            fila = {
                "configuracion": " · ".join(clave),
                "segmento": segmento,
                "wape": metricas.wape(s["y"], s["pred"]),
                "mape": metricas.mape(s["y"], s["pred"]),
                "wape_confirmacion": metricas.wape(c["y"], c["pred"]),
                f"mape<{UMBRAL_MAPE:g}%": metricas.mape(s["y"], s["pred"]) < UMBRAL_MAPE,
            }
            if p is not None:
                fila["p_wilcoxon"] = p.get(segmento, np.nan)
                fila["alfa"] = alfa
                fila["significativo"] = fila["p_wilcoxon"] < alfa
            filas.append(fila)
    return pd.DataFrame(filas).set_index(["configuracion", "segmento"]).round(4)


def error_mensual(pred: pd.DataFrame, clave: tuple) -> pd.DataFrame:
    """Error porcentual de cada mes y segmento (positivo = pronosticó de más)."""
    g = con_total(_de(pred, clave))
    g["error_pct"] = (g["pred"] - g["y"]) / g["y"] * 100
    return g


# --- Sobreajuste ---------------------------------------------------------------------------


def sobreajuste(pred: pd.DataFrame, entrenamiento: pd.DataFrame, clave: tuple) -> pd.DataFrame:
    """Por segmento: WAPE medio de entrenamiento frente al WAPE de prueba (21 meses)."""
    prueba = _de(pred, clave)
    ent = entrenamiento[entrenamiento["modelo"] == clave[0]]
    filas = []
    for segmento, g in prueba.groupby("segmento"):
        e = ent[ent["segmento"] == segmento]
        w_pr = metricas.wape(g["y"], g["pred"])
        w_en = float(e["wape_entrenamiento"].mean())
        filas.append(
            {
                "segmento": segmento,
                "wape_entrenamiento": w_en,
                "wape_prueba": w_pr,
                "razon_prueba_entrenamiento": w_pr / w_en if w_en > 0 else np.inf,
            }
        )
    return pd.DataFrame(filas).set_index("segmento").round(3)


def curva_validacion(datos: pd.DataFrame, alfas=CURVA_ALFAS) -> pd.DataFrame:
    """WAPE de entrenamiento y de prueba del doméstico y macro al variar α (l1_ratio fijo)."""
    filas = []
    for alfa in alfas:
        pred, ent = walk_forward(datos, lambda a=alfa: elastic_net(alpha=a), f"alpha={alfa:g}")
        for segmento, g in pred.groupby("segmento"):
            e = ent[ent["segmento"] == segmento]
            filas.append(
                {
                    "alpha": alfa,
                    "segmento": segmento,
                    "entrenamiento": float(e["wape_entrenamiento"].mean()),
                    "prueba": metricas.wape(g["y"], g["pred"]),
                }
            )
    return pd.DataFrame(filas)


# --- Búsqueda en rejilla -------------------------------------------------------------------


def busqueda_rejilla(datos: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Walk-forward en el que, en cada partición y segmento, GridSearchCV elige α y l1_ratio
    con una validación interna también walk-forward (mismo horizonte, 4 pliegues), usando solo
    los meses de entrenamiento de esa partición. Criterio interno: error absoluto medio en la
    escala del objetivo (relativa)."""
    escala = A[2]
    X, objetivo, factor = exp_a.matrices(datos, exp_a.variables(escala), "por_segmento", escala)
    segmentos = datos["segmento"].to_numpy()
    partes, elegidos = [], []
    folds = exp_a.particiones(datos["mes"], exp_a.MIN_ENTRENAMIENTO, horizonte=exp_a.HORIZONTE)
    for fold, (tr, te) in enumerate(folds):
        pred = pd.Series(np.nan, index=te)
        for grupo, g_te in exp_a.grupos(segmentos, te, "por_segmento"):
            g_tr = tr[segmentos[tr] == grupo]
            meses = datos["mes"].iloc[g_tr]
            minimo = meses.nunique() - PLIEGUES_INTERNOS - (exp_a.HORIZONTE - 1)
            cv = list(particiones(meses, minimo, horizonte=exp_a.HORIZONTE))
            busqueda = GridSearchCV(
                elastic_net(), REJILLA, cv=cv, scoring="neg_mean_absolute_error", n_jobs=1
            )
            busqueda.fit(X.iloc[g_tr], objetivo.iloc[g_tr])
            pred[g_te] = busqueda.predict(X.iloc[g_te])
            mejor = busqueda.best_params_
            elegidos.append(
                {
                    "fold": fold,
                    "segmento": grupo,
                    "alpha": mejor["regressor__elasticnet__alpha"],
                    "l1_ratio": mejor["regressor__elasticnet__l1_ratio"],
                }
            )
        partes.append(exp_a._filas(datos, fold, tr, te, pred.to_numpy() * factor.to_numpy()[te]))
    salida = exp_a._etiquetar(
        pd.concat(partes, ignore_index=True), "elastic_net+rejilla", "por_segmento", escala
    )
    return salida, pd.DataFrame(elegidos)


def optuna_del_06() -> pd.DataFrame | None:
    """Predicciones del ajuste con Optuna que guardó el notebook 06, si existen."""
    from lojagas.comun import lakehouse

    raiz = exp_a.raiz_lakehouse()
    if not lakehouse.ruta_tabla(raiz, "predicciones", exp_a.TABLA_AJUSTE).exists():
        return None
    t = lakehouse.leer(raiz, "predicciones", exp_a.TABLA_AJUSTE)
    t = t[(t["modelo"] == "elastic_net+ajuste") & (t["modo"] == A[1]) & (t["escala"] == A[2])]
    if t.empty:
        return None
    t = t.assign(modelo="elastic_net+optuna", mes=pd.to_datetime(t["mes"]))
    return t[["modelo", "modo", "escala", "fold", "mes", "segmento", "y", "pred"]]


def decidir(pred: pd.DataFrame, clave: tuple, base: tuple, alfa: float) -> dict:
    """Datos de la regla de adopción frente a `base`: WAPE del doméstico y del total en los 21
    meses y en confirmación, y Wilcoxon del doméstico. La regla de cada sección dice cuáles
    criterios exige."""
    conf = meses_confirmacion(pred)
    filas = {}
    for c in (clave, base):
        g = con_total(_de(pred, c))
        filas[c] = {
            seg: (metricas.wape(s["y"], s["pred"]), metricas.wape(*_conf(s, conf)))
            for seg, s in g.groupby("segmento")
        }
    p = float(exp_a.prueba_pareada(pred, clave, base).loc["domestico", "p_wilcoxon"])
    return {
        "dom_21": (round(filas[clave]["domestico"][0], 3), round(filas[base]["domestico"][0], 3)),
        "dom_conf": (round(filas[clave]["domestico"][1], 3), round(filas[base]["domestico"][1], 3)),
        "total_21": (round(filas[clave]["TOTAL"][0], 3), round(filas[base]["TOTAL"][0], 3)),
        "total_conf": (round(filas[clave]["TOTAL"][1], 3), round(filas[base]["TOTAL"][1], 3)),
        "p_domestico": round(p, 4),
        "alfa": alfa,
        "baja_21": filas[clave]["domestico"][0] < filas[base]["domestico"][0],
        "baja_conf": filas[clave]["domestico"][1] < filas[base]["domestico"][1],
        "baja_total_21": filas[clave]["TOTAL"][0] < filas[base]["TOTAL"][0],
        "baja_total_conf": filas[clave]["TOTAL"][1] < filas[base]["TOTAL"][1],
        "significativo": p < alfa,
    }


def _conf(s: pd.DataFrame, conf) -> tuple[pd.Series, pd.Series]:
    c = s[s["mes"].isin(conf)]
    return c["y"], c["pred"]


# --- Escalado y normalidad -----------------------------------------------------------------


def evaluar_variantes(datos: pd.DataFrame) -> pd.DataFrame:
    partes = []
    for nombre, (esc, obj) in VARIANTES.items():
        pred, _ = walk_forward(datos, lambda e=esc, o=obj: elastic_net(e, o), nombre)
        partes.append(pred)
    return pd.concat(partes, ignore_index=True)


def shapiro_variables(datos: pd.DataFrame) -> pd.DataFrame:
    """Shapiro-Wilk del objetivo y de las variables de historia de A, por segmento. Las de
    calendario (seno, coseno, días de venta) son deterministas: su forma no es aleatoria."""
    cols = ["y_rel", *(c for c in exp_a.variables(A[2]) if c.startswith(("lag_", "media_")))]
    filas = []
    for segmento, g in datos.groupby("segmento"):
        for col in cols:
            x = g[col].dropna().to_numpy(dtype=float)
            if np.ptp(x) == 0:
                continue
            p = stats.shapiro(x).pvalue
            filas.append(
                {
                    "segmento": segmento,
                    "variable": col,
                    "n": len(x),
                    "asimetria": stats.skew(x),
                    "p_shapiro": p,
                    "normal_a_0.05": p >= ALFA,
                }
            )
    return pd.DataFrame(filas).round(3)


def residuos(pred: pd.DataFrame, clave: tuple = A) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Residuos de prueba en % (real − predicho) y su Shapiro-Wilk por segmento."""
    g = con_total(_de(pred, clave))
    g["residuo_pct"] = (g["y"] - g["pred"]) / g["y"] * 100
    filas = []
    for segmento, s in g.groupby("segmento", sort=False):
        r = s["residuo_pct"].to_numpy()
        filas.append(
            {
                "segmento": segmento,
                "n": len(r),
                "media": r.mean(),
                "desvio": r.std(ddof=1),
                "asimetria": stats.skew(r),
                "p_shapiro": stats.shapiro(r).pvalue,
                "normal_a_0.05": stats.shapiro(r).pvalue >= ALFA,
                "p_media_cero": stats.ttest_1samp(r, 0).pvalue,
            }
        )
    return g, pd.DataFrame(filas).set_index("segmento").round(3)
