"""Utilidades del análisis del segmento industrial (notebook 10).

Exploración, no código de producción. El industrial casi no tiene estacionalidad (notebook
03), la configuración A no supera al estacional (notebook 06) y en el experimento B la media
de los últimos 12 meses le ganó a todo (notebook 08). Preguntas:

1. ¿Cuánta estacionalidad estable tiene cada segmento?
2. ¿Cuántos clientes hay y cuánto pesan los más grandes?
3. ¿El ruido mensual viene de unos pocos clientes?
4. ¿Qué método conviene: copiar el mismo mes del año anterior o seguir el nivel reciente?

Privacidad: usa las líneas de Curated, que ya vienen seudonimizadas, pero todas las funciones
devuelven solo agregados por mes (conteos, toneladas, cuotas). Ningún identificador de cliente
sale de este módulo, ni siquiera seudonimizado.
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

SEGMENTO = "industrial"
TABLA_LINEAS = "ventas_lineas"
MAPA = Path("referencias/mapa_segmentos.csv")
CLIENTE = "cliente_id"  # seudonimizado con HMAC en la curación
GRANDES = 5  # "clientes grandes": los cinco de más volumen en todo el período
REFERENCIA = ("estacional_dias", "referencia", "toneladas")  # método del segmento (nb 06)


# --- Datos -------------------------------------------------------------------------------


def _ruta_mapa() -> Path:
    # El notebook corre desde notebooks/; el mapa está en la raíz del repo
    return MAPA if MAPA.exists() else Path("..") / MAPA


def lineas_segmento(raiz: Path | None = None, segmento: str = SEGMENTO) -> pd.DataFrame:
    """Líneas de GLP del segmento con toneladas con signo. Uso interno: no se muestra."""
    raiz = raiz or exp_a.raiz_lakehouse()
    lineas = lakehouse.leer(raiz, "curated", TABLA_LINEAS)
    df = lineas[lineas["kg_glp"].fillna(0) > 0].copy()
    df["segmento"] = asignar_segmento(df, cargar_mapa_segmentos(_ruta_mapa()))
    df = df[(df["segmento"] != EXCLUIR) & (df["segmento"] == segmento)]
    signo = df["move_type"].map({"out_invoice": 1.0, "out_refund": -1.0})
    df["toneladas"] = signo * df["kg_glp"] / KG_POR_TONELADA
    df["mes"] = pd.to_datetime(df["fecha_factura"]).dt.to_period("M").dt.to_timestamp()
    return df[["mes", CLIENTE, "canal_venta", "toneladas"]]


def _por_cliente(lineas: pd.DataFrame) -> pd.DataFrame:
    return lineas.groupby(["mes", CLIENTE], as_index=False)["toneladas"].sum()


# --- 1. Estacionalidad -------------------------------------------------------------------


def estabilidad_estacional(serie: pd.DataFrame) -> pd.DataFrame:
    """Por segmento: cuánto se parecen entre sí los perfiles mensuales de los años completos.

    Perfil de un año = toneladas de cada mes / promedio mensual de ese año. Se mide la
    correlación entre los perfiles de cada par de años: cerca de 1, el patrón se repite y
    copiar el mismo mes del año anterior tiene sentido; cerca de 0, cada año tiene su
    propio patrón y lo que se copia es ruido.
    """
    filas = []
    for segmento, g in serie.groupby("segmento"):
        s = g.set_index("mes")["toneladas"]
        tabla = pd.DataFrame({"anio": s.index.year, "m": s.index.month, "t": s.to_numpy()})
        completos = tabla.groupby("anio")["m"].transform("size") == 12
        tabla = tabla[completos]
        tabla["indice"] = tabla["t"] / tabla.groupby("anio")["t"].transform("mean")
        perfiles = tabla.pivot_table(index="m", columns="anio", values="indice")
        corr = perfiles.corr().to_numpy()
        pares = corr[np.triu_indices_from(corr, k=1)]
        amplitud = perfiles.mean(axis=1)
        filas.append(
            {
                "segmento": segmento,
                "anios_completos": perfiles.shape[1],
                "correlacion_media_entre_anios": float(np.mean(pares)) if len(pares) else np.nan,
                "correlacion_minima": float(np.min(pares)) if len(pares) else np.nan,
                "amplitud_del_perfil_%": float((amplitud.max() - amplitud.min()) * 100),
            }
        )
    return pd.DataFrame(filas).set_index("segmento")


# --- 2. Clientes -------------------------------------------------------------------------


def clientes_por_mes(lineas: pd.DataFrame) -> pd.DataFrame:
    """Clientes con compra neta positiva y cuota de los más grandes de cada mes."""
    pc = _por_cliente(lineas)
    pc = pc[pc["toneladas"] > 0]
    filas = []
    for mes, g in pc.groupby("mes"):
        t = g["toneladas"].sort_values(ascending=False).to_numpy()
        total = t.sum()
        filas.append(
            {
                "mes": mes,
                "toneladas": total,
                "clientes": len(t),
                "cuota_top1_%": t[:1].sum() / total * 100,
                "cuota_top5_%": t[:5].sum() / total * 100,
                "cuota_top10_%": t[:10].sum() / total * 100,
            }
        )
    return pd.DataFrame(filas).set_index("mes")


def concentracion_periodo(lineas: pd.DataFrame) -> pd.Series:
    """Cuota de los clientes más grandes en el volumen de todo el período."""
    por_cliente = lineas.groupby(CLIENTE)["toneladas"].sum().sort_values(ascending=False)
    total = por_cliente.sum()
    return pd.Series(
        {
            "clientes_en_el_periodo": len(por_cliente),
            "cuota_top1_%": por_cliente.iloc[:1].sum() / total * 100,
            "cuota_top5_%": por_cliente.iloc[:5].sum() / total * 100,
            "cuota_top10_%": por_cliente.iloc[:10].sum() / total * 100,
            "clientes_para_el_80_%": int((por_cliente.cumsum() / total < 0.8).sum() + 1),
        }
    )


# --- 3. ¿De dónde viene el ruido? ---------------------------------------------------------


def origen_del_ruido(lineas: pd.DataFrame, grandes: int = GRANDES) -> pd.DataFrame:
    """Desvío de cada mes frente a la media de los 12 meses anteriores, separado en lo que
    aportan los `grandes` clientes de más volumen y el resto.

    Si los grandes explican la mayor parte del desvío con una fracción menor del volumen, el
    ruido del segmento es la compra irregular de unos pocos clientes: algo que ninguna
    variable de calendario, clima o precios puede anticipar.
    """
    por_cliente = lineas.groupby(CLIENTE)["toneladas"].sum().sort_values(ascending=False)
    top = set(por_cliente.index[:grandes])
    grupo = np.where(lineas[CLIENTE].isin(top), "grandes", "resto")
    mensual = (
        lineas.assign(grupo=grupo)
        .pivot_table(index="mes", columns="grupo", values="toneladas", aggfunc="sum")
        .fillna(0.0)
        .asfreq("MS", fill_value=0.0)
    )
    mensual["total"] = mensual.sum(axis=1)
    desvio = mensual - mensual.shift(1).rolling(12).mean()
    out = desvio.add_prefix("desvio_").join(mensual[["total"]]).dropna()
    out["cuota_grandes_en_volumen_%"] = mensual["grandes"] / mensual["total"] * 100
    return out


def resumen_ruido(origen: pd.DataFrame) -> pd.Series:
    abs_total = origen["desvio_total"].abs().sum()
    return pd.Series(
        {
            "meses": len(origen),
            "cuota_grandes_en_volumen_%": origen["cuota_grandes_en_volumen_%"].mean(),
            "cuota_grandes_en_el_desvio_%": origen["desvio_grandes"].abs().sum()
            / (origen["desvio_grandes"].abs().sum() + origen["desvio_resto"].abs().sum())
            * 100,
            "desvio_medio_t": abs_total / len(origen),
            "desvio_medio_%": (origen["desvio_total"].abs() / origen["total"]).mean() * 100,
        }
    )


def meses_atipicos(origen: pd.DataFrame, lineas: pd.DataFrame, umbral: float = 2.5) -> pd.DataFrame:
    """Meses cuyo desvío supera `umbral` desviaciones absolutas medianas, con lo que aportó
    cada grupo y la mezcla de canales del mes."""
    d = origen["desvio_total"]
    mad = (d - d.median()).abs().median()
    atipicos = origen[(d - d.median()).abs() > umbral * 1.4826 * mad].copy()
    canales = lineas.pivot_table(
        index="mes", columns="canal_venta", values="toneladas", aggfunc="sum"
    ).fillna(0.0)
    cuota_canal = canales.div(canales.sum(axis=1), axis=0).mul(100).add_prefix("canal_%_")
    return atipicos[["total", "desvio_total", "desvio_grandes", "desvio_resto"]].join(
        cuota_canal, how="left"
    )


# --- 4. Métodos --------------------------------------------------------------------------


def tabla_metodos(serie: pd.DataFrame, horizonte: int = exp_a.HORIZONTE) -> pd.DataFrame:
    """Las filas de la configuración A con la media de los 6 meses cerrados agregada.

    La media se calcula sobre la serie completa (como `media_3` y `media_12`) y después se
    une: así las primeras filas de la tabla también tienen sus 6 meses de historia.
    """
    datos = exp_a.tabla_modelado(serie, horizonte)
    completa = serie.sort_values(["segmento", "mes"]).copy()
    completa["media_6"] = completa.groupby("segmento")["toneladas"].transform(
        lambda s: s.shift(horizonte).rolling(6).mean()
    )
    return datos.merge(
        completa[["mes", "segmento", "media_6"]],
        on=["mes", "segmento"],
        how="left",
        validate="one_to_one",
    )


def evaluar_metodos(
    datos: pd.DataFrame,
    familia: str,
    *,
    modo: str,
    escala: str,
    horizonte: int = exp_a.HORIZONTE,
    min_entrenamiento: int = exp_a.MIN_ENTRENAMIENTO,
) -> pd.DataFrame:
    """Walk-forward de las referencias, las medias de 3 y 6 meses y la configuración A."""
    kw = {"horizonte": horizonte, "min_entrenamiento": min_entrenamiento}
    cols = sorted(
        {f"lag_{horizonte}", "lag_12", "media_3", "media_6", "media_12", "estacional_dias"}
    )
    partes = [exp_a.evaluar_referencias(datos, **kw)]
    for c in ("media_3", "media_6"):
        p = exp_a.evaluar(c, datos, features=cols, fabrica=lambda c=c: exp_a.Columna(c), **kw)
        partes.append(p.assign(modo="referencia"))
    partes.append(exp_a.evaluar(familia, datos, modo=modo, escala=escala, **kw).assign(modelo="A"))
    return pd.concat(partes, ignore_index=True)


def decidir_metodo(
    pred: pd.DataFrame,
    segmento: str,
    candidatos: list[tuple[str, str, str]],
    *,
    referencia: tuple[str, str, str] = REFERENCIA,
    meses_confirmacion: int = 7,
    alfa: float = 0.05,
) -> pd.DataFrame:
    """Cada candidato frente al método actual del segmento, con la regla del notebook 06.

    Se adopta solo si baja el WAPE en todo el período y en los meses de confirmación, y si la
    prueba pareada da p < alfa / número de candidatos (corrección de Bonferroni).
    """
    meses = sorted(pred["mes"].unique())
    corte = meses[len(meses) - meses_confirmacion]
    todo = exp_a.comparar(pred, referencia=referencia)
    conf = exp_a.comparar(pred[pred["mes"] >= corte], referencia=referencia)
    umbral = alfa / len(candidatos)
    filas = []
    for c in candidatos:
        pareada = exp_a.prueba_pareada(pred, c, referencia)
        mejora = todo.loc[c, f"mejora_{segmento}"]
        mejora_conf = conf.loc[c, f"mejora_{segmento}"]
        p = pareada.loc[segmento, "p_wilcoxon"]
        filas.append(
            {
                "candidato": " · ".join(c),
                "wape_referencia": todo.loc[referencia, segmento],
                "wape_candidato": todo.loc[c, segmento],
                "mejora_%": mejora,
                "mejora_confirmacion_%": mejora_conf,
                "meses_en_que_gana": pareada.loc[segmento, "meses_en_que_gana"],
                "meses": pareada.loc[segmento, "meses"],
                "p_wilcoxon": p,
                "umbral_p": umbral,
                "se_adopta": bool(mejora > 0 and mejora_conf > 0 and p < umbral),
            }
        )
    return pd.DataFrame(filas).set_index("candidato")


# --- 5. Precios de Petroecuador -------------------------------------------------------------

TABLA_PETROECUADOR = "petroecuador_mensual"
# Choque del diésel: desde el período del 12 de abril de 2026 el diésel premium industrial pasó
# de ~3,1 a ~4,8 USD/gal (+54 %) y siguió subiendo; el GLP industrial subió menos
CHOQUE = pd.Timestamp("2026-04-01")
MESES_ARRANQUE = 6  # los primeros meses de la serie todos los clientes parecen "nuevos"


def cargar_petroecuador(raiz: Path | None = None) -> pd.DataFrame:
    raiz = raiz or exp_a.raiz_lakehouse()
    petro = lakehouse.leer(raiz, "curated", TABLA_PETROECUADOR)
    petro["mes"] = pd.to_datetime(petro["mes"]).astype("datetime64[ns]")
    return petro.set_index("mes").sort_index()


def clientes_nuevos(lineas: pd.DataFrame) -> pd.DataFrame:
    """Por mes: clientes que compran por primera vez y toneladas de los clientes recientes
    (primera compra en los últimos 12 meses). Es el canal de la sustitución: una industria que
    cambia su caldero de diésel a GLP aparece como cliente nuevo.

    Los primeros `MESES_ARRANQUE` meses quedan vacíos: ahí cualquier cliente parece nuevo.
    """
    pc = _por_cliente(lineas)
    pc = pc[pc["toneladas"] > 0]
    primera = pc.groupby(CLIENTE)["mes"].min().rename("primera")
    pc = pc.join(primera, on=CLIENTE)
    meses = pd.date_range(pc["mes"].min(), pc["mes"].max(), freq="MS")
    nuevos = primera.value_counts().reindex(meses, fill_value=0)
    recientes = pc[pc["mes"] - pc["primera"] < pd.Timedelta(days=365)]
    t_recientes = recientes.groupby("mes")["toneladas"].sum().reindex(meses, fill_value=0.0)
    total = pc.groupby("mes")["toneladas"].sum().reindex(meses)
    out = pd.DataFrame(
        {
            "clientes_nuevos": nuevos,
            "toneladas_clientes_recientes": t_recientes,
            "cuota_clientes_recientes_%": t_recientes / total * 100,
        }
    )
    out.iloc[:MESES_ARRANQUE] = np.nan
    return out


def precios_y_ventas(
    serie: pd.DataFrame, petro: pd.DataFrame, lineas: pd.DataFrame
) -> pd.DataFrame:
    """Una fila por mes: precios, ratio GLP/diésel, toneladas y crecimiento interanual de cada
    segmento, y clientes nuevos del industrial."""
    ancho = serie.pivot_table(index="mes", columns="segmento", values="toneladas")
    interanual = (ancho / ancho.shift(12) - 1).mul(100).add_prefix("interanual_%_")
    tabla = petro[
        ["glp_industrial_usd_kg", "diesel_premium_industrial_usd_gal", "ratio_glp_diesel_energia"]
    ].copy()
    tabla["ratio_interanual_%"] = (
        tabla["ratio_glp_diesel_energia"] / tabla["ratio_glp_diesel_energia"].shift(12) - 1
    ) * 100
    return (
        tabla.join(ancho.add_prefix("t_"), how="inner")
        .join(interanual, how="left")
        .join(clientes_nuevos(lineas), how="left")
    )


def antes_y_despues(tabla: pd.DataFrame, choque: pd.Timestamp = CHOQUE) -> pd.DataFrame:
    """Promedios antes y después del choque del diésel, sobre el mismo número de meses.

    Para las ventas se usa el crecimiento interanual (frente al mismo mes del año anterior):
    así la estacionalidad no se confunde con el choque. El doméstico sirve de control, porque
    su precio está fijo por decreto: lo que cambia en los dos segmentos a la vez (economía,
    cortes de luz) no es efecto del diésel. La última columna es la diferencia en diferencias.
    """
    despues = tabla[tabla.index >= choque]
    n = len(despues)
    antes = tabla[tabla.index < choque].tail(n)
    columnas = [c for c in tabla.columns if c.startswith("interanual_%_")]
    columnas += [
        "glp_industrial_usd_kg",
        "diesel_premium_industrial_usd_gal",
        "ratio_glp_diesel_energia",
        "clientes_nuevos",
        "cuota_clientes_recientes_%",
    ]
    out = pd.DataFrame(
        {
            f"antes ({antes.index.min():%Y-%m} a {antes.index.max():%Y-%m})": antes[
                columnas
            ].mean(),
            f"después ({despues.index.min():%Y-%m} a {despues.index.max():%Y-%m})": despues[
                columnas
            ].mean(),
        }
    )
    out["cambio"] = out.iloc[:, 1] - out.iloc[:, 0]
    return out


def diferencia_en_diferencias(tabla: pd.DataFrame, choque: pd.Timestamp = CHOQUE) -> pd.Series:
    """Cambio del crecimiento interanual de cada segmento menos el del doméstico (control)."""
    cambio = antes_y_despues(tabla, choque)["cambio"]
    control = cambio["interanual_%_domestico"]
    segmentos = [c for c in cambio.index if c.startswith("interanual_%_") and "domestico" not in c]
    return pd.Series(
        {c.removeprefix("interanual_%_"): cambio[c] - control for c in segmentos},
        name="diferencia_en_diferencias_pp",
    )


def correlacion_rezagada(tabla: pd.DataFrame, max_rezago: int = 6) -> pd.DataFrame:
    """Correlación entre el cambio interanual del ratio GLP/diésel k meses antes y el
    crecimiento interanual de las ventas de cada segmento.

    Signo esperado en el industrial: negativo (GLP relativamente más barato, más ventas). El
    doméstico es el placebo: su precio no se mueve, así que no debería responder. Con ~30
    meses y series autocorrelacionadas, la banda ±2/√n es optimista.
    """
    filas = []
    segmentos = [c for c in tabla.columns if c.startswith("interanual_%_")]
    for k in range(max_rezago + 1):
        x = tabla["ratio_interanual_%"].shift(k)
        fila = {"rezago_meses": k}
        for c in segmentos:
            par = pd.concat([x, tabla[c]], axis=1).dropna()
            fila[c.removeprefix("interanual_%_")] = par.iloc[:, 0].corr(par.iloc[:, 1])
            fila["n"] = len(par)
        filas.append(fila)
    out = pd.DataFrame(filas).set_index("rezago_meses")
    out["banda_±"] = 2 / np.sqrt(out["n"])
    return out
