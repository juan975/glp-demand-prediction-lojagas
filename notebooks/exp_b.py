"""Utilidades del experimento B: la configuración A más una variable externa a la vez.

Las usa el notebook 08; no es código de producción. Reutiliza todo lo del experimento A
(`exp_a.py`): la misma serie, las mismas variables, el mismo walk-forward por mes y las mismas
métricas, para que la única diferencia entre A y cada variante sea la variable agregada.

Las variables externas salen de la zona Feature (`demanda_mensual`), ya con el rezago de su
fuente (ADR-0014): el clima, los precios de Petroecuador y los del MAG. Esa tabla la arma
`lojagas ingenieria-caracteristicas`. Cada variable externa entra como opcional: si falta en
un mes (el MAG no publica en enero y febrero), se imputa con la mediana del entrenamiento de
cada partición en vez de borrar el mes, así A y B se evalúan sobre los mismos meses.

Regla de adopción (la misma exigencia del notebook 06): una variante reemplaza a A en un
segmento solo si baja el error en todo el período de prueba y en los meses de confirmación,
y si la prueba pareada contra A es significativa.
"""

from __future__ import annotations

from pathlib import Path

import exp_a
import pandas as pd

from lojagas.comun import lakehouse
from lojagas.ml.modelos.catalogo import con_imputacion

TABLA_FEATURES = "demanda_mensual"
TABLA_PREDICCIONES = "exp_b_walk_forward"
A = "A"
CLAVES_UNION = ["mes", "segmento"]

# Variables de calendario de Feature que la configuración A no usa
CALENDARIO_EXTERNO = ["dias_feriado", "dias_venta_feriados"]
PREFIJOS_EXTERNOS = ("clima_", "petro_", "mag_")


# --- Datos -------------------------------------------------------------------------------


def columnas_externas(columnas) -> list[str]:
    return [c for c in columnas if c in CALENDARIO_EXTERNO or c.startswith(PREFIJOS_EXTERNOS)]


def cargar_externas(raiz: Path | None = None) -> pd.DataFrame:
    """Variables externas por mes y segmento, desde la zona Feature."""
    raiz = raiz or exp_a.raiz_lakehouse()
    features = lakehouse.leer(raiz, "feature", TABLA_FEATURES)
    externas = features[[*CLAVES_UNION, *columnas_externas(features.columns)]].copy()
    externas["mes"] = pd.to_datetime(externas["mes"]).astype("datetime64[ns]")
    return externas


def tabla_b(
    serie: pd.DataFrame, externas: pd.DataFrame, horizonte: int = exp_a.HORIZONTE
) -> pd.DataFrame:
    """Las filas de la configuración A con las variables externas agregadas.

    Mismas filas que `exp_a.tabla_modelado`: una variable externa vacía nunca descarta un mes.
    """
    datos = exp_a.tabla_modelado(serie, horizonte)
    out = datos.merge(externas, on=CLAVES_UNION, how="left", validate="one_to_one")
    if len(out) != len(datos):
        raise AssertionError("La unión con las variables externas cambió las filas de A")
    if "dias_venta_feriados" in out.columns:
        # Misma escala que dias_rel: días de venta (feriado = domingo) / días de un mes medio
        out["dias_feriados_rel"] = out["dias_venta_feriados"] / exp_a.DIAS_MES_MEDIO
    return out


def cobertura(datos: pd.DataFrame) -> pd.DataFrame:
    """Meses con dato de cada variable externa, de los meses de la tabla de modelado."""
    cols = columnas_externas(datos.columns)
    por_mes = datos.groupby("mes")[cols].first()
    return pd.DataFrame(
        {
            "meses_con_dato": por_mes.notna().sum(),
            "meses": len(por_mes),
            "primer_mes": por_mes.apply(lambda s: s.first_valid_index()),
        }
    ).sort_index()


# --- Variantes ---------------------------------------------------------------------------


