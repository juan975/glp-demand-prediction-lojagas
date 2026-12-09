"""Utilidades del análisis de feriados del segmento doméstico (notebook 11).

Exploración, no código de producción. En el experimento B, contar cada feriado como un domingo
empeoró el pronóstico del doméstico (notebook 08). Lojagas lo explica: en feriado las ventas
de gas doméstico no bajan como un domingo, **suben** (más cocina en casa, reuniones, compras
para tener el cilindro lleno antes del feriado).

Con datos mensuales hay unos once feriados por año y no alcanza para medir su efecto. Con las
facturas diarias sí: cada feriado se compara con los días comunes del mismo día de la semana
de las semanas vecinas. Así se estima cuánto vende un feriado, y los días antes y después, en
relación con un día común (un "estudio de eventos").

Para que la prueba en el modelo sea limpia, los factores que entran al walk-forward se estiman
solo con los días anteriores al primer mes de prueba: los feriados de los meses de prueba no
participan en el cálculo de su propio efecto.

Privacidad: usa las líneas de Curated (seudonimizadas), pero solo las suma por día.
"""

from __future__ import annotations

from pathlib import Path

import exp_a
import numpy as np
import pandas as pd

from lojagas.comun import lakehouse
from lojagas.procesamiento.agregacion import (
    EXCLUIR,
    KG_POR_TONELADA,
    asignar_segmento,
    cargar_mapa_segmentos,
)
from lojagas.procesamiento.eventos import TIPO_FERIADO, dias_de_eventos

SEGMENTO = "domestico"
MAPA = Path("referencias/mapa_segmentos.csv")
VENTANA = (-7, 3)  # días relativos al feriado que se miran
VECINDAD = 28  # días a cada lado para buscar días comunes del mismo día de la semana
SEPARACION = 7  # los días comunes no pueden estar a menos de esto de un feriado
# Ventanas del efecto, fijadas antes de ver la prueba en el modelo
VISPERA = (-2, -1)
DESPUES = (1, 1)


# --- Datos -------------------------------------------------------------------------------


def _ruta_mapa() -> Path:
    return MAPA if MAPA.exists() else Path("..") / MAPA


def ventas_diarias(raiz: Path | None = None, segmento: str = SEGMENTO) -> pd.Series:
    """Toneladas facturadas por día (solo facturas, como los pesos de los días de la semana:
    una nota de crédito se emite el día en que se corrige, no el día en que se vendió)."""
    raiz = raiz or exp_a.raiz_lakehouse()
    lineas = lakehouse.leer(raiz, "curated", "ventas_lineas")
    df = lineas[(lineas["kg_glp"].fillna(0) > 0) & (lineas["move_type"] == "out_invoice")].copy()
    df["segmento"] = asignar_segmento(df, cargar_mapa_segmentos(_ruta_mapa()))
    df = df[(df["segmento"] != EXCLUIR) & (df["segmento"] == segmento)]
    dia = pd.to_datetime(df["fecha_factura"]).dt.normalize()
    diarias = (df["kg_glp"] / KG_POR_TONELADA).groupby(dia).sum()
    rango = pd.date_range(diarias.index.min(), diarias.index.max(), freq="D")
    return diarias.reindex(rango, fill_value=0.0).rename("toneladas")


def cargar_feriados(raiz: Path | None = None) -> pd.DatetimeIndex:
    raiz = raiz or exp_a.raiz_lakehouse()
    eventos = lakehouse.leer(raiz, "curated", "calendario_eventos")
    for c in ("fecha_inicio", "fecha_fin"):
        eventos[c] = pd.to_datetime(eventos[c])
    return dias_de_eventos(eventos, TIPO_FERIADO)


def bloques(feriados: pd.DatetimeIndex) -> list[pd.DatetimeIndex]:
    """Feriados agrupados en bloques de días seguidos (p. ej., lunes y martes de Carnaval)."""
    out, actual = [], []
    for d in sorted(feriados):
        if actual and (d - actual[-1]).days > 1:
            out.append(pd.DatetimeIndex(actual))
            actual = []
        actual.append(d)
    if actual:
        out.append(pd.DatetimeIndex(actual))
    return out


# --- Estudio de eventos ------------------------------------------------------------------


def _base(diarias: pd.Series, dia: pd.Timestamp, cerca_de_feriado: pd.Series) -> float:
    """Mediana de los días comunes del mismo día de la semana a ±VECINDAD días."""
    candidatos = pd.date_range(dia - pd.Timedelta(days=VECINDAD), dia + pd.Timedelta(days=VECINDAD))
    candidatos = candidatos[
        (candidatos.day_of_week == dia.day_of_week)
        & (candidatos != dia)
        & candidatos.isin(diarias.index)
    ]
    candidatos = candidatos[~cerca_de_feriado.reindex(candidatos, fill_value=True).to_numpy()]
    if len(candidatos) < 3:
        return np.nan
    return float(diarias.loc[candidatos].median())


