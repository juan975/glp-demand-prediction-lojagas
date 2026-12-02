"""Alertas de vías por corredor de Lojagas, desde las fotos diarias del ECU911.

No son variables del modelo: el día de la predicción nadie sabe si el mes siguiente habrá un
cierre ni cuándo se reabrirá una vía cerrada. Sirven para dos cosas:

1. **Alerta junto a la predicción** (`alertas_vias`): el modelo predice demanda; la vía decide
   si se puede entregar. Lojagas ve, por ejemplo, "Guayaquil → Catamayo: rojo desde hace 18
   días por el tramo Saracay – Balsas".
2. **Marcar meses del entrenamiento** (`vias_mensual`): días de cada mes con un corredor
   cortado o con restricción a pesados, para detectar ventas censuradas (como un stockout).

Niveles por tramo (según el estado y la observación del ECU911):
    3 rojo     cerrada
    2 naranja  restricción vehicular o al transporte pesado: la cisterna no pasa
    1 amarillo parcialmente habilitada: pasa, con demora
    0 verde    sin novedades (el servicio solo devuelve vías con novedades)
Los tramos del mismo `grupo` en referencias/corredores_lojagas.csv son alternos: el grupo toma
el mejor nivel de sus tramos (si una vía está cerrada y la alterna abierta, se pasa por la
alterna). El corredor toma el peor nivel de sus grupos.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

RUTA_CORREDORES = (
    Path(os.environ.get("LOJAGAS_REFERENCIAS", "referencias")) / "corredores_lojagas.csv"
)
NIVELES = {0: "verde", 1: "amarillo", 2: "naranja", 3: "rojo"}


def cargar_corredores(ruta: Path = RUTA_CORREDORES) -> pd.DataFrame:
    return pd.read_csv(ruta)


def _norm(texto) -> str:
    # El ECU911 escribe a veces con doble espacio ("LOJA  - CUENCA")
    return " ".join(str(texto).upper().split())


def nivel_tramo(estado, observaciones) -> int:
    """Nivel de alerta de un tramo según el estado y la observación del ECU911."""
    e, o = _norm(estado), _norm(observaciones)
    if "CERRAD" in e:
        return 3
    # "Habilitada con restricción vehicular", o una observación como "paso restringido
    # para transporte pesado" en una vía parcialmente habilitada (El Empalme – Celica)
    if "RESTRICC" in e or "PESADO" in o:
        return 2
    if "PARCIAL" in e:
        return 1
    if e in ("HABILITADA", "SIN NOVEDADES", "NAN", ""):
        return 0
    return 1  # estado desconocido: se avisa como demora, no se ignora


def estado_corredores(fotos: pd.DataFrame, corredores: pd.DataFrame) -> pd.DataFrame:
    """Fotos diarias del ECU911 → una fila por día y corredor con su nivel y el tramo que lo
    define. Función pura (se prueba sin lakehouse)."""
    fotos = fotos.assign(fecha=pd.to_datetime(fotos["fecha"]), clave=fotos["via"].map(_norm))
    fechas = pd.DataFrame({"fecha": sorted(fotos["fecha"].unique())})
    tramos = corredores.assign(clave=corredores["via_ecu911"].map(_norm))

    # Todos los tramos en todos los días con foto; un tramo que no aparece no tiene novedades
    df = fechas.merge(tramos, how="cross").merge(
        fotos[["fecha", "clave", "estado", "observaciones"]], on=["fecha", "clave"], how="left"
    )
    df["nivel"] = [
        nivel_tramo(e, o) for e, o in zip(df["estado"], df["observaciones"], strict=True)
    ]

    # Grupo: el mejor de sus alternas. Corredor: el peor de sus grupos
    grupos = df.loc[df.groupby(["fecha", "corredor", "grupo"])["nivel"].idxmin()]
    peor = grupos.loc[grupos.groupby(["fecha", "corredor"])["nivel"].idxmax()]
    out = peor[["fecha", "corredor", "nivel", "via_ecu911", "estado", "observaciones"]].rename(
        columns={"via_ecu911": "tramo"}
    )
    # En verde no hay tramo que señalar
    verde = out["nivel"] == 0
    out.loc[verde, ["tramo", "estado", "observaciones"]] = None
    out["nivel_texto"] = out["nivel"].map(NIVELES)
    out = out.sort_values(["corredor", "fecha"]).reset_index(drop=True)
    out["dias_en_nivel"] = _dias_seguidos(out)
    return out[
        [
            "fecha",
            "corredor",
            "nivel",
            "nivel_texto",
            "dias_en_nivel",
            "tramo",
            "estado",
            "observaciones",
        ]
    ]


def _dias_seguidos(df: pd.DataFrame) -> pd.Series:
    """Fotos seguidas (por corredor) con el mismo nivel, hasta cada día, incluido.

    Cuenta fotos, no días de calendario: si el DAG diario falló un día, ese día no corta la
    racha ni la alarga.
    """
    cambio = df.groupby("corredor")["nivel"].transform(lambda s: s.ne(s.shift()).cumsum())
    return df.groupby(["corredor", cambio]).cumcount() + 1


def vias_mensual(alertas: pd.DataFrame, periodo: str) -> pd.DataFrame:
    """Resumen por mes y corredor, hasta el período: días con foto y días en cada nivel alto.

    Para el entrenamiento: un mes con muchos días en rojo puede tener ventas censuradas.
    """
    df = alertas.assign(mes=pd.to_datetime(alertas["fecha"]).dt.to_period("M").dt.to_timestamp())
    df = df[df["mes"] <= pd.Timestamp(periodo)]
    out = df.groupby(["mes", "corredor"]).agg(
        dias_con_foto=("fecha", "nunique"),
        dias_rojo=("nivel", lambda s: int((s == 3).sum())),
        dias_naranja=("nivel", lambda s: int((s == 2).sum())),
        dias_amarillo=("nivel", lambda s: int((s == 1).sum())),
    )
    return out.reset_index()