def variantes(datos: pd.DataFrame, escala: str) -> dict[str, tuple[list[str], list[str]]]:
    """Variantes a comparar: etiqueta → (variables, variables opcionales).

    Cada variante es A más una sola variable externa (o un cambio de una variable de A), para
    saber qué aporta cada una. Solo aparecen las que existen en `datos`.
    """
    base = exp_a.variables(escala)
    out = {A: (base, [])}
    columnas = set(datos.columns)

    # Feriados: los días de venta del mes cuentan cada feriado como un domingo
    dias = "dias_rel" if escala == "relativa" else "dias_equiv"
    feriados = "dias_feriados_rel" if escala == "relativa" else "dias_venta_feriados"
    if feriados in columnas:
        out["feriados como domingo"] = ([feriados if v == dias else v for v in base], [feriados])
    if "dias_feriado" in columnas:
        out["+ días de feriado"] = ([*base, "dias_feriado"], ["dias_feriado"])

    # Una variable externa a la vez: anomalías del clima, ratio GLP/diésel, precios del MAG
    externas = sorted(
        c
        for c in columnas
        if (c.startswith("clima_") and "_anom_" in c)
        or c.startswith("petro_")
        or (c.startswith("mag_") and "_var12_" in c)
    )
    for col in externas:
        out[f"+ {col}"] = ([*base, col], [col])
    return out


def evaluar_variantes(
    datos: pd.DataFrame,
    familia: str,
    *,
    modo: str,
    escala: str,
    horizonte: int = exp_a.HORIZONTE,
    min_entrenamiento: int = exp_a.MIN_ENTRENAMIENTO,
) -> pd.DataFrame:
    """Walk-forward de A, de cada variante y de las referencias, sobre las mismas filas."""
    partes = [
        exp_a.evaluar_referencias(datos, horizonte=horizonte, min_entrenamiento=min_entrenamiento)
    ]
    for etiqueta, (features, opcionales) in variantes(datos, escala).items():
        fabrica = None
        if opcionales:

            def fabrica():
                return con_imputacion(exp_a.crear_modelo(familia, horizonte))

        p = exp_a.evaluar(
            familia,
            datos,
            modo=modo,
            escala=escala,
            features=features,
            fabrica=fabrica,
            horizonte=horizonte,
            min_entrenamiento=min_entrenamiento,
        )
        partes.append(p.assign(modelo=etiqueta))
    return pd.concat(partes, ignore_index=True)


# --- Decisión ----------------------------------------------------------------------------


def decidir(
    pred: pd.DataFrame,
    *,
    modo: str,
    escala: str,
    meses_confirmacion: int = 7,
    alfa: float = 0.05,
) -> pd.DataFrame:
    """Por variante y segmento: mejora sobre A (todo el período y confirmación), prueba
    pareada contra A y si se adopta.

    Se adopta solo si mejora en los dos períodos y la prueba pareada da p < alfa. Con unos
    veinte meses de prueba la prueba tiene poco poder: que no se adopte no demuestra que la
    variable no sirva, solo que estos datos no alcanzan para afirmarlo.
    """
    ref = (A, modo, escala)
    modelos = pred[pred["modo"] != "referencia"]
    meses = sorted(modelos["mes"].unique())
    corte = meses[len(meses) - meses_confirmacion]
    todo = exp_a.comparar(modelos, referencia=ref)
    confirmacion = exp_a.comparar(modelos[modelos["mes"] >= corte], referencia=ref)
    segmentos = sorted(modelos["segmento"].unique())

    filas = []
    for variante in modelos["modelo"].unique():
        if variante == A:
            continue
        config = (variante, modo, escala)
        pareada = exp_a.prueba_pareada(modelos, config, ref)
        for segmento in [*segmentos, "TOTAL"]:
            mejora = todo.loc[config, f"mejora_{segmento}"]
            mejora_conf = confirmacion.loc[config, f"mejora_{segmento}"]
            p = pareada.loc[segmento, "p_wilcoxon"]
            filas.append(
                {
                    "variante": variante,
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
    return pd.DataFrame(filas).set_index(["segmento", "variante"]).sort_index()
