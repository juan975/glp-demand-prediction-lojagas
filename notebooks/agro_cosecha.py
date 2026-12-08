"""Utilidades del análisis de campañas agrícolas del segmento agroindustrial (notebook 09).

Exploración descriptiva, no código de producción. Pregunta: en las campañas de 2023 a 2026,
¿hubo años de clima extremo (seco, excesivo, caluroso) en la temporada de cada cultivo, y qué
pasó con las ventas de GLP agroindustrial en sus meses de secado?

Cada campaña se define por los meses de secado (cuando los secaderos compran GLP) y la
ventana de clima de su temporada de crecimiento. La ventana termina, como tarde, en el último
mes publicado al predecir el primer mes de secado (el clima entra con rezago 3, ADR-0014): así
lo que se encuentre aquí se podría usar después en el modelo sin fuga.

El clima de una ventana se compara con el de esos mismos meses en 1991-2020: el percentil dice
si fue un año normal o extremo para esa época. Lo normal es bueno para el cultivo; los dos
extremos, no (falta de agua o exceso que inunda; calor en la floración o el llenado).
"""

from __future__ import annotations

from dataclasses import dataclass

import exp_a
import numpy as np
import pandas as pd

from lojagas.comun import lakehouse

TABLA_CLIMA = "clima_mensual"
PROVINCIA = "LOJA"
NORMAL = (1991, 2020)
REZAGO_CLIMA = 3
EXTREMO = 0.2  # el 20 % de años más secos (o más lluviosos, o más cálidos) de 1991-2020


@dataclass(frozen=True)
class Campana:
    nombre: str
    meses_secado: tuple[int, ...]  # meses del año de la cosecha
    ventana: tuple[int, ...]  # meses de la ventana de clima, en orden
    desfase_anio: int  # 0: la ventana es del mismo año de la cosecha; -1: del año anterior
    fuente: str


# Fechas de siembra y cosecha de fuentes locales (ver el notebook 09 para las referencias).
# Un mes de la ventana mayor que el primer mes de secado pertenece al año anterior.
CAMPANAS = (
    Campana(
        "arroz_invierno",
        (5, 6),
        (12, 1, 2),
        0,
        "Macará: siembra en enero, cosecha en junio (UTPL); cosecha desde mayo en 2026",
    ),
    Campana(
        "arroz_verano",
        (10, 11, 12),
        (5, 6, 7),
        0,
        "Macará: siembra en julio, cosecha en noviembre-diciembre; piladoras secando en nov-2026."
        " La ventana llega hasta julio: es lo publicado al predecir octubre",
    ),
    Campana(
        "maiz",
        (6, 7, 8),
        (1, 2, 3),
        0,
        "Pindal: siembra en enero, cosecha de mediados de junio a agosto",
    ),
    Campana(
        "cafe",
        (5, 6, 7, 8),
        (10, 11, 12),
        -1,
        "Espíndola y Quilanga: cosecha de mayo a agosto; floración estimada (por confirmar)",
    ),
)


def _meses_ventana(campana: Campana, anio: int) -> list[pd.Timestamp]:
    """Primer día de cada mes de la ventana de la campaña cosechada en `anio`."""
    base = anio + campana.desfase_anio
    primero = campana.meses_secado[0]
    meses = []
    for m in campana.ventana:
        # Con la ventana en el mismo año, un mes posterior al secado es del año anterior
        a = base - 1 if (campana.desfase_anio == 0 and m > primero) else base
        meses.append(pd.Timestamp(year=a, month=m, day=1))
    return meses


def verificar_disponibilidad(campana: Campana) -> None:
    """Falla si la ventana usa un mes que no estaría publicado al predecir el primer secado."""
    anio = 2025
    primer_secado = pd.Timestamp(year=anio, month=campana.meses_secado[0], day=1)
    ultimo = max(_meses_ventana(campana, anio))
    limite = primer_secado - pd.DateOffset(months=REZAGO_CLIMA)
    if ultimo > limite:
        raise AssertionError(
            f"{campana.nombre}: la ventana termina en {ultimo:%m}, pero al predecir "
            f"{primer_secado:%m} solo hay clima hasta {limite:%m}"
        )


# --- Clima -------------------------------------------------------------------------------


def cargar_clima(raiz=None, provincia: str = PROVINCIA) -> pd.DataFrame:
    raiz = raiz or exp_a.raiz_lakehouse()
    clima = lakehouse.leer(raiz, "curated", TABLA_CLIMA)
    clima = clima[clima["provincia"] == provincia].copy()
    clima["mes"] = pd.to_datetime(clima["mes"]).astype("datetime64[ns]")
    return clima.set_index("mes").sort_index()


def clima_de_ventana(clima: pd.DataFrame, campana: Campana, anio: int) -> dict | None:
    """Lluvia total y temperatura media de la ventana; None si falta algún mes."""
    meses = _meses_ventana(campana, anio)
    if not all(m in clima.index for m in meses):
        return None
    tramo = clima.loc[meses]
    return {
        "lluvia_mm": float(tramo["precip_mm"].sum()),
        "temp_c": float(tramo["temp_media_c"].mean()),
        "preliminar": bool(tramo["preliminar"].any()),
    }


def _percentil(valor: float, historia: np.ndarray) -> float:
    """Fracción de años de la normal con un valor menor (0 = el más bajo, 1 = el más alto)."""
    return float((historia < valor).mean() + 0.5 * (historia == valor).mean())


