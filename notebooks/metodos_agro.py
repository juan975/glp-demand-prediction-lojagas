"""Métodos estacionales para el agroindustrial (notebook 14).

Exploración, no código de producción. El agroindustrial se pronostica con el estacional
ajustado por días de venta (notebook 06): el mismo mes del año anterior, corregido por los días
de venta. Copia **un solo año**, con todo su ruido: si ese mes fue malo, el pronóstico también.
Pero la estacionalidad del agro es estable entre años (notebook 10), así que hay margen para
métodos que separen el patrón del ruido.

**Candidatos, declarados el 7 de diciembre de 2026, antes de correrlos:**

1. **Perfil estacional promedio** (`perfil_promedio`). Para el mes que se predice, se toma el
   mismo mes de cada año anterior disponible (hasta tres), expresado como ventas por día de
   venta divididas por el nivel que se conocía al pronosticarlo (la media de los 12 meses
   cerrados). El promedio de esos índices es el perfil del mes; se multiplica por el nivel
   actual y por los días de venta del mes. Promediar años quita el ruido de uno puntual, y
   usar el nivel actual corrige si el segmento creció o cayó (el estacional copia el nivel del
   año anterior).
2. **Combinación estacional + A**: el promedio de los dos pronósticos.
3. **Combinación de tres**: el promedio del estacional ajustado, el perfil promedio y A.

**Regla**: un candidato reemplaza al estacional ajustado en el agroindustrial solo si baja el
WAPE en todo el período y en los meses de confirmación, y la prueba pareada da
p < 0,05 / 3. Los otros segmentos se muestran como información, sin decidir nada.
"""

from __future__ import annotations

import exp_a
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

SEGMENTO = "agroindustrial"
REFERENCIA = "estacional_dias"
A = "A"
PERFIL = "perfil_promedio"
COMB_2 = "estacional + A"
COMB_3 = "estacional + perfil + A"
CANDIDATOS = [PERFIL, COMB_2, COMB_3]
ANIOS_MAXIMOS = 3
FAMILIA, MODO, ESCALA = "elastic_net", "por_segmento", "relativa"  # la A del notebook 08


def perfil_promedio(serie: pd.DataFrame, horizonte: int = exp_a.HORIZONTE) -> pd.Series:
    """Pronóstico del perfil estacional promedio para cada fila de `serie` (mes, segmento).

    Solo usa información disponible al pronosticar: el nivel actual es la media de las ventas
    por día de los 12 meses cerrados (hasta t − horizonte), y cada índice de un año anterior se
    calcula con el nivel que se conocía al pronosticar ese mes.
    """
    out = pd.Series(np.nan, index=serie.index, name=PERFIL)
    for _, g in serie.groupby("segmento"):
        g = g.sort_values("mes")
        tasa = g["toneladas"] / g["dias_equiv"]  # ventas por día de venta
        nivel = tasa.shift(horizonte).rolling(12).mean()  # nivel conocido al pronosticar
        indice = tasa / nivel
        indices = pd.concat([indice.shift(12 * k) for k in range(1, ANIOS_MAXIMOS + 1)], axis=1)
        perfil = indices.mean(axis=1, skipna=True)
        out.loc[g.index] = (perfil * nivel * g["dias_equiv"]).to_numpy()
    return out


