"""Utilidades del análisis por provincia (notebook 13).

Exploración, no código de producción. La configuración A modela cada segmento con Loja y
Zamora Chinchipe juntas. La pregunta es si separar las provincias ayuda: Zamora no tiene la
época fría de la sierra y su agro es cacao, no arroz; y las variables externas son
provinciales.

**Paso 1, descriptivo.** Regla de asignación, fijada antes de mirar los datos (el paso 0 se
agregó después, cuando `provincia` entró a la lista blanca de la seudonimización; antes Curated
solo guardaba el cantón y la sucursal):

0. Si la línea trae `provincia` (la del cliente), se usa.
1. Si no, si el cantón es de Zamora Chinchipe, la línea es de Zamora; si es de Loja, de Loja.
2. Si no hay cantón, se usa la sucursal, pero solo si entre las líneas con provincia o cantón
   conocidos esa sucursal es al menos `PUREZA` de una provincia.
3. Si no, queda sin asignar.

**Paso 2, prueba declarada antes de ver el resultado.** Cada segmento se parte en dos series:
Zamora y el resto (Loja, más lo sin asignar y otras provincias, que se suponen casi todo Loja).
Se entrena A en cada serie y se suman los dos pronósticos. Se compara con A sobre el segmento
completo, **en el total del segmento**, que es lo que Lojagas necesita. Se adopta en un
segmento solo si baja el WAPE en todo el período y en los meses de confirmación y la prueba
pareada da p < 0,05.

Privacidad: usa las líneas de Curated (seudonimizadas), pero solo devuelve agregados por mes,
cantón o sucursal (nombres de lugares y de oficinas de Lojagas, no de clientes).
"""

from __future__ import annotations

import unicodedata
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

MAPA = Path("referencias/mapa_segmentos.csv")
LOJA, ZAMORA, SIN = "LOJA", "ZAMORA CHINCHIPE", "SIN ASIGNAR"
RESTO = "RESTO"
PUREZA = 0.95
SEP = "|"  # separa segmento y grupo en las series del paso 2: "domestico|ZAMORA CHINCHIPE"

# Cantones según la división política del INEC (sin tildes, en mayúsculas)
CANTONES = {
    LOJA: {
        "LOJA", "CALVAS", "CATAMAYO", "CELICA", "CHAGUARPAMBA", "ESPINDOLA", "GONZANAMA",
        "MACARA", "OLMEDO", "PALTAS", "PINDAL", "PUYANGO", "QUILANGA", "SARAGURO",
        "SOZORANGA", "ZAPOTILLO",
        "CHAHUARPAMBA",  # grafía de los datos de Lojagas; la del INEC es CHAGUARPAMBA
    },
    ZAMORA: {
        "ZAMORA", "CENTINELA DEL CONDOR", "CHINCHIPE", "EL PANGUI", "NANGARITZA", "PALANDA",
        "PAQUISHA", "YACUAMBI", "YANTZAZA", "YANZATZA",
    },
}  # fmt: skip


def _norm(texto) -> str:
    if texto is None or (isinstance(texto, float) and np.isnan(texto)) or pd.isna(texto):
        return ""
    sin_tildes = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.upper().replace("(", " ").replace(")", " ").split())


def provincia_de_canton(canton) -> str | None:
    """Provincia de un cantón, tolerando tildes, mayúsculas y agregados como
    "YANTZAZA (YANZATZA)". None si está vacío o es de otra provincia."""
    c = _norm(canton)
    if not c:
        return None
    for prov, nombres in CANTONES.items():
        if c in nombres or any(c.startswith(n + " ") for n in nombres):
            return prov
    return "OTRA"


def provincia_de_nombre(nombre) -> str | None:
    """Provincia a partir de la columna `provincia` del cliente. None si está vacía."""
    p = _norm(nombre)
    if not p:
        return None
    if p == "LOJA":
        return LOJA
    if p in ("ZAMORA CHINCHIPE", "ZAMORA"):
        return ZAMORA
    return "OTRA"


# --- Datos -------------------------------------------------------------------------------


def _ruta_mapa() -> Path:
    return MAPA if MAPA.exists() else Path("..") / MAPA


def lineas(raiz: Path | None = None) -> pd.DataFrame:
    """Líneas de GLP con segmento, toneladas con signo, mes, provincia, cantón y sucursal.

    `provincia` es None en las líneas de un Curated anterior a que la columna entrara a la
    lista blanca: la asignación vuelve entonces a la regla por cantón y sucursal."""
    raiz = raiz or exp_a.raiz_lakehouse()
    df = lakehouse.leer(raiz, "curated", "ventas_lineas")
    df = df[df["kg_glp"].fillna(0) > 0].copy()
    df["segmento"] = asignar_segmento(df, cargar_mapa_segmentos(_ruta_mapa()))
    df = df[df["segmento"] != EXCLUIR]
    signo = df["move_type"].map({"out_invoice": 1.0, "out_refund": -1.0})
    df["toneladas"] = signo * df["kg_glp"] / KG_POR_TONELADA
    df["mes"] = pd.to_datetime(df["fecha_factura"]).dt.to_period("M").dt.to_timestamp()
    for c in ("provincia", "canton", "sucursal"):
        if c not in df.columns:
            df[c] = None
    return df[["mes", "segmento", "toneladas", "provincia", "canton", "sucursal"]]


