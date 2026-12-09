"""Evaluación final de la configuración congelada: error mensual y anual (notebook 17).

Exploración, no código de producción. Cierra el experimento con la configuración que quedó
después de los notebooks 06 a 16, sin variables externas:

- **doméstico:** configuración A (elastic_net, un modelo por segmento, escala relativa;
  notebook 06);
- **industrial y agroindustrial:** estacional ajustado por días de venta (notebook 06).

**Mensual.** El mismo walk-forward de todos los notebooks (horizonte 2, 21 meses de prueba):
WAPE y MAPE por segmento y del total, frente al criterio del documento (MAPE < 10 %, I-13), y
la alternativa de usar el estacional ajustado en los tres segmentos, que en los 7 últimos meses
le ganó a A en el doméstico.

**Anual.** El objetivo general pide predecir ventas mensuales **y anuales**. Se mide de dos
formas:

1. **Suma de los pronósticos mensuales** del walk-forward por año calendario. Es lo que
   Lojagas tendría al final del año sumando lo que el sistema pronosticó mes a mes, cada mes
   con dos meses de anticipación.
2. **Pronóstico anual anticipado** (ex ante): con los datos cerrados hasta diciembre del año
   anterior, los doce meses del año siguiente de una vez, para planificar el año. A está
   entrenado para horizonte 2 y no se usa aquí; se comparan tres métodos sin aprendizaje que
   sirven para cualquier horizonte hasta 12 meses: el año anterior tal cual, el año anterior
   ajustado por días de venta y el perfil estacional promedio (notebook 14) escalado al nivel
   del último año cerrado.

**Regla de privacidad:** solo la serie agregada por mes y segmento.
"""

from __future__ import annotations

import exp_a
import numpy as np
import pandas as pd

FAMILIA, MODO, ESCALA = "elastic_net", "por_segmento", "relativa"  # la A del notebook 06
A = "A"
ESTACIONAL = "estacional_dias"
CONGELADA = {"agroindustrial": ESTACIONAL, "domestico": A, "industrial": ESTACIONAL}
UMBRAL_MAPE = 10.0
MESES_CONFIRMACION = 7
ANIOS_PERFIL = 3

ANTERIOR = "año anterior"
ANTERIOR_DIAS = "año anterior ajustado por días"
PERFIL = "perfil estacional promedio"
METODOS_ANUALES = (ANTERIOR, ANTERIOR_DIAS, PERFIL)


# --- Mensual -----------------------------------------------------------------------------


def mensual(datos: pd.DataFrame) -> pd.DataFrame:
    """Walk-forward de A y de las referencias, más las dos combinaciones por segmento:
    la congelada y el estacional ajustado en los tres segmentos. Columnas: modelo, mes,
    segmento, y, pred."""
    refs = exp_a.evaluar_referencias(datos)
    a = exp_a.evaluar(FAMILIA, datos, modo=MODO, escala=ESCALA).assign(modelo=A)
    base = pd.concat([refs, a], ignore_index=True)[["modelo", "mes", "segmento", "y", "pred"]]
    partes = [base]
    for nombre, regla in (
        ("configuración congelada", CONGELADA),
        ("estacional ajustado en todo", dict.fromkeys(CONGELADA, ESTACIONAL)),
    ):
        elegido = base["segmento"].map(regla)
        partes.append(base[base["modelo"] == elegido].assign(modelo=nombre))
    return pd.concat(partes, ignore_index=True)


def _wape(y: pd.Series, p: pd.Series) -> float:
    return float((p - y).abs().sum() / y.sum() * 100)


def _mape(y: pd.Series, p: pd.Series) -> float:
    return float(((p - y).abs() / y).mean() * 100)


def tabla_mensual(pred: pd.DataFrame, desde: pd.Timestamp | None = None) -> pd.DataFrame:
    """WAPE y MAPE por segmento y del total (suma de segmentos por mes) de cada modelo."""
    g = pred if desde is None else pred[pred["mes"] >= desde]
    filas = []
    for modelo, gm in g.groupby("modelo"):
        partes = {s: gs for s, gs in gm.groupby("segmento")}
        partes["TOTAL"] = gm.groupby("mes")[["y", "pred"]].sum()
        for seg, gs in partes.items():
            filas.append(
                {
                    "modelo": modelo,
                    "segmento": seg,
                    "wape": _wape(gs["y"], gs["pred"]),
                    "mape": _mape(gs["y"], gs["pred"]),
                    "meses": len(gs),
                }
            )
    out = pd.DataFrame(filas)
    out["cumple_mape_10"] = out["mape"] < UMBRAL_MAPE
    return out.set_index(["modelo", "segmento"]).sort_index()


