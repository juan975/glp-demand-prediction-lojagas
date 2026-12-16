"""publicacion.py — lo que el sistema entrega a quien muestra los resultados.

Es el único punto de salida. El tablero del servidor (Contenedor Interfaz), los reportes y
cualquier otro consumidor, como un tablero hecho en Odoo, reciben las mismas tablas con las
mismas columnas. Si cambia qué se publica o a dónde, se cambia este archivo y nada más.

Lo llama `predictor.py` al terminar cada predicción: en el diagrama de despliegue, Predicción
es el componente que consulta el Model Registry y escribe en Predicciones/; Reportes y la
interfaz solo leen.

**demanda_mensual**: una fila por mes pronosticado y segmento.

    periodo              fecha    primer día del mes pronosticado
    segmento             texto    domestico, industrial o agroindustrial
    cantidad_predicha    número   toneladas de GLP
    cantidad_observada   número   toneladas vendidas; vacía mientras el mes no se cierra
    metodo               texto    con qué se pronosticó (ver ml/modelos/por_segmento.py)
    version_modelo       texto    versión del Model Registry de MLflow
    datos_hasta          fecha    último mes cerrado con el que se pronosticó

**metricas_modelo_vigente**: el error del modelo en producción, medido con el walk-forward
al entrenarlo. Una fila por segmento y otra para el total.

    segmento, version_modelo, alias, fecha_entrenamiento, wape, mape, mae, rmse, r2,
    mejora_sobre_ingenuo (% de WAPE frente al estacional ingenuo), periodo_evaluado

**importancia_variables**: cuánto pesa cada variable en la predicción (SHAP, en toneladas),
de los segmentos que se predicen con un modelo con variables.

    segmento, variable, importancia_t, efecto_medio_t

Todo va agregado por segmento y por mes, nunca por cliente: el tablero no exige
autenticación y esa decisión (ADR-0012) solo se sostiene mientras esto se cumpla.

**Destinos.** `DESTINOS` es la lista de funciones que reciben las tablas (un diccionario
nombre → tabla) y la configuración. Hoy hay una: la zona Predicciones del Lakehouse, que es
lo que leen la interfaz y los reportes. Para publicar también en Odoo se agrega a la lista una
función `enviar_odoo(tablas, cfg)` que escriba las filas en un modelo de Odoo. La conexión la
abre el servidor (saliente, como la ingesta): Odoo está en la nube y no puede entrar al
servidor (ADR-0012). Se ejecutan en orden; si una falla, las anteriores ya quedaron escritas.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import pandas as pd

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.ml import metricas as m
from lojagas.ml.evaluacion import ARCHIVO_IMPORTANCIA
from lojagas.ml.pipeline_entrenamiento import PRINCIPAL, REFERENCIA

TABLA_DEMANDA = "demanda_mensual"
TABLA_METRICAS = "metricas_modelo_vigente"
TABLA_IMPORTANCIA = "importancia_variables"
COLUMNAS_DEMANDA = [
    "periodo",
    "segmento",
    "cantidad_predicha",
    "cantidad_observada",
    "metodo",
    "version_modelo",
    "datos_hasta",
]
COLUMNAS_METRICAS = [
    "segmento",
    "version_modelo",
    "alias",
    "fecha_entrenamiento",
    *m.TODAS,
    "mejora_sobre_ingenuo",
    "periodo_evaluado",
]
COLUMNAS_IMPORTANCIA = ["segmento", "variable", "importancia_t", "efecto_medio_t"]


def demanda_mensual(pronosticos: pd.DataFrame, observado: pd.DataFrame) -> pd.DataFrame:
    """Cada pronóstico junto a lo que se vendió ese mes, si ya se cerró."""
    real = observado[["mes", "segmento", "toneladas"]].dropna(subset=["toneladas"])
    real = real.assign(mes=pd.to_datetime(real["mes"]).dt.date)
    out = pronosticos.assign(
        mes=pd.to_datetime(pronosticos["mes"]).dt.date,
        datos_hasta=pd.to_datetime(pronosticos["datos_hasta"]).dt.date,
    ).merge(real, on=["mes", "segmento"], how="left", validate="one_to_one")
    out = out.rename(
        columns={
            "mes": "periodo",
            "toneladas_predichas": "cantidad_predicha",
            "toneladas": "cantidad_observada",
        }
    )
    return out[COLUMNAS_DEMANDA].sort_values(["periodo", "segmento"]).reset_index(drop=True)


def metricas_vigentes(
    metricas_corrida: dict[str, float],
    *,
    version: str,
    alias: str,
    fecha_entrenamiento: datetime,
    periodo_evaluado: str,
) -> pd.DataFrame:
    """De las métricas de la corrida que entrenó el modelo (`<candidato>.<segmento>.<métrica>`),
    las de la configuración congelada, con su mejora sobre el estacional ingenuo."""
    filas = {}
    for clave, valor in metricas_corrida.items():
        partes = clave.split(".")
        if len(partes) == 3 and partes[0] == PRINCIPAL:
            filas.setdefault(partes[1], {})[partes[2]] = valor
    tabla = pd.DataFrame.from_dict(filas, orient="index").rename_axis("segmento").reset_index()
    vara = tabla["segmento"].map(lambda s: metricas_corrida.get(f"{REFERENCIA}.{s}.wape"))
    tabla["mejora_sobre_ingenuo"] = m.mejora_relativa(tabla["wape"], vara)
    tabla = tabla.assign(
        version_modelo=version,
        alias=alias,
        fecha_entrenamiento=fecha_entrenamiento,
        periodo_evaluado=periodo_evaluado,
    )
    return tabla.reindex(columns=COLUMNAS_METRICAS).sort_values("segmento").reset_index(drop=True)


def construir(
    cfg: Config, pronosticos: pd.DataFrame, observado: pd.DataFrame, vigente
) -> dict[str, pd.DataFrame]:
    """Las tablas del contrato: los pronósticos guardados junto a lo vendido (Feature), y las
    métricas y la importancia de las variables que quedaron en la corrida de MLflow que entrenó
    el modelo vigente (`vigente`, la versión del Model Registry)."""
    import mlflow
    from mlflow import MlflowClient

    corrida = MlflowClient(cfg.mlflow_uri).get_run(vigente.run_id)
    params = corrida.data.params
    mlflow.set_tracking_uri(cfg.mlflow_uri)
    # Por la URI de la corrida: `mlflow.load_table` la busca solo en el experimento activo,
    # y en el contenedor de la tarea `predecir`, que arranca de cero, ese es "Default"
    tabla = mlflow.artifacts.load_dict(f"runs:/{vigente.run_id}/{ARCHIVO_IMPORTANCIA}")
    importancia = pd.DataFrame(tabla["data"], columns=tabla["columns"])
    return {
        TABLA_DEMANDA: demanda_mensual(pronosticos, observado),
        TABLA_METRICAS: metricas_vigentes(
            corrida.data.metrics,
            version=str(vigente.version),
            alias=cfg.alias_produccion,
            fecha_entrenamiento=datetime.fromtimestamp(corrida.info.start_time / 1000),
            periodo_evaluado=f"{params['prueba_desde']} a {params['prueba_hasta']}",
        ),
        TABLA_IMPORTANCIA: importancia.reindex(columns=COLUMNAS_IMPORTANCIA),
    }


def escribir_lakehouse(tablas: dict[str, pd.DataFrame], cfg: Config) -> dict:
    """Zona Predicciones: lo que leen la interfaz y los reportes. Se reescriben enteras en cada
    corrida (son pocas filas); las anteriores quedan por time travel."""
    return {
        f"predicciones.{nombre}": lakehouse.escribir(
            tabla, cfg.lakehouse, "predicciones", nombre, modo="overwrite"
        )
        for nombre, tabla in tablas.items()
    }


DESTINOS: list[Callable[[dict[str, pd.DataFrame], Config], dict]] = [escribir_lakehouse]


def publicar(cfg: Config, tablas: dict[str, pd.DataFrame]) -> dict:
    """Entrega las tablas a cada destino, en orden. Devuelve lo que informa cada uno."""
    resultado = {}
    for destino in DESTINOS:
        resultado.update(destino(tablas, cfg) or {})
    return resultado