def asignar_provincia(df: pd.DataFrame, pureza: float = PUREZA) -> tuple[pd.Series, pd.DataFrame]:
    """Provincia de cada línea con la regla del módulo, y la tabla de sucursales usada."""
    por_lugar = df["canton"].map(provincia_de_canton)
    if "provincia" in df.columns:
        directa = df["provincia"].map(provincia_de_nombre)
        por_lugar = directa.where(directa.notna(), por_lugar)
    suc = _norm_series(df["sucursal"])
    conocidas = pd.DataFrame({"sucursal": suc, "prov": por_lugar, "t": df["toneladas"].abs()})
    conocidas = conocidas[conocidas["prov"].isin([LOJA, ZAMORA]) & (conocidas["sucursal"] != "")]
    mezcla = conocidas.pivot_table(
        index="sucursal", columns="prov", values="t", aggfunc="sum", fill_value=0.0
    ).reindex(columns=[LOJA, ZAMORA], fill_value=0.0)
    total = mezcla.sum(axis=1)
    mezcla["cuota_zamora_%"] = mezcla[ZAMORA] / total * 100
    mezcla["asigna"] = np.select(
        [mezcla[ZAMORA] / total >= pureza, mezcla[LOJA] / total >= pureza], [ZAMORA, LOJA], SIN
    )
    por_sucursal = suc.map(mezcla["asigna"]).fillna(SIN)
    prov = por_lugar.where(por_lugar.isin([LOJA, ZAMORA, "OTRA"]), por_sucursal)
    return prov.fillna(SIN), mezcla


def _norm_series(s: pd.Series) -> pd.Series:
    return s.map(_norm)


# --- Paso 1: descriptivo -----------------------------------------------------------------


def cobertura(df: pd.DataFrame, prov: pd.Series) -> pd.DataFrame:
    """Por segmento: qué parte de las toneladas tiene provincia, cantón y sucursal, y cuánta
    quedó asignada a Loja o a Zamora."""
    t = df["toneladas"].abs()
    provincia = df["provincia"] if "provincia" in df.columns else pd.Series(None, index=df.index)
    tabla = (
        pd.DataFrame(
            {
                "segmento": df["segmento"],
                "t": t,
                "con_provincia": t * (provincia.map(_norm) != ""),
                "con_canton": t * (df["canton"].map(_norm) != ""),
                "con_sucursal": t * (df["sucursal"].map(_norm) != ""),
                "asignada": t * prov.isin([LOJA, ZAMORA]),
            }
        )
        .groupby("segmento")[["t", "con_provincia", "con_canton", "con_sucursal", "asignada"]]
        .sum()
    )
    for c in ("con_provincia", "con_canton", "con_sucursal", "asignada"):
        tabla[f"{c}_%"] = tabla[c] / tabla["t"] * 100
    return tabla[["con_provincia_%", "con_canton_%", "con_sucursal_%", "asignada_%"]]


def reparto(df: pd.DataFrame, prov: pd.Series) -> pd.DataFrame:
    """Cuota de las toneladas de cada segmento por provincia asignada."""
    t = df.assign(prov=prov.to_numpy()).pivot_table(
        index="segmento", columns="prov", values="toneladas", aggfunc="sum", fill_value=0.0
    )
    return t.div(t.sum(axis=1), axis=0).mul(100)


def serie_por_grupo(df: pd.DataFrame, prov: pd.Series) -> pd.DataFrame:
    """Toneladas por mes, segmento y grupo (Zamora o resto)."""
    grupo = np.where(prov.to_numpy() == ZAMORA, ZAMORA, RESTO)
    s = (
        df.assign(grupo=grupo)
        .groupby(["mes", "segmento", "grupo"], as_index=False)["toneladas"]
        .sum()
    )
    meses = pd.date_range(s["mes"].min(), s["mes"].max(), freq="MS")
    rejilla = pd.MultiIndex.from_product(
        [meses, sorted(s["segmento"].unique()), [RESTO, ZAMORA]],
        names=["mes", "segmento", "grupo"],
    )
    return s.set_index(["mes", "segmento", "grupo"]).reindex(rejilla, fill_value=0.0).reset_index()