def estudio_de_eventos(
    diarias: pd.Series,
    feriados: pd.DatetimeIndex,
    *,
    hasta: pd.Timestamp | None = None,
    ventana: tuple[int, int] = VENTANA,
) -> pd.DataFrame:
    """Una fila por bloque de feriados y día relativo: ventas del día / ventas de un día común
    del mismo día de la semana. El día relativo 0 es cada día del bloque; los negativos,
    antes del primer día; los positivos, después del último.

    Con `hasta`, solo bloques que terminan (con su ventana) antes de esa fecha.
    """
    cerca = pd.Series(False, index=diarias.index)
    for f in feriados:
        desde = f - pd.Timedelta(days=SEPARACION)
        cerca.loc[desde : f + pd.Timedelta(days=SEPARACION)] = True
    filas = []
    for b in bloques(feriados):
        inicio, fin = b.min(), b.max()
        if hasta is not None and fin + pd.Timedelta(days=ventana[1]) >= hasta:
            continue
        dias = [(inicio + pd.Timedelta(days=k), k) for k in range(ventana[0], 0)]
        dias += [(d, 0) for d in b]
        dias += [(fin + pd.Timedelta(days=k), k) for k in range(1, ventana[1] + 1)]
        for dia, k in dias:
            if dia not in diarias.index:
                continue
            base = _base(diarias, dia, cerca)
            if not base or np.isnan(base):
                continue
            filas.append(
                {
                    "bloque": f"{inicio:%Y-%m-%d}",
                    "dia": dia,
                    "relativo": k,
                    "dia_semana": dia.day_of_week,
                    "toneladas": diarias.loc[dia],
                    "base": base,
                    "razon": diarias.loc[dia] / base,
                }
            )
    return pd.DataFrame(filas)


def perfil(eventos: pd.DataFrame) -> pd.DataFrame:
    """Razón mediana frente a un día común por día relativo, con el rango intercuartílico."""
    g = eventos.groupby("relativo")["razon"]
    return pd.DataFrame(
        {
            "razon_mediana": g.median(),
            "p25": g.quantile(0.25),
            "p75": g.quantile(0.75),
            "dias": g.size(),
        }
    )


def factores(eventos: pd.DataFrame) -> dict[str, float]:
    """Factores del efecto, con las ventanas fijadas antes de la prueba: víspera (dos días
    antes), feriado y día siguiente. Medianas, para que un feriado raro no los mueva."""

    def mediana(desde: int, hasta: int) -> float:
        tramo = eventos[eventos["relativo"].between(desde, hasta)]
        return float(tramo["razon"].median()) if len(tramo) else 1.0

    return {
        "vispera": mediana(*VISPERA),
        "feriado": mediana(0, 0),
        "despues": mediana(*DESPUES),
    }


# --- Días de venta con el efecto de los feriados ------------------------------------------


def multiplicador_diario(
    dias: pd.DatetimeIndex, feriados: pd.DatetimeIndex, f: dict[str, float]
) -> pd.Series:
    """Factor de cada día: 1 en un día común; el de víspera, feriado o día siguiente si toca.
    Si un día cae en dos ventanas (p. ej., el día siguiente de un feriado es víspera de otro),
    gana la más cercana al feriado (feriado > víspera > después)."""
    m = pd.Series(1.0, index=dias)
    for b in bloques(feriados):
        inicio, fin = b.min(), b.max()
        for k in range(DESPUES[0], DESPUES[1] + 1):
            d = fin + pd.Timedelta(days=k)
            if d in m.index and m[d] == 1.0:
                m[d] = f["despues"]
        for k in range(VISPERA[0], VISPERA[1] + 1):
            d = inicio + pd.Timedelta(days=k)
            if d in m.index and d not in feriados:
                m[d] = f["vispera"]
    m[m.index.isin(feriados)] = f["feriado"]
    return m


def dias_equivalentes_feriados(
    serie: pd.DataFrame,
    pesos: pd.DataFrame,
    feriados: pd.DatetimeIndex,
    f: dict[str, float],
) -> pd.Series:
    """Días de venta de cada mes y segmento: peso del día de la semana × factor del día.

    Solo el doméstico recibe los factores (se estimaron con sus ventas); los otros segmentos
    quedan con sus días de venta de siempre.
    """
    tabla = pesos.pivot_table(index="segmento", columns="dia_semana", values="peso")
    meses = pd.to_datetime(serie["mes"])
    inicio, fin = meses.min(), meses.max() + pd.offsets.MonthEnd(0)
    todos = pd.date_range(inicio, fin, freq="D")
    mult = multiplicador_diario(todos, feriados, f)
    valores = []
    for mes, segmento in zip(meses, serie["segmento"], strict=True):
        dias = pd.date_range(mes, mes + pd.offsets.MonthEnd(0), freq="D")
        peso = tabla.loc[segmento].reindex(range(7)).to_numpy()[dias.day_of_week]
        factor = mult.loc[dias].to_numpy() if segmento == SEGMENTO else 1.0
        valores.append(float((peso * factor).sum()))
    return pd.Series(valores, index=serie.index, name="dias_feriados_v2")


