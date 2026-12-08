"""Variables candidatas para el doméstico: prueba exploratoria y registro prospectivo.

Notebook 12. Después del experimento B (notebook 08) quedaron dos variables con una mejora en
el doméstico que no fue significativa, pero que tienen una explicación plausible:

- **Temperatura de Loja** (`clima_loja_temp_anom_c_lag3`): con más frío se cocina más en casa
  y se calienta más agua.
- **Ratio de costo GLP/diésel** (`petro_ratio_glp_diesel_lag2`): el GLP doméstico tiene precio
  fijo y subsidiado; cuando el diésel y el GLP industrial suben, crece el incentivo para
  desviar cilindros domésticos a otros usos (y Loja es frontera con Perú).

**Parte 1, exploratoria.** Se prueban sobre los mismos meses del notebook 08. Como se eligieron
mirando esos meses, el resultado no es una prueba independiente: queda marcado como post hoc.

**Parte 2, prospectiva (la prueba limpia).** Declaradas el 7 de diciembre de 2026, antes de
ver ningún mes de 2027. Cada mes, después de que el DAG actualiza el lakehouse, `registrar`
entrena A y las candidatas con todos los meses cerrados y guarda su pronóstico del mes que se
predice. Cuando ese mes cierra, `evaluar` lo compara con lo real. Nada de lo registrado se usa
para decidir nada hasta que haya al menos `MESES_MINIMOS` meses.

**Regla de la prueba prospectiva**, fijada hoy: una candidata reemplaza a A en el doméstico solo
si baja el WAPE y la prueba pareada de Wilcoxon da p < 0,05 / 3 (tres candidatas).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import exp_a
import numpy as np
import pandas as pd

from lojagas.comun import lakehouse

SEGMENTO = "domestico"
FECHA_DECLARACION = "2026-12-07"
TEMPERATURA = "clima_loja_temp_anom_c_lag3"
RATIO = "petro_ratio_glp_diesel_lag2"
A = "A"
CANDIDATAS = {
    "A + temperatura de Loja": [TEMPERATURA],
    "A + ratio GLP/diésel": [RATIO],
    "A + las dos": [TEMPERATURA, RATIO],
}
FAMILIA, MODO, ESCALA = "elastic_net", "por_segmento", "relativa"  # la A del notebook 08
TABLA_FEATURES = "demanda_mensual"
TABLA_REGISTRO = "prospectivo_domestico"
MESES_MINIMOS = 12
ALFA = 0.05


# --- Datos -------------------------------------------------------------------------------


def externas(raiz: Path | None = None) -> pd.DataFrame:
    """Las dos variables candidatas por mes, desde Feature (ya con el rezago de su fuente).
    Incluye los meses futuros que arma `ingenieria-caracteristicas` para el predictor."""
    raiz = raiz or exp_a.raiz_lakehouse()
    f = lakehouse.leer(raiz, "feature", TABLA_FEATURES)
    cols = [c for c in (TEMPERATURA, RATIO) if c in f.columns]
    faltan = {TEMPERATURA, RATIO} - set(cols)
    if faltan:
        raise KeyError(f"Feature no tiene {sorted(faltan)}: correr ingenieria-caracteristicas")
    out = f[["mes", "segmento", *cols]].copy()
    out["mes"] = pd.to_datetime(out["mes"]).astype("datetime64[ns]")
    return out


def variantes(escala: str = ESCALA) -> dict[str, list[str]]:
    base = exp_a.variables(escala)
    return {A: base, **{k: [*base, *v] for k, v in CANDIDATAS.items()}}


# --- Parte 1: exploratoria ---------------------------------------------------------------


def tabla_exploratoria(serie: pd.DataFrame, ext: pd.DataFrame) -> pd.DataFrame:
    datos = exp_a.tabla_modelado(serie)
    out = datos.merge(ext, on=["mes", "segmento"], how="left", validate="one_to_one")
    if out[[TEMPERATURA, RATIO]].isna().any().any():
        raise ValueError("Faltan valores de las candidatas en meses de modelado")
    return out


def evaluar_exploratoria(datos: pd.DataFrame) -> pd.DataFrame:
    partes = [exp_a.evaluar_referencias(datos)]
    for nombre, features in variantes().items():
        p = exp_a.evaluar(FAMILIA, datos, modo=MODO, escala=ESCALA, features=features)
        partes.append(p.assign(modelo=nombre))
    return pd.concat(partes, ignore_index=True)


def comparar_con_a(pred: pd.DataFrame, meses_confirmacion: int = 7) -> pd.DataFrame:
    """Cada candidata frente a A en el doméstico y el total, con la regla del notebook 06 y la
    corrección por tres candidatas. En la parte exploratoria es solo descriptivo."""
    ref = (A, MODO, ESCALA)
    modelos = pred[pred["modo"] != "referencia"]
    meses = sorted(modelos["mes"].unique())
    corte = meses[len(meses) - meses_confirmacion]
    todo = exp_a.comparar(modelos, referencia=ref)
    conf = exp_a.comparar(modelos[modelos["mes"] >= corte], referencia=ref)
    umbral = ALFA / len(CANDIDATAS)
    filas = []
    for nombre in CANDIDATAS:
        c = (nombre, MODO, ESCALA)
        pareada = exp_a.prueba_pareada(modelos, c, ref)
        for seg in (SEGMENTO, "TOTAL"):
            filas.append(
                {
                    "candidata": nombre,
                    "segmento": seg,
                    "wape_A": todo.loc[ref, seg],
                    "wape_candidata": todo.loc[c, seg],
                    "mejora_%": todo.loc[c, f"mejora_{seg}"],
                    "mejora_confirmacion_%": conf.loc[c, f"mejora_{seg}"],
                    "meses_en_que_gana": pareada.loc[seg, "meses_en_que_gana"],
                    "meses": pareada.loc[seg, "meses"],
                    "p_wilcoxon": pareada.loc[seg, "p_wilcoxon"],
                    "umbral_p": umbral,
                }
            )
    return pd.DataFrame(filas).set_index(["segmento", "candidata"]).sort_index()


# --- Parte 2: registro prospectivo -------------------------------------------------------


def _extender(serie: pd.DataFrame, horizonte: int) -> pd.DataFrame:
    """La serie con los `horizonte` meses siguientes sin target, con sus días de venta."""
    ultimo = serie["mes"].max()
    futuros = pd.date_range(ultimo + pd.offsets.MonthBegin(1), periods=horizonte, freq="MS")
    nuevas = pd.MultiIndex.from_product(
        [futuros, sorted(serie["segmento"].unique())], names=["mes", "segmento"]
    ).to_frame(index=False)
    ext = pd.concat([serie[["mes", "segmento", "toneladas"]], nuevas], ignore_index=True)
    ext["dias_equiv"] = exp_a.dias_equivalentes(ext, exp_a.cargar_pesos_dias())
    return ext


def pronosticos(
    serie: pd.DataFrame, ext: pd.DataFrame, horizonte: int = exp_a.HORIZONTE
) -> pd.DataFrame:
    """Pronóstico de A y de cada candidata para el mes objetivo (último observado + horizonte),
    entrenando con todos los meses cerrados. Una fila por modelo y segmento."""
    objetivo = serie["mes"].max() + pd.DateOffset(months=horizonte)
    df = exp_a.construir(_extender(serie, horizonte), horizonte)
    df = df.merge(ext, on=["mes", "segmento"], how="left")
    filas = []
    for nombre, features in variantes().items():
        necesarias = [*features, "y_rel", "nivel"]
        entrenamiento = df.dropna(subset=necesarias)
        futuro = df[(df["mes"] == objetivo)].dropna(subset=[*features, "nivel"])
        for seg, g in entrenamiento.groupby("segmento"):
            fila = futuro[futuro["segmento"] == seg]
            if fila.empty:
                continue
            modelo = exp_a.crear_modelo(FAMILIA, horizonte)
            modelo.fit(g[features].astype(float), g["y_rel"])
            pred = float(modelo.predict(fila[features].astype(float))[0] * fila["nivel"].iloc[0])
            filas.append(
                {
                    "mes_objetivo": objetivo,
                    "ultimo_mes_cerrado": serie["mes"].max(),
                    "segmento": seg,
                    "modelo": nombre,
                    "pred": pred,
                    "meses_entrenamiento": g["mes"].nunique(),
                }
            )
    return pd.DataFrame(filas)


def registrar(raiz: Path | None = None) -> pd.DataFrame:
    """Calcula los pronósticos del mes objetivo y los agrega al registro, una vez por mes
    objetivo: si ya hay pronósticos para ese mes, no los reemplaza (lo registrado no se toca)."""
    raiz = raiz or exp_a.raiz_lakehouse()
    serie = exp_a.cargar_serie()
    nuevos = pronosticos(serie, externas(raiz)).assign(
        registrado_en=datetime.now(UTC).isoformat(timespec="seconds"),
        declaracion=FECHA_DECLARACION,
    )
    if lakehouse.ruta_tabla(raiz, "predicciones", TABLA_REGISTRO).exists():
        previos = lakehouse.leer(raiz, "predicciones", TABLA_REGISTRO)
        ya = set(pd.to_datetime(previos["mes_objetivo"]))
        nuevos = nuevos[~nuevos["mes_objetivo"].isin(ya)]
    if len(nuevos):
        lakehouse.escribir(nuevos, raiz, "predicciones", TABLA_REGISTRO, modo="append")
    return nuevos


def evaluar(raiz: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """Une lo registrado con lo real (cuando el mes ya cerró). Devuelve las filas evaluadas y,
    si hay al menos `MESES_MINIMOS` meses, la decisión con la regla declarada."""
    raiz = raiz or exp_a.raiz_lakehouse()
    if not lakehouse.ruta_tabla(raiz, "predicciones", TABLA_REGISTRO).exists():
        return pd.DataFrame(), None
    reg = lakehouse.leer(raiz, "predicciones", TABLA_REGISTRO)
    reg["mes_objetivo"] = pd.to_datetime(reg["mes_objetivo"]).astype("datetime64[ns]")
    real = exp_a.cargar_serie()[["mes", "segmento", "toneladas"]]
    ev = reg.merge(
        real, left_on=["mes_objetivo", "segmento"], right_on=["mes", "segmento"], how="inner"
    )
    ev = ev.rename(columns={"toneladas": "y"})
    dom = ev[ev["segmento"] == SEGMENTO]
    meses = dom["mes_objetivo"].nunique()
    if meses < MESES_MINIMOS:
        return ev, None
    from scipy.stats import wilcoxon

    err = dom.assign(ae=(dom["pred"] - dom["y"]).abs()).pivot_table(
        index="mes_objetivo", columns="modelo", values="ae"
    )
    y = dom.groupby("mes_objetivo")["y"].first()
    filas = []
    for nombre in CANDIDATAS:
        dif = err[A] - err[nombre]
        p = wilcoxon(dif).pvalue if (dif != 0).any() else np.nan
        wape_a = err[A].sum() / y.sum() * 100
        wape_c = err[nombre].sum() / y.sum() * 100
        filas.append(
            {
                "candidata": nombre,
                "meses": meses,
                "wape_A": wape_a,
                "wape_candidata": wape_c,
                "mejora_%": (wape_a - wape_c) / wape_a * 100,
                "meses_en_que_gana": int((dif > 0).sum()),
                "p_wilcoxon": p,
                "se_adopta": bool(wape_c < wape_a and p < ALFA / len(CANDIDATAS)),
            }
        )
    return ev, pd.DataFrame(filas).set_index("candidata")


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "evaluar":
        filas, decision = evaluar()
        print(f"Meses evaluados: {filas['mes_objetivo'].nunique() if len(filas) else 0}")
        print(decision if decision is not None else f"Faltan meses (mínimo {MESES_MINIMOS}).")
    else:
        nuevos = registrar()
        if len(nuevos):
            mes = nuevos["mes_objetivo"].iloc[0]
            print(f"Registrados {len(nuevos)} pronósticos para {mes:%Y-%m}")
        else:
            print("Ese mes objetivo ya estaba registrado: no se reemplaza.")
