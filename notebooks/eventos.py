"""Error del pronóstico en los meses con eventos fuera de lo normal (notebook 18).

Exploración, no código de producción. Pregunta: ¿el pronóstico mensual falla más en los meses
en que pasó algo extraordinario (lluvias con cierres de vías, paro nacional, problemas de
abastecimiento de combustibles, choques de precio)? Si es así, las fuentes externas sirven como
alerta junto al pronóstico, aunque no mejoren el error promedio.

**El calendario de eventos se armó con fuentes públicas (prensa nacional, Secretaría de Gestión
de Riesgos) antes de mirar el error de cada mes**, para no elegir los eventos a partir de los
meses en que el modelo falló. Se toman solo eventos que afectaron a Loja o a Zamora Chinchipe, o
a la cadena de abastecimiento de GLP del país, dentro de los meses de prueba (marzo de 2025 a
noviembre de 2026).

Cada evento indica por qué canal podría mover las ventas:

- **oferta:** limita lo que se puede entregar (vías cortadas, despacho de GLP interrumpido). Se
  espera venta real **por debajo** del pronóstico.
- **demanda:** cambia lo que los clientes compran (compras anticipadas, actividad económica
  frenada, precio del diésel). El signo depende del caso.

**Regla de privacidad:** solo la serie agregada por mes y segmento.
"""

from __future__ import annotations

import exp_a
import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu

FAMILIA, MODO, ESCALA = "elastic_net", "por_segmento", "relativa"  # la A del notebook 06
CONGELADA = {"agroindustrial": "estacional_dias", "domestico": "A", "industrial": "estacional_dias"}

LLUVIAS = "lluvias y cierres de vías"
PARO = "paro nacional"
REFINERIA = "abastecimiento de combustibles"
PRECIO = "precio del diésel"
CATEGORIAS = (LLUVIAS, PARO, REFINERIA, PRECIO)

# Calendario declarado el 8-dic-2026, antes de mirar el error por mes. Un evento por fila;
# un mes puede tener varios.
EVENTOS = [
    # Lluvias, emergencias y cierres de vías en Loja y Zamora Chinchipe
    (
        "2025-03",
        LLUVIAS,
        "oferta",
        "Nueve cantones de Loja en emergencia por lluvias (feb-mar)",
        "SNGR, SITREP 12 Lluvias Loja, 8-mar-2025",
    ),
    (
        "2025-04",
        LLUVIAS,
        "oferta",
        "Vías cerradas en Loja y Zamora; Loja-Catamayo y "
        "Chaguarpamba-vía a la Costa cerradas el 27-abr",
        "Primicias, 6 y 27-abr-2025",
    ),
    (
        "2025-07",
        LLUVIAS,
        "oferta",
        "Emergencia en la vía Loja-Zamora (3-jul); cierre total "
        "Cuenca-Loja (15-jul); Loja 20 días sin agua potable",
        "Primicias y Teleamazonas, jul-2025",
    ),
    (
        "2026-01",
        LLUVIAS,
        "oferta",
        "Deslizamiento bloquea el 90 % de la vía Loja-Chaguarpamba hacia la Costa (13-ene)",
        "Primicias, 13-ene-2026",
    ),
    (
        "2026-02",
        LLUVIAS,
        "oferta",
        "Emergencia regional por lluvias en Loja por 90 días (27-feb)",
        "SNGR, SITREP 16 Lluvias Loja, 3-mar-2026",
    ),
    (
        "2026-03",
        LLUVIAS,
        "oferta",
        "Colapso de la vía Las Lajas-Puyango (6-mar); Sozoranga-Macará cerrada",
        "Expreso y Extra, mar-2026",
    ),
    (
        "2026-11",
        LLUVIAS,
        "oferta",
        "Lluvias de El Niño: Puyango y Pindal aislados, emergencia cantonal (27-nov)",
        "Primicias, 27-nov-2026",
    ),
    # Paro nacional contra la eliminación del subsidio al diésel (22-sep a 22-oct-2025)
    (
        "2025-09",
        PARO,
        "demanda",
        "Inicio del paro (22-sep); compras anticipadas de cilindros por temor al desabastecimiento",
        "Primicias y El Diario, sep-2025",
    ),
    (
        "2025-10",
        PARO,
        "oferta",
        "Vía Loja-Saraguro-Cuenca bloqueada en Saraguro (ruta de los "
        "cilindros desde Cuenca) hasta el 22-oct",
        "Primicias, Extra y El Mercurio, oct-2025",
    ),
    # Refinería Esmeraldas (el GLP del país es sobre todo importado: impacto local incierto)
    (
        "2025-06",
        REFINERIA,
        "oferta",
        "Refinería Esmeraldas paralizada por incendio (26-may); despacho de GLP suspendido",
        "El Diario, 30-may-2025; Expreso, 11-jun-2025",
    ),
    (
        "2025-07",
        REFINERIA,
        "oferta",
        "Sin transporte de crudo 16 días; producción nacional de GLP −89 %",
        "Expreso, 16-jul-2025",
    ),
    (
        "2026-03",
        REFINERIA,
        "oferta",
        "Incendio en la Refinería Esmeraldas (1-mar); producción local de combustibles −21 %",
        "Primicias, 2026",
    ),
    # Precio del diésel
    (
        "2025-09",
        PRECIO,
        "demanda",
        "Eliminación del subsidio al diésel (12-sep)",
        "El Universo, oct-2025",
    ),
    (
        "2026-04",
        PRECIO,
        "demanda",
        "Diésel premium industrial de 2,93 a 4,99 USD/gal",
        "Petroecuador (notebook 10)",
    ),
]


