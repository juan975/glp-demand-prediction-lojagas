"""Sensibilidad de la validación walk-forward (notebook 19).

Exploración, no código de producción. Las conclusiones del experimento salen de un
walk-forward con ventana expansiva, mínimo 12 meses de entrenamiento y horizonte 2 (21 meses
de prueba). Aquí se cambia el diseño de esa validación para ver si las conclusiones dependen de
él:

1. **Mínimo de meses de entrenamiento:** 12, 15, 18 y 21 (quedan 21, 18, 15 y 12 meses de
   prueba).
2. **Ventana deslizante:** entrenar solo con los últimos 12 o 18 meses cerrados en lugar de
   toda la historia.
3. **Ventanas móviles de prueba:** el error en cada bloque de 7 meses seguidos, para ver cuándo
   gana cada método.

Se mira la configuración congelada (A en el doméstico; estacional ajustado por días en el
industrial y el agroindustrial) y su alternativa principal (estacional ajustado en todo).
Los métodos sin aprendizaje no cambian con el entrenamiento: solo cambian los meses evaluados.

**Regla de privacidad:** solo la serie agregada por mes y segmento.
"""

from __future__ import annotations

from contextlib import contextmanager

import exp_a
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

FAMILIA, MODO, ESCALA = "elastic_net", "por_segmento", "relativa"  # la A del notebook 06
A = "A"
ESTACIONAL = "estacional_dias"
CONGELADA = {"agroindustrial": ESTACIONAL, "domestico": A, "industrial": ESTACIONAL}

# (nombre, mínimo de meses de entrenamiento, ventana deslizante en meses o None = expansiva)
ESCENARIOS = [
    ("expansiva · mín. 12 (actual)", 12, None),
    ("expansiva · mín. 15", 15, None),
    ("expansiva · mín. 18", 18, None),
    ("expansiva · mín. 21", 21, None),
    ("deslizante 12 meses", 12, 12),
    ("deslizante 18 meses", 18, 18),
]


@contextmanager
def ventana_deslizante(meses: int | None):
    """Mientras dura, el walk-forward de `exp_a` entrena solo con los últimos `meses` meses
    cerrados de cada partición. Con `None` no cambia nada (ventana expansiva)."""
    if meses is None:
        yield
        return
    original = exp_a.particiones

    def recortadas(fechas, min_entrenamiento, *, horizonte, **kwargs):
        valores = pd.to_datetime(fechas).to_numpy()
        for tr, te in original(fechas, min_entrenamiento, horizonte=horizonte, **kwargs):
            ultimos = np.sort(np.unique(valores[tr]))[-meses:]
            yield tr[np.isin(valores[tr], ultimos)], te

    exp_a.particiones = recortadas
    try:
        yield
    finally:
        exp_a.particiones = original


def correr(datos: pd.DataFrame, minimo: int, ventana: int | None) -> pd.DataFrame:
    """A y el estacional ajustado por segmento, más las dos combinaciones, en un escenario.
    Columnas: modelo, mes, segmento, y, pred."""
    with ventana_deslizante(ventana):
        a = exp_a.evaluar(FAMILIA, datos, modo=MODO, escala=ESCALA, min_entrenamiento=minimo)
    refs = exp_a.evaluar_referencias(datos, min_entrenamiento=minimo)
    base = pd.concat([a.assign(modelo=A), refs[refs["modelo"] == ESTACIONAL]], ignore_index=True)[
        ["modelo", "mes", "segmento", "y", "pred"]
    ]
    congelada = base[base["modelo"] == base["segmento"].map(CONGELADA)].assign(modelo="congelada")
    return pd.concat([base, congelada], ignore_index=True)


def todos(datos: pd.DataFrame) -> pd.DataFrame:
    partes = [
        correr(datos, minimo, ventana).assign(escenario=nombre)
        for nombre, minimo, ventana in ESCENARIOS
    ]
    return pd.concat(partes, ignore_index=True)


def _wape(g: pd.DataFrame) -> float:
    return float((g["pred"] - g["y"]).abs().sum() / g["y"].sum() * 100)


def _mape(g: pd.DataFrame) -> float:
    return float(((g["pred"] - g["y"]).abs() / g["y"]).mean() * 100)


def _total(g: pd.DataFrame) -> pd.DataFrame:
    return g.groupby("mes", as_index=False)[["y", "pred"]].sum()


def _selector(g: pd.DataFrame):
    def sel(modelo: str, segmento: str | None = None) -> pd.DataFrame:
        filtro = g["modelo"] == modelo
        if segmento is not None:
            filtro &= g["segmento"] == segmento
        return g[filtro]

    return sel


def resumen(pred: pd.DataFrame, desde: pd.Timestamp | None = None) -> pd.DataFrame:
    """Una fila por escenario: meses de prueba, WAPE del doméstico con A y con el estacional,
    mejora de A y su Wilcoxon, error de los otros segmentos y del total."""
    g0 = pred if desde is None else pred[pred["mes"] >= desde]
    filas = []
    for nombre, _, _ in ESCENARIOS:
        g = g0[g0["escenario"] == nombre]
        if g.empty:
            continue
        dom = g[g["segmento"] == "domestico"].pivot_table(
            index="mes", columns="modelo", values=["y", "pred"]
        )
        err_a = (dom[("pred", A)] - dom[("y", A)]).abs()
        err_e = (dom[("pred", ESTACIONAL)] - dom[("y", ESTACIONAL)]).abs()
        dif = err_e - err_a
        sel = _selector(g)
        filas.append(
            {
                "escenario": nombre,
                "meses": g["mes"].nunique(),
                "desde": g["mes"].min().strftime("%Y-%m"),
                "dom_A": _wape(sel(A, "domestico")),
                "dom_estacional": _wape(sel(ESTACIONAL, "domestico")),
                "mejora_A_%": (err_e.sum() - err_a.sum()) / err_e.sum() * 100,
                "meses_gana_A": int((dif > 0).sum()),
                "p_wilcoxon": wilcoxon(dif).pvalue if (dif != 0).any() else np.nan,
                "industrial": _wape(sel(ESTACIONAL, "industrial")),
                "agro": _wape(sel(ESTACIONAL, "agroindustrial")),
                "agro_mape": _mape(sel(ESTACIONAL, "agroindustrial")),
                "total_congelada": _wape(_total(sel("congelada"))),
                "total_estacional": _wape(_total(sel(ESTACIONAL))),
            }
        )
    return pd.DataFrame(filas).set_index("escenario")


def ventanas_moviles(pred: pd.DataFrame, escenario: str, largo: int = 7) -> pd.DataFrame:
    """WAPE en cada bloque de `largo` meses de prueba seguidos (índice = último mes)."""
    g = pred[pred["escenario"] == escenario]
    meses = np.sort(g["mes"].unique())
    filas = []
    for i in range(largo - 1, len(meses)):
        bloque = g[g["mes"].isin(meses[i - largo + 1 : i + 1])]
        dom = bloque[bloque["segmento"] == "domestico"]
        filas.append(
            {
                "hasta": pd.Timestamp(meses[i]),
                "dom_A": _wape(dom[dom["modelo"] == A]),
                "dom_estacional": _wape(dom[dom["modelo"] == ESTACIONAL]),
                "total_congelada": _wape(_total(bloque[bloque["modelo"] == "congelada"])),
                "total_estacional": _wape(_total(bloque[bloque["modelo"] == ESTACIONAL])),
            }
        )
    return pd.DataFrame(filas).set_index("hasta")