def primer_mes_de_prueba(
    datos: pd.DataFrame, horizonte: int, min_entrenamiento: int
) -> pd.Timestamp:
    from lojagas.ml.walk_forward import particiones

    _, te = next(iter(particiones(datos["mes"], min_entrenamiento, horizonte=horizonte)))
    return pd.Timestamp(datos["mes"].iloc[te].min())


# --- Prueba en el modelo -----------------------------------------------------------------

A = "A"
VARIANTE = "feriados que suben las ventas"


def tabla_con_feriados(
    serie: pd.DataFrame,
    pesos: pd.DataFrame,
    feriados: pd.DatetimeIndex,
    f: dict[str, float],
    horizonte: int = exp_a.HORIZONTE,
) -> pd.DataFrame:
    """Filas de la configuración A con los días de venta que incluyen el efecto de los
    feriados, en las dos escalas (toneladas: días; relativa: días / días de un mes medio)."""
    datos = exp_a.tabla_modelado(serie, horizonte)
    datos["dias_feriados_v2"] = dias_equivalentes_feriados(datos, pesos, feriados, f).to_numpy()
    datos["dias_feriados_v2_rel"] = datos["dias_feriados_v2"] / exp_a.DIAS_MES_MEDIO
    return datos


def evaluar_variante(
    datos: pd.DataFrame,
    familia: str,
    *,
    modo: str,
    escala: str,
    horizonte: int = exp_a.HORIZONTE,
    min_entrenamiento: int = exp_a.MIN_ENTRENAMIENTO,
) -> pd.DataFrame:
    """A y A con los días de venta que incluyen los feriados, sobre las mismas filas."""
    kw = {"modo": modo, "escala": escala, "horizonte": horizonte}
    kw["min_entrenamiento"] = min_entrenamiento
    base = exp_a.variables(escala)
    dias = "dias_rel" if escala == "relativa" else "dias_equiv"
    nuevo = "dias_feriados_v2_rel" if escala == "relativa" else "dias_feriados_v2"
    variante = [nuevo if v == dias else v for v in base]
    partes = [
        exp_a.evaluar_referencias(datos, horizonte=horizonte, min_entrenamiento=min_entrenamiento),
        exp_a.evaluar(familia, datos, features=base, **kw).assign(modelo=A),
        exp_a.evaluar(familia, datos, features=variante, **kw).assign(modelo=VARIANTE),
    ]
    return pd.concat(partes, ignore_index=True)


def decidir(
    pred: pd.DataFrame,
    *,
    modo: str,
    escala: str,
    meses_confirmacion: int = 7,
    alfa: float = 0.05,
) -> pd.DataFrame:
    """La variante frente a A por segmento, con la regla del notebook 06: mejora en todo el
    período y en los meses de confirmación, y prueba pareada con p < alfa (una sola variante,
    fijada antes de mirar el resultado: sin corrección por comparaciones múltiples)."""
    ref, config = (A, modo, escala), (VARIANTE, modo, escala)
    modelos = pred[pred["modo"] != "referencia"]
    meses = sorted(modelos["mes"].unique())
    corte = meses[len(meses) - meses_confirmacion]
    todo = exp_a.comparar(modelos, referencia=ref)
    conf = exp_a.comparar(modelos[modelos["mes"] >= corte], referencia=ref)
    pareada = exp_a.prueba_pareada(modelos, config, ref)
    filas = []
    for segmento in [*sorted(modelos["segmento"].unique()), "TOTAL"]:
        mejora = todo.loc[config, f"mejora_{segmento}"]
        mejora_conf = conf.loc[config, f"mejora_{segmento}"]
        p = pareada.loc[segmento, "p_wilcoxon"]
        filas.append(
            {
                "segmento": segmento,
                "wape_A": todo.loc[ref, segmento],
                "wape_variante": todo.loc[config, segmento],
                "mejora_%": mejora,
                "mejora_confirmacion_%": mejora_conf,
                "meses_en_que_gana": pareada.loc[segmento, "meses_en_que_gana"],
                "meses": pareada.loc[segmento, "meses"],
                "p_wilcoxon": p,
                "se_adopta": bool(mejora > 0 and mejora_conf > 0 and p < alfa),
            }
        )
    return pd.DataFrame(filas).set_index("segmento")
