"""Utilidades de la prueba de actividad económica de Loja (notebook 16).

Exploración, no código de producción. El objetivo funcional de la tesis promete variables
demográficas y económicas. La población del INEC es anual y crece en forma lisa (la capta el
nivel de la serie), así que se justifica no usarla. Para la economía hay datos mensuales por
provincia: las ventas declaradas en el formulario 104 del SRI (datos abiertos, agregados por
mes, provincia, cantón y sección CIIU).

**Prueba declarada el 7 de diciembre de 2026, antes de mirar los datos:**

- Doméstico: A + variación interanual de las ventas totales declaradas en Loja.
- Industrial: A + variación interanual de las ventas de manufactura (C) y de alojamiento y
  servicio de comidas (I) en Loja, los sectores que usan GLP industrial.
- Rezago de 3 meses: la declaración de un mes se presenta durante el siguiente y el SRI
  publica con demora.
- Regla del notebook 06 con p < 0,05 / 2 (dos pruebas).

Zamora Chinchipe no se usa: su economía declarada es casi toda minería a gran escala, que no
tiene relación con el gas de los hogares. Las ventas se asignan a la provincia del domicilio
fiscal del contribuyente, no a la del lugar donde ocurre la actividad.

Los archivos del SRI cambian de formato entre años (separador | o coma; codificación latin-1
o UTF-8; columnas de tarifa 12 o gravada). `leer` los normaliza y usa solo TOTAL_VENTAS.
"""

from __future__ import annotations

import io
import unicodedata
from pathlib import Path

import exp_a
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

from lojagas.ml.modelos.catalogo import con_imputacion

PROVINCIA = "LOJA"
SECTORES_INDUSTRIAL = ("C", "I")
REZAGO = 3
A = "A"
VARIANTES = {
    "domestico": ("A + ventas totales de Loja", "sri_total_var12"),
    "industrial": ("A + ventas de manufactura y comidas de Loja", "sri_ci_var12"),
}
ALFA = 0.05


# --- Lectura -----------------------------------------------------------------------------


def _norm(texto) -> str:
    sin_tildes = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.upper().split())


def leer(ruta: Path) -> pd.DataFrame:
    """Un archivo anual del SRI, en columnas comunes: anio, mes, sector, provincia, canton,
    ventas (USD)."""
    crudo = Path(ruta).read_bytes()
    try:
        texto = crudo.decode("utf-8")
    except UnicodeDecodeError:
        texto = crudo.decode("latin-1")
    primera = texto.splitlines()[0]
    sep = "|" if primera.count("|") > primera.count(",") else ","
    df = pd.read_csv(io.StringIO(texto), sep=sep, dtype=str)
    df.columns = ["ANIO", *[_norm(c) for c in df.columns[1:]]]
    # Coma decimal y sin separador de miles en todos los años
    ventas = df["TOTAL_VENTAS"].str.replace(",", ".", regex=False)
    return pd.DataFrame(
        {
            "anio": df["ANIO"].astype(int),
            "mes_num": df["MES"].astype(int),
            "sector": df["CODIGO_SECTOR_N1"].str.strip(),
            "provincia": df["PROVINCIA"].map(_norm),
            "canton": df["CANTON"].map(_norm),
            "ventas": pd.to_numeric(ventas),
        }
    )


def leer_carpeta(carpeta: Path, patron: str = "sri_ventas_20*.csv") -> pd.DataFrame:
    archivos = sorted(Path(carpeta).glob(patron))
    if not archivos:
        raise FileNotFoundError(f"No hay archivos {patron} en {carpeta}")
    df = pd.concat([leer(a) for a in archivos], ignore_index=True)
    df["mes"] = pd.to_datetime(dict(year=df["anio"], month=df["mes_num"], day=1))
    return df


def serie_loja(sri: pd.DataFrame) -> pd.DataFrame:
    """Ventas mensuales de Loja: totales y de los sectores del industrial (millones de USD)."""
    loja = sri[sri["provincia"] == PROVINCIA]
    total = loja.groupby("mes")["ventas"].sum()
    ci = loja[loja["sector"].isin(SECTORES_INDUSTRIAL)].groupby("mes")["ventas"].sum()
    meses = pd.date_range(total.index.min(), total.index.max(), freq="MS")
    out = pd.DataFrame({"total": total, "manufactura_y_comidas": ci}).reindex(meses) / 1e6
    out.index.name = "mes"
    return out


def cobertura(sri: pd.DataFrame) -> pd.DataFrame:
    """Meses publicados por año, para saber hasta dónde llegan los datos."""
    g = sri.groupby("anio")["mes_num"]
    return pd.DataFrame({"meses": g.nunique(), "primer_mes": g.min(), "ultimo_mes": g.max()})