def perfiles(serie_grupo: pd.DataFrame) -> pd.DataFrame:
    """Por segmento: cuánto se parecen los perfiles estacionales de Zamora y del resto, y cuán
    irregular es cada serie (desvío medio frente a la media de los 12 meses anteriores)."""
    filas = []
    for seg, g in serie_grupo.groupby("segmento"):
        ancho = g.pivot_table(index="mes", columns="grupo", values="toneladas")
        anio = ancho.index.year
        completos = pd.Series(anio).map(pd.Series(anio).value_counts()).to_numpy() == 12
        a = ancho[completos]
        indice = a / a.groupby(a.index.year).transform("mean")
        perfil = indice.groupby(indice.index.month).mean()
        irregular = (ancho - ancho.shift(1).rolling(12).mean()).abs() / ancho
        filas.append(
            {
                "segmento": seg,
                "correlacion_perfiles": perfil[RESTO].corr(perfil[ZAMORA]),
                "amplitud_resto_%": (perfil[RESTO].max() - perfil[RESTO].min()) * 100,
                "amplitud_zamora_%": (perfil[ZAMORA].max() - perfil[ZAMORA].min()) * 100,
                "desvio_mensual_resto_%": irregular[RESTO].replace(np.inf, np.nan).mean() * 100,
                "desvio_mensual_zamora_%": irregular[ZAMORA].replace(np.inf, np.nan).mean() * 100,
                "meses_sin_venta_zamora": int((ancho[ZAMORA] <= 0).sum()),
            }
        )
    return pd.DataFrame(filas).set_index("segmento")


# --- Paso 2: prueba ----------------------------------------------------------------------


def evaluar_por_provincia(
    serie: pd.DataFrame,
    serie_grupo: pd.DataFrame,
    familia: str,
    *,
    modo: str,
    escala: str,
    horizonte: int = exp_a.HORIZONTE,
    min_entrenamiento: int = exp_a.MIN_ENTRENAMIENTO,
) -> pd.DataFrame:
    """Pronósticos del total de cada segmento: A sobre el segmento completo y la suma de A
    sobre Zamora y sobre el resto. Mismas filas y meses de prueba para las dos."""
    kw = {"modo": modo, "escala": escala, "horizonte": horizonte}
    kw["min_entrenamiento"] = min_entrenamiento
    pesos = exp_a.cargar_pesos_dias()

    junto = exp_a.evaluar(familia, exp_a.tabla_modelado(serie, horizonte), **kw)
    junto = junto.assign(modelo="A, provincias juntas")

    sg = serie_grupo.copy()
    sg["serie"] = sg["segmento"] + SEP + sg["grupo"]
    sg["dias_equiv"] = exp_a.dias_equivalentes(sg[["mes", "segmento"]], pesos).to_numpy()
    sg = sg.drop(columns="segmento").rename(columns={"serie": "segmento"})
    datos_partido = exp_a.tabla_modelado(sg, horizonte)
    # Un mes con nivel 0 (Zamora sin ventas en los 12 meses previos) no tiene escala relativa
    datos_partido = datos_partido.replace([np.inf, -np.inf], np.nan).dropna(subset=["y_rel"])
    partido = exp_a.evaluar(familia, datos_partido, **kw)
    partido[["segmento", "grupo"]] = partido["segmento"].str.split(SEP, expand=True)
    suma = partido.groupby(["mes", "segmento"], as_index=False)[["pred", "y"]].sum(min_count=2)
    suma = suma.dropna(subset=["pred", "y"])
    suma = suma.assign(modelo="A, por provincia (suma)", modo=modo, escala=escala)

    claves = ["mes", "segmento"]
    comunes = junto[claves].merge(suma[claves], on=claves)
    out = pd.concat([junto, suma], ignore_index=True).merge(comunes, on=claves)
    return out[["mes", "segmento", "modelo", "modo", "escala", "pred", "y"]]


def decidir(pred: pd.DataFrame, meses_confirmacion: int = 7, alfa: float = 0.05) -> pd.DataFrame:
    """Por segmento: WAPE del total con las provincias juntas y por provincia, en todo el
    período y en la confirmación, y prueba pareada de Wilcoxon."""
    from scipy.stats import wilcoxon

    meses = sorted(pred["mes"].unique())
    corte = meses[len(meses) - meses_confirmacion]
    filas = []
    for seg, g in pred.groupby("segmento"):
        e = g.assign(ae=(g["pred"] - g["y"]).abs()).pivot_table(
            index="mes", columns="modelo", values="ae"
        )
        y = g.groupby("mes")["y"].first()
        a, b = "A, provincias juntas", "A, por provincia (suma)"

        def wape(col, sel, e=e, y=y):
            return e.loc[sel, col].sum() / y.loc[sel].sum() * 100

        todos, conf = e.index, e.index[e.index >= corte]
        dif = e[a] - e[b]
        p = wilcoxon(dif).pvalue if (dif != 0).any() else np.nan
        mejora = (wape(a, todos) - wape(b, todos)) / wape(a, todos) * 100
        mejora_conf = (wape(a, conf) - wape(b, conf)) / wape(a, conf) * 100
        filas.append(
            {
                "segmento": seg,
                "wape_juntas": wape(a, todos),
                "wape_por_provincia": wape(b, todos),
                "mejora_%": mejora,
                "mejora_confirmacion_%": mejora_conf,
                "meses_en_que_gana": int((dif > 0).sum()),
                "meses": len(dif),
                "p_wilcoxon": p,
                "se_adopta": bool(mejora > 0 and mejora_conf > 0 and p < alfa),
            }
        )
    return pd.DataFrame(filas).set_index("segmento")