def calendario() -> pd.DataFrame:
    cal = pd.DataFrame(EVENTOS, columns=["mes", "categoria", "canal", "descripcion", "fuente"])
    cal["mes"] = pd.to_datetime(cal["mes"] + "-01")
    return cal


def pronosticos(datos: pd.DataFrame) -> pd.DataFrame:
    """Walk-forward de la configuración congelada (notebook 17), por mes y segmento, con el
    error firmado (pronóstico − real) / real en %: positivo = la venta quedó por debajo."""
    refs = exp_a.evaluar_referencias(datos)
    a = exp_a.evaluar(FAMILIA, datos, modo=MODO, escala=ESCALA).assign(modelo="A")
    base = pd.concat([refs, a], ignore_index=True)
    pred = base[base["modelo"] == base["segmento"].map(CONGELADA)][["mes", "segmento", "y", "pred"]]
    total = pred.groupby("mes", as_index=False)[["y", "pred"]].sum().assign(segmento="TOTAL")
    pred = pd.concat([pred, total], ignore_index=True)
    pred["error_%"] = (pred["pred"] - pred["y"]) / pred["y"] * 100
    pred["error_abs_%"] = pred["error_%"].abs()
    return pred.sort_values(["segmento", "mes"]).reset_index(drop=True)


def marcar(pred: pd.DataFrame, cal: pd.DataFrame) -> pd.DataFrame:
    """Agrega una columna booleana por categoría y `con_evento` (alguna categoría)."""
    out = pred.copy()
    for cat in CATEGORIAS:
        out[cat] = out["mes"].isin(cal.loc[cal["categoria"] == cat, "mes"])
    out["con_evento"] = out[list(CATEGORIAS)].any(axis=1)
    return out


def comparar(marcado: pd.DataFrame) -> pd.DataFrame:
    """Por segmento y categoría: error absoluto mediano en los meses con el evento y en los
    meses sin ningún evento, sesgo medio en los meses con evento y prueba de Mann-Whitney de
    una cola (¿error mayor con el evento?)."""
    filas = []
    for seg, g in marcado.groupby("segmento"):
        normales = g.loc[~g["con_evento"], "error_abs_%"]
        for cat in (*CATEGORIAS, "con_evento"):
            con = g.loc[g[cat], "error_abs_%"]
            if con.empty:
                continue
            p = (
                mannwhitneyu(con, normales, alternative="greater").pvalue
                if len(normales)
                else np.nan
            )
            filas.append(
                {
                    "segmento": seg,
                    "evento": "cualquier evento" if cat == "con_evento" else cat,
                    "meses_con": len(con),
                    "meses_sin": len(normales),
                    "error_mediano_con": con.median(),
                    "error_mediano_sin": normales.median(),
                    "razon": con.median() / normales.median(),
                    "sesgo_medio_con": g.loc[g[cat], "error_%"].mean(),
                    "p_mann_whitney": p,
                }
            )
    return pd.DataFrame(filas).set_index(["segmento", "evento"])


def peores_meses(marcado: pd.DataFrame, cal: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    """Los `n` meses con mayor error absoluto de cada segmento y los eventos de ese mes."""
    descripciones = cal.groupby("mes")["categoria"].agg(lambda s: ", ".join(sorted(set(s))))
    filas = []
    for seg, g in marcado.groupby("segmento"):
        for _, fila in g.nlargest(n, "error_abs_%").iterrows():
            filas.append(
                {
                    "segmento": seg,
                    "mes": fila["mes"].strftime("%Y-%m"),
                    "error_%": fila["error_%"],
                    "eventos": descripciones.get(fila["mes"], "—"),
                }
            )
    return pd.DataFrame(filas).set_index(["segmento", "mes"])


def eventos_entre_peores(marcado: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    """Por segmento: cuántos de los `n` peores meses tienen algún evento, cuántos se esperarían
    por azar y la probabilidad hipergeométrica de ver al menos esa cantidad."""
    from scipy.stats import hypergeom

    filas = []
    for seg, g in marcado.groupby("segmento"):
        total, con = len(g), int(g["con_evento"].sum())
        k = int(g.nlargest(n, "error_abs_%")["con_evento"].sum())
        filas.append(
            {
                "segmento": seg,
                "peores_con_evento": k,
                "esperados_por_azar": n * con / total,
                "meses_con_evento": con,
                "meses": total,
                "p_hipergeometrica": hypergeom.sf(k - 1, total, con, n),
            }
        )
    return pd.DataFrame(filas).set_index("segmento")