def evaluar(
    serie: pd.DataFrame,
    horizonte: int = exp_a.HORIZONTE,
    min_entrenamiento: int = exp_a.MIN_ENTRENAMIENTO,
) -> pd.DataFrame:
    """Referencias, A, el perfil promedio y las dos combinaciones, sobre las mismas filas."""
    s = serie.copy()
    s[PERFIL] = perfil_promedio(s, horizonte)
    # Las mismas filas que los notebooks anteriores: el perfil solo falta en meses del inicio,
    # que nunca son de prueba (el primer mes de prueba ya tiene un año anterior con nivel)
    datos = exp_a.tabla_modelado(s, horizonte)
    kw = {"horizonte": horizonte, "min_entrenamiento": min_entrenamiento}
    refs = exp_a.evaluar_referencias(datos, **kw)
    perfil = exp_a.evaluar(
        PERFIL, datos, features=[PERFIL], fabrica=lambda: exp_a.Columna(PERFIL), **kw
    ).assign(modo="referencia")
    a = exp_a.evaluar(FAMILIA, datos, modo=MODO, escala=ESCALA, **kw).assign(modelo=A)
    base = pd.concat([refs, perfil, a], ignore_index=True)

    ancho = base.pivot_table(index=["mes", "segmento"], columns="modelo", values="pred")
    y = base.groupby(["mes", "segmento"])["y"].first()
    combos = pd.DataFrame(
        {
            COMB_2: ancho[[REFERENCIA, A]].mean(axis=1),
            COMB_3: ancho[[REFERENCIA, PERFIL, A]].mean(axis=1),
        }
    )
    largas = (
        combos.reset_index()
        .melt(id_vars=["mes", "segmento"], var_name="modelo", value_name="pred")
        .merge(y.reset_index(), on=["mes", "segmento"])
        .assign(modo="combinacion", escala="toneladas")
    )
    return pd.concat([base, largas], ignore_index=True)


def _clave(pred: pd.DataFrame, modelo: str) -> tuple[str, str, str]:
    fila = pred[pred["modelo"] == modelo].iloc[0]
    return (modelo, fila["modo"], fila["escala"])


def decidir(
    pred: pd.DataFrame,
    segmento: str = SEGMENTO,
    meses_confirmacion: int = 7,
    alfa: float = 0.05,
) -> pd.DataFrame:
    """Cada candidato frente al estacional ajustado en un segmento, con la regla declarada."""
    g = pred[pred["segmento"] == segmento]
    e = g.assign(ae=(g["pred"] - g["y"]).abs()).pivot_table(
        index="mes", columns="modelo", values="ae"
    )
    y = g.groupby("mes")["y"].first()
    meses = sorted(e.index)
    conf = e.index >= meses[len(meses) - meses_confirmacion]

    def wape(col, sel):
        return e.loc[sel, col].sum() / y.loc[sel].sum() * 100

    todos = np.ones(len(e), dtype=bool)
    umbral = alfa / len(CANDIDATOS)
    filas = []
    for c in CANDIDATOS:
        dif = e[REFERENCIA] - e[c]
        p = wilcoxon(dif).pvalue if (dif != 0).any() else np.nan
        w_ref, w_c = wape(REFERENCIA, todos), wape(c, todos)
        mejora = (w_ref - w_c) / w_ref * 100
        mejora_conf = (wape(REFERENCIA, conf) - wape(c, conf)) / wape(REFERENCIA, conf) * 100
        filas.append(
            {
                "candidato": c,
                "wape_estacional": w_ref,
                "wape_candidato": w_c,
                "mejora_%": mejora,
                "mejora_confirmacion_%": mejora_conf,
                "meses_en_que_gana": int((dif > 0).sum()),
                "meses": len(dif),
                "p_wilcoxon": p,
                "umbral_p": umbral,
                "se_adopta": bool(mejora > 0 and mejora_conf > 0 and p < umbral),
            }
        )
    return pd.DataFrame(filas).set_index("candidato")


def tabla_wape(pred: pd.DataFrame) -> pd.DataFrame:
    """WAPE de cada método por segmento (y total), sobre las mismas filas."""
    filas = {}
    for modelo, g in pred.groupby("modelo"):
        ae = (g["pred"] - g["y"]).abs()
        por = ae.groupby(g["segmento"]).sum() / g.groupby("segmento")["y"].sum() * 100
        por["TOTAL"] = (
            g.groupby("mes")["pred"].sum().sub(g.groupby("mes")["y"].sum()).abs().sum()
            / g["y"].sum()
            * 100
        )
        filas[modelo] = por
    return pd.DataFrame(filas).T.sort_values(SEGMENTO)
