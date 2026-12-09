"""Utilidades del análisis de la Romería de la Virgen de El Cisne (notebook 15).

Exploración, no código de producción. La Romería es el evento más citado en el problema de la
tesis, pero no se probó en el experimento B. Sus fechas son fijas: la caminata va del 17 al 20
de agosto, la imagen queda en Loja hasta el 1 de noviembre y la feria tradicional va del 10 de
agosto al 12 de septiembre. Como caen en los mismos días todos los años, es probable que el
perfil estacional de A ya la capte; hay que comprobarlo.

**Ventanas, fijadas antes de mirar los datos** (cada año):

- Llegada de peregrinos: 8 al 16 de agosto.
- Caminata: 17 al 20 de agosto.
- Feria: 21 de agosto al 12 de septiembre.
- Base: los días comunes del mismo día de la semana del 11 de julio al 7 de agosto.

Los feriados nacionales se excluyen de las ventanas y de la base (el 10 de agosto cae en la
llegada). **Zamora Chinchipe es el control:** la Romería es de Loja; lo que suba en las dos
provincias a la vez no es efecto de la Romería.

**Prueba en el modelo, declarada antes de verla:** A + `dias_religioso` (días del mes con la
imagen en Loja, de Feature) frente a A, con la regla del notebook 06 (mejora en todo el
período y en la confirmación, y p < 0,05).

Privacidad: usa las líneas de Curated (seudonimizadas), pero solo devuelve agregados por día,
mes y provincia.
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

import exp_a
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

from lojagas.comun import lakehouse
from lojagas.procesamiento.agregacion import (
    EXCLUIR,
    KG_POR_TONELADA,
    asignar_segmento,
    cargar_mapa_segmentos,
)
from lojagas.procesamiento.eventos import TIPO_FERIADO, dias_de_eventos

MAPA = Path("referencias/mapa_segmentos.csv")
LOJA, ZAMORA = "LOJA", "ZAMORA CHINCHIPE"
PUREZA = 0.95
SEGMENTOS = ("domestico", "industrial")
VENTANAS = {  # (mes, día inicial, mes, día final)
    "llegada (8-16 ago)": (8, 8, 8, 16),
    "caminata (17-20 ago)": (8, 17, 8, 20),
    "feria (21 ago-12 sep)": (8, 21, 9, 12),
}
BASE = (7, 11, 8, 7)
VARIABLE = "dias_religioso"
A = "A"
VARIANTE = "A + Romería"

CANTONES = {
    LOJA: {
        "LOJA", "CALVAS", "CATAMAYO", "CELICA", "CHAGUARPAMBA", "ESPINDOLA", "GONZANAMA",
        "MACARA", "OLMEDO", "PALTAS", "PINDAL", "PUYANGO", "QUILANGA", "SARAGURO",
        "SOZORANGA", "ZAPOTILLO",
    },
    ZAMORA: {
        "ZAMORA", "CENTINELA DEL CONDOR", "CHINCHIPE", "EL PANGUI", "NANGARITZA", "PALANDA",
        "PAQUISHA", "YACUAMBI", "YANTZAZA", "YANZATZA",
    },
}  # fmt: skip


# --- Datos -------------------------------------------------------------------------------


def _norm(texto) -> str:
    if texto is None or pd.isna(texto):
        return ""
    sin_tildes = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.upper().replace("(", " ").replace(")", " ").split())


def _provincia_de_canton(canton) -> str | None:
    c = _norm(canton)
    if not c:
        return None
    for prov, nombres in CANTONES.items():
        if c in nombres or any(c.startswith(n + " ") for n in nombres):
            return prov
    return "OTRA"


def _ruta_mapa() -> Path:
    return MAPA if MAPA.exists() else Path("..") / MAPA


def lineas(raiz: Path | None = None) -> pd.DataFrame:
    """Facturas con kg de GLP de los segmentos estudiados, con día y provincia (misma regla
    que el notebook 13: cantón; si no, sucursal con al menos 95 % de una provincia)."""
    raiz = raiz or exp_a.raiz_lakehouse()
    df = lakehouse.leer(raiz, "curated", "ventas_lineas")
    df = df[(df["kg_glp"].fillna(0) > 0) & (df["move_type"] == "out_invoice")].copy()
    df["segmento"] = asignar_segmento(df, cargar_mapa_segmentos(_ruta_mapa()))
    df = df[(df["segmento"] != EXCLUIR) & df["segmento"].isin(SEGMENTOS)]
    for c in ("canton", "sucursal"):
        if c not in df.columns:
            df[c] = None
    por_canton = df["canton"].map(_provincia_de_canton)
    suc = df["sucursal"].map(_norm)
    t = df["kg_glp"]
    conocidas = pd.DataFrame({"suc": suc, "prov": por_canton, "t": t})
    conocidas = conocidas[conocidas["prov"].isin([LOJA, ZAMORA]) & (conocidas["suc"] != "")]
    mezcla = conocidas.pivot_table(
        index="suc", columns="prov", values="t", aggfunc="sum", fill_value=0.0
    ).reindex(columns=[LOJA, ZAMORA], fill_value=0.0)
    cuota = mezcla.div(mezcla.sum(axis=1), axis=0)
    asigna = pd.Series(
        np.select([cuota[ZAMORA] >= PUREZA, cuota[LOJA] >= PUREZA], [ZAMORA, LOJA], ""),
        index=cuota.index,
    )
    prov = por_canton.where(por_canton.notna(), suc.map(asigna))
    df["provincia"] = prov.fillna("")
    df["dia"] = pd.to_datetime(df["fecha_factura"]).dt.normalize()
    df["toneladas"] = df["kg_glp"] / KG_POR_TONELADA
    return df[df["provincia"].isin([LOJA, ZAMORA])][["dia", "segmento", "provincia", "toneladas"]]


def diarias(df: pd.DataFrame) -> pd.DataFrame:
    """Toneladas por día, segmento y provincia, con los días sin facturas en cero."""
    t = df.groupby(["dia", "segmento", "provincia"])["toneladas"].sum()
    dias = pd.date_range(df["dia"].min(), df["dia"].max(), freq="D")
    rejilla = pd.MultiIndex.from_product(
        [dias, list(SEGMENTOS), [LOJA, ZAMORA]], names=["dia", "segmento", "provincia"]
    )
    return t.reindex(rejilla, fill_value=0.0).rename("toneladas").reset_index()


def cargar_feriados(raiz: Path | None = None) -> pd.DatetimeIndex:
    raiz = raiz or exp_a.raiz_lakehouse()
    eventos = lakehouse.leer(raiz, "curated", "calendario_eventos")
    for c in ("fecha_inicio", "fecha_fin"):
        eventos[c] = pd.to_datetime(eventos[c])
    return dias_de_eventos(eventos, TIPO_FERIADO)


# --- Estudio de ventanas -----------------------------------------------------------------


def _rango(anio: int, v: tuple[int, int, int, int]) -> pd.DatetimeIndex:
    return pd.date_range(pd.Timestamp(anio, v[0], v[1]), pd.Timestamp(anio, v[2], v[3]))


def ventanas(d: pd.DataFrame, feriados: pd.DatetimeIndex) -> pd.DataFrame:
    """Por año, segmento, provincia y ventana: ventas medias de la ventana frente a la base,
    día por día con su mismo día de la semana (1,2 = 20 % más que un día común de julio)."""
    filas = []
    dias_datos = set(d["dia"])
    for (seg, prov), g in d.groupby(["segmento", "provincia"]):
        s = g.set_index("dia")["toneladas"]
        for anio in sorted({x.year for x in dias_datos}):
            base_dias = [x for x in _rango(anio, BASE) if x in s.index and x not in feriados]
            if len(base_dias) < 14:
                continue
            base = s.loc[base_dias]
            mediana_dow = base.groupby(base.index.day_of_week).median()
            for nombre, v in VENTANAS.items():
                dias = [x for x in _rango(anio, v) if x in s.index and x not in feriados]
                if not dias:
                    continue
                esperado = mediana_dow.reindex([x.day_of_week for x in dias]).to_numpy()
                filas.append(
                    {
                        "segmento": seg,
                        "provincia": prov,
                        "anio": anio,
                        "ventana": nombre,
                        "razon": s.loc[dias].sum() / np.nansum(esperado),
                    }
                )
    return pd.DataFrame(filas)


def diferencia_con_zamora(v: pd.DataFrame) -> pd.DataFrame:
    """Razón de Loja menos razón de Zamora (control), por segmento, año y ventana."""
    ancho = v.pivot_table(
        index=["segmento", "ventana", "anio"], columns="provincia", values="razon"
    )
    ancho["loja_menos_zamora"] = ancho[LOJA] - ancho[ZAMORA]
    return ancho


def resumen(v: pd.DataFrame) -> pd.DataFrame:
    """Mediana de los años, por segmento, ventana y provincia, con la diferencia."""
    dif = diferencia_con_zamora(v)
    return dif.groupby(level=["segmento", "ventana"]).median()


# --- Mensual -----------------------------------------------------------------------------


def perfil_mensual(d: pd.DataFrame) -> pd.DataFrame:
    """Índice mensual de cada provincia (mes / promedio mensual de su año, años completos) y
    su cociente: Loja / Zamora > 1 en agosto-octubre sugiere un efecto propio de Loja."""
    m = d.assign(mes=d["dia"].dt.to_period("M").dt.to_timestamp())
    m = m.groupby(["segmento", "provincia", "mes"], as_index=False)["toneladas"].sum()
    m["anio"], m["m"] = m["mes"].dt.year, m["mes"].dt.month
    completos = m.groupby(["segmento", "provincia", "anio"])["m"].transform("size") == 12
    m = m[completos].copy()
    m["indice"] = m["toneladas"] / m.groupby(["segmento", "provincia", "anio"])[
        "toneladas"
    ].transform("mean")
    p = m.pivot_table(index=["segmento", "m"], columns="provincia", values="indice")
    p["loja_sobre_zamora"] = p[LOJA] / p[ZAMORA]
    return p


# --- Prueba en el modelo -----------------------------------------------------------------


def evaluar_modelo(raiz: Path | None = None) -> pd.DataFrame:
    """A y A + días de la Romería en el mes, sobre las mismas filas."""
    raiz = raiz or exp_a.raiz_lakehouse()
    serie = exp_a.cargar_serie()
    f = lakehouse.leer(raiz, "feature", "demanda_mensual")
    if VARIABLE not in f.columns:
        raise KeyError(f"Feature no tiene {VARIABLE}: correr ingenieria-caracteristicas")
    f["mes"] = pd.to_datetime(f["mes"]).astype("datetime64[ns]")
    datos = exp_a.tabla_modelado(serie).merge(
        f[["mes", "segmento", VARIABLE]], on=["mes", "segmento"], how="left"
    )
    datos[f"{VARIABLE}_rel"] = datos[VARIABLE] / exp_a.DIAS_MES_MEDIO
    base = exp_a.variables("relativa")
    kw = {"modo": "por_segmento", "escala": "relativa"}
    return pd.concat(
        [
            exp_a.evaluar("elastic_net", datos, features=base, **kw).assign(modelo=A),
            exp_a.evaluar("elastic_net", datos, features=[*base, f"{VARIABLE}_rel"], **kw).assign(
                modelo=VARIANTE
            ),
        ],
        ignore_index=True,
    )


def decidir(pred: pd.DataFrame, meses_confirmacion: int = 7, alfa: float = 0.05) -> pd.DataFrame:
    meses = sorted(pred["mes"].unique())
    corte = meses[len(meses) - meses_confirmacion]
    filas = []
    for seg, g in pred.groupby("segmento"):
        e = g.assign(ae=(g["pred"] - g["y"]).abs()).pivot_table(
            index="mes", columns="modelo", values="ae"
        )
        y = g.groupby("mes")["y"].first()
        conf = e.index >= corte

        def wape(col, sel, e=e, y=y):
            return e.loc[sel, col].sum() / y.loc[sel].sum() * 100

        todos = np.ones(len(e), dtype=bool)
        dif = e[A] - e[VARIANTE]
        p = wilcoxon(dif).pvalue if (dif != 0).any() else np.nan
        mejora = (wape(A, todos) - wape(VARIANTE, todos)) / wape(A, todos) * 100
        mejora_conf = (wape(A, conf) - wape(VARIANTE, conf)) / wape(A, conf) * 100
        filas.append(
            {
                "segmento": seg,
                "wape_A": wape(A, todos),
                "wape_A_romeria": wape(VARIANTE, todos),
                "mejora_%": mejora,
                "mejora_confirmacion_%": mejora_conf,
                "meses_en_que_gana": int((dif > 0).sum()),
                "meses": len(dif),
                "p_wilcoxon": p,
                "se_adopta": bool(mejora > 0 and mejora_conf > 0 and p < alfa),
            }
        )
    return pd.DataFrame(filas).set_index("segmento")