def variables(serie: pd.DataFrame, rezago: int = REZAGO) -> pd.DataFrame:
    """Variación interanual de las ventas, con el rezago aplicado: la fila del mes t lleva la
    variación del mes t − rezago frente a t − rezago − 12."""
    var = serie / serie.shift(12) - 1
    corrida = var.shift(rezago)
    return pd.DataFrame(
        {
            "sri_total_var12": corrida["total"],
            "sri_ci_var12": corrida["manufactura_y_comidas"],
        }
    )


# --- Prueba ------------------------------------------------------------------------------


def evaluar(serie_glp: pd.DataFrame, vars_sri: pd.DataFrame) -> pd.DataFrame:
    """A y A + la variable de cada segmento, sobre las mismas filas. Los meses sin dato del
    SRI (al inicio, o los últimos si el SRI no publicó) se imputan dentro de cada partición."""
    datos = exp_a.tabla_modelado(serie_glp).merge(vars_sri.reset_index(), on="mes", how="left")
    base = exp_a.variables("relativa")
    kw = {"modo": "por_segmento", "escala": "relativa"}
    partes = [exp_a.evaluar("elastic_net", datos, features=base, **kw).assign(modelo=A)]
    for seg, (nombre, col) in VARIANTES.items():
        p = exp_a.evaluar(
            "elastic_net",
            datos,
            features=[*base, col],
            fabrica=lambda: con_imputacion(exp_a.crear_modelo("elastic_net", exp_a.HORIZONTE)),
            **kw,
        )
        partes.append(p[p["segmento"] == seg].assign(modelo=nombre))
    return pd.concat(partes, ignore_index=True)


def decidir(pred: pd.DataFrame, meses_confirmacion: int = 7) -> pd.DataFrame:
    umbral = ALFA / len(VARIANTES)
    filas = []
    for seg, (nombre, _) in VARIANTES.items():
        g = pred[(pred["segmento"] == seg) & pred["modelo"].isin([A, nombre])]
        e = g.assign(ae=(g["pred"] - g["y"]).abs()).pivot_table(
            index="mes", columns="modelo", values="ae"
        )
        y = g.groupby("mes")["y"].first()
        meses = sorted(e.index)
        conf = e.index >= meses[len(meses) - meses_confirmacion]
        todos = np.ones(len(e), dtype=bool)

        def wape(col, sel, e=e, y=y):
            return e.loc[sel, col].sum() / y.loc[sel].sum() * 100

        dif = e[A] - e[nombre]
        p = wilcoxon(dif).pvalue if (dif != 0).any() else np.nan
        mejora = (wape(A, todos) - wape(nombre, todos)) / wape(A, todos) * 100
        mejora_conf = (wape(A, conf) - wape(nombre, conf)) / wape(A, conf) * 100
        filas.append(
            {
                "segmento": seg,
                "variante": nombre,
                "wape_A": wape(A, todos),
                "wape_variante": wape(nombre, todos),
                "mejora_%": mejora,
                "mejora_confirmacion_%": mejora_conf,
                "meses_en_que_gana": int((dif > 0).sum()),
                "meses": len(dif),
                "p_wilcoxon": p,
                "umbral_p": umbral,
                "se_adopta": bool(mejora > 0 and mejora_conf > 0 and p < umbral),
            }
        )
    return pd.DataFrame(filas).set_index("segmento")


def correlaciones(serie_glp: pd.DataFrame, serie_sri: pd.DataFrame, max_rezago: int = 6):
    """Correlación entre la variación interanual de las ventas de Loja k meses antes y la del
    GLP de cada segmento (descriptivo; la banda ±2/√n es optimista)."""
    glp = serie_glp.pivot_table(index="mes", columns="segmento", values="toneladas")
    glp_var = glp / glp.shift(12) - 1
    sri_var = serie_sri / serie_sri.shift(12) - 1
    filas = []
    for k in range(max_rezago + 1):
        fila = {"rezago_meses": k}
        for seg, col in (("domestico", "total"), ("industrial", "manufactura_y_comidas")):
            par = pd.concat([sri_var[col].shift(k), glp_var[seg]], axis=1).dropna()
            fila[f"{seg} vs {col}"] = par.iloc[:, 0].corr(par.iloc[:, 1])
            fila["n"] = len(par)
        filas.append(fila)
    out = pd.DataFrame(filas).set_index("rezago_meses")
    out["banda_±"] = 2 / np.sqrt(out["n"])
    return out