def _clase(percentil: float, bajo: str, alto: str) -> str:
    if percentil < EXTREMO:
        return bajo
    if percentil > 1 - EXTREMO:
        return alto
    return "normal"


def tabla_campanas(clima: pd.DataFrame, anios: range) -> pd.DataFrame:
    """Una fila por campaña y año: clima de la ventana frente a 1991-2020."""
    filas = []
    for campana in CAMPANAS:
        verificar_disponibilidad(campana)
        historia = [clima_de_ventana(clima, campana, a) for a in range(NORMAL[0], NORMAL[1] + 1)]
        historia = [h for h in historia if h is not None]
        lluvias = np.array([h["lluvia_mm"] for h in historia])
        temps = np.array([h["temp_c"] for h in historia])
        for anio in anios:
            v = clima_de_ventana(clima, campana, anio)
            if v is None:
                continue
            p_lluvia = _percentil(v["lluvia_mm"], lluvias)
            p_temp = _percentil(v["temp_c"], temps)
            filas.append(
                {
                    "campana": campana.nombre,
                    "anio": anio,
                    "ventana": "-".join(f"{m:%m/%y}" for m in _meses_ventana(campana, anio)),
                    "lluvia_mm": v["lluvia_mm"],
                    "lluvia_normal_mm": float(np.median(lluvias)),
                    "lluvia_vs_normal_%": (v["lluvia_mm"] / np.median(lluvias) - 1) * 100,
                    "percentil_lluvia": p_lluvia,
                    "lluvia": _clase(p_lluvia, "seco", "excesivo"),
                    "temp_c": v["temp_c"],
                    "temp_vs_normal_c": v["temp_c"] - float(np.median(temps)),
                    "percentil_temp": p_temp,
                    "temperatura": _clase(p_temp, "fresco", "caluroso"),
                    "clima_preliminar": v["preliminar"],
                    "anios_normal": len(historia),
                }
            )
    return pd.DataFrame(filas).set_index(["campana", "anio"])


# --- Ventas ------------------------------------------------------------------------------


def ventas_agro(serie: pd.DataFrame) -> pd.Series:
    agro = serie[serie["segmento"] == "agroindustrial"]
    return agro.set_index("mes")["toneladas"].sort_index()


def esperado_estacional(ventas: pd.Series) -> pd.DataFrame:
    """Lo esperado de cada mes por la estacionalidad, sin usar el propio año.

    Perfil de cada mes del año = promedio, en los OTROS años, de (toneladas del mes / promedio
    mensual de su año). Esperado = perfil × promedio mensual del año. Así un año malo no se
    toma a sí mismo como referencia. Solo cuenta años con los 12 meses para armar el perfil; el
    año en curso (incompleto) se compara contra el perfil de los años completos.
    """
    df = ventas.to_frame("toneladas")
    df["anio"], df["m"] = df.index.year, df.index.month
    df["nivel"] = df.groupby("anio")["toneladas"].transform("mean")
    df["indice"] = df["toneladas"] / df["nivel"]
    completos = df.groupby("anio")["m"].transform("size") == 12
    perfil = []
    for anio, m in zip(df["anio"], df["m"], strict=True):
        otros = df[completos & (df["anio"] != anio) & (df["m"] == m)]
        perfil.append(otros["indice"].mean() if len(otros) else np.nan)
    df["perfil"] = perfil
    # Un año incompleto (el actual) tiene un promedio sesgado por los meses que le faltan:
    # se corrige dividiendo por el perfil medio de los meses que sí tiene
    df["nivel_aj"] = df["nivel"] / df.groupby("anio")["perfil"].transform("mean")
    df["esperado"] = df["perfil"] * df["nivel_aj"]
    return df[["toneladas", "esperado"]]


def ventas_de_campanas(ventas: pd.Series, anios: range) -> pd.DataFrame:
    """Toneladas de los meses de secado de cada campaña frente a lo esperado."""
    esperado = esperado_estacional(ventas)
    filas = []
    for campana in CAMPANAS:
        for anio in anios:
            meses = [pd.Timestamp(year=anio, month=m, day=1) for m in campana.meses_secado]
            presentes = [m for m in meses if m in esperado.index]
            if not presentes:
                continue
            tramo = esperado.loc[presentes]
            filas.append(
                {
                    "campana": campana.nombre,
                    "anio": anio,
                    "meses_secado": f"{len(presentes)} de {len(meses)}",
                    "toneladas": tramo["toneladas"].sum(),
                    "esperado": tramo["esperado"].sum(),
                    "ventas_vs_esperado_%": (tramo["toneladas"].sum() / tramo["esperado"].sum() - 1)
                    * 100,
                }
            )
    return pd.DataFrame(filas).set_index(["campana", "anio"])


def historia_de_ventanas(clima: pd.DataFrame) -> pd.DataFrame:
    """Lluvia y temperatura de cada ventana en todos los años con datos (para el gráfico)."""
    filas = []
    for campana in CAMPANAS:
        for anio in range(clima.index.year.min() + 1, clima.index.year.max() + 1):
            v = clima_de_ventana(clima, campana, anio)
            if v is not None:
                filas.append({"campana": campana.nombre, "anio": anio, **v})
    return pd.DataFrame(filas)