def corte_confirmacion(pred: pd.DataFrame, meses: int = MESES_CONFIRMACION) -> pd.Timestamp:
    unicos = np.sort(pred["mes"].unique())
    return pd.Timestamp(unicos[len(unicos) - meses])


# --- Anual: suma de los pronósticos mensuales --------------------------------------------


def anual_desde_mensual(pred: pd.DataFrame, modelos: list[str]) -> pd.DataFrame:
    """Por año calendario y segmento (y total): toneladas reales, suma de los pronósticos
    mensuales y error de la suma en %. Indica cuántos meses del año entran en la prueba."""
    g = pred[pred["modelo"].isin(modelos)].assign(anio=lambda d: d["mes"].dt.year)
    total = g.groupby(["modelo", "anio", "mes"])[["y", "pred"]].sum().reset_index()
    g = pd.concat([g, total.assign(segmento="TOTAL")], ignore_index=True)
    out = g.groupby(["anio", "segmento", "modelo"]).agg(
        meses=("mes", "nunique"), real=("y", "sum"), pronostico=("pred", "sum")
    )
    out["error_%"] = (out["pronostico"] - out["real"]) / out["real"] * 100
    return out


# --- Anual: pronóstico anticipado (ex ante) ----------------------------------------------


def anual_ex_ante(serie: pd.DataFrame, anio: int) -> pd.DataFrame:
    """Los doce meses de `anio` pronosticados con los datos cerrados hasta diciembre de
    `anio - 1`. Solo los meses de `anio` que ya tienen ventas reales. Columnas: modelo, mes,
    segmento, y, pred."""
    cierre = pd.Timestamp(year=anio - 1, month=12, day=1)
    filas = []
    for seg, g in serie.groupby("segmento"):
        g = g.sort_values("mes").set_index("mes")
        tasa = g["toneladas"] / g["dias_equiv"]  # ventas por día de venta
        # Índices históricos con la misma definición del notebook 14 (nivel conocido con
        # horizonte 2 al pronosticar cada mes); el nivel actual es el del año cerrado
        nivel_h = tasa.shift(exp_a.HORIZONTE).rolling(12).mean()
        indice = tasa / nivel_h
        anterior = g.loc[(g.index > cierre - pd.DateOffset(months=12)) & (g.index <= cierre)]
        if len(anterior) < 12:
            raise ValueError(f"{seg}: faltan meses de {anio - 1} para el pronóstico anual")
        nivel_actual = (anterior["toneladas"] / anterior["dias_equiv"]).mean()
        for mes in pd.date_range(f"{anio}-01-01", f"{anio}-12-01", freq="MS"):
            if mes not in g.index or pd.isna(g.loc[mes, "toneladas"]):
                continue
            hace_un_anio = mes - pd.DateOffset(years=1)
            dias = g.loc[mes, "dias_equiv"]
            previos = [mes - pd.DateOffset(years=k) for k in range(1, ANIOS_PERFIL + 1)]
            perfil = indice.reindex(previos).mean(skipna=True)
            ajustado = g.loc[hace_un_anio, "toneladas"] * dias / g.loc[hace_un_anio, "dias_equiv"]
            # Al inicio de la serie no hay ningún año anterior con nivel (enero de 2025 con
            # datos desde 2023): ahí el perfil se reemplaza por el año anterior ajustado
            sin_perfil = pd.isna(perfil)
            pred = {
                ANTERIOR: g.loc[hace_un_anio, "toneladas"],
                ANTERIOR_DIAS: ajustado,
                PERFIL: ajustado if sin_perfil else perfil * nivel_actual * dias,
            }
            for modelo, valor in pred.items():
                filas.append(
                    {
                        "modelo": modelo,
                        "mes": mes,
                        "segmento": seg,
                        "y": g.loc[mes, "toneladas"],
                        "pred": float(valor),
                        "perfil_reemplazado": bool(sin_perfil and modelo == PERFIL),
                    }
                )
    return pd.DataFrame(filas)


def resumen_ex_ante(serie: pd.DataFrame, anios: list[int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Para cada año: error de la suma anual y WAPE de los meses, por segmento y total."""
    partes = [anual_ex_ante(serie, anio).assign(anio=anio) for anio in anios]
    pred = pd.concat(partes, ignore_index=True)
    anual = anual_desde_mensual(pred, list(METODOS_ANUALES))
    reemplazos = pred[pred["perfil_reemplazado"]].groupby("anio")["mes"].nunique()
    anual.attrs["meses_sin_perfil"] = reemplazos.to_dict()
    wape = pd.concat(
        [
            tabla_mensual(pred[pred["anio"] == anio]).reset_index().assign(anio=anio)
            for anio in anios
        ],
        ignore_index=True,
    )
    mensual_ex_ante = wape.pivot_table(index=["anio", "segmento"], columns="modelo", values="wape")
    return anual, mensual_ex_ante
