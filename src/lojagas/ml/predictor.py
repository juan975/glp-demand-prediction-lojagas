"""predictor.py — Inferencia con el modelo que tenga el alias "produccion" en el
Model Registry de MLflow. Escribe en la zona Predicciones/ del Lakehouse, con
la versión del modelo y la delta_version de Feature usadas (trazabilidad), y al
terminar publica las tablas que leen la interfaz y los reportes (`publicacion.py`).

La predicción anual NO es un modelo aparte: con 3–4 años de historia no hay
suficientes puntos anuales. Se obtiene agregando las predicciones mensuales.
"""

from __future__ import annotations

import pandas as pd

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.ml import publicacion
from lojagas.ml.modelos.por_segmento import COLUMNAS
from lojagas.ml.pipeline_entrenamiento import TABLA_FEATURES

# Registro interno: un pronóstico por mes predicho y segmento, con su trazabilidad.
# Lo que ven los consumidores sale de aquí, armado por `publicacion.py`.
TABLA_PRONOSTICOS = "pronosticos"


def mes_objetivo(periodo: str, horizonte: int) -> pd.Timestamp:
    """Mes que se predice: con datos cerrados hasta `periodo` (M−1) y horizonte 2, M+1."""
    return pd.Timestamp(periodo) + pd.DateOffset(months=horizonte)


def modelo_vigente(cfg: Config):
    """La versión del Model Registry con el alias de producción (versión y run_id)."""
    from mlflow import MlflowClient

    return MlflowClient(cfg.mlflow_uri).get_model_version_by_alias(
        cfg.modelo_registrado, cfg.alias_produccion
    )


def cargar_modelo(cfg: Config, version: str):
    """El estimador tal como se entrenó (`PorSegmento`), no el envoltorio pyfunc: así se
    sabe con qué método se predice cada segmento."""
    import mlflow

    mlflow.set_tracking_uri(cfg.mlflow_uri)
    return mlflow.sklearn.load_model(f"models:/{cfg.modelo_registrado}/{version}")


def filas_a_predecir(features: pd.DataFrame, periodo: str, horizonte: int) -> pd.DataFrame:
    """Las filas de Feature del mes objetivo, una por segmento. Falla si Feature no llega
    hasta `periodo` o si al mes objetivo le falta alguna columna: es preferible no predecir
    a predecir con datos de otro mes."""
    meses = pd.to_datetime(features["mes"])
    cerrado = meses[features["toneladas"].notna()].max()
    if cerrado != pd.Timestamp(periodo):
        raise ValueError(f"Feature tiene datos hasta {cerrado:%Y-%m}; la corrida es de {periodo}")
    objetivo = mes_objetivo(periodo, horizonte)
    X = features[meses == objetivo].reset_index(drop=True)
    if X.empty:
        raise ValueError(f"Feature no tiene filas para {objetivo:%Y-%m}")
    incompletas = X.loc[X[COLUMNAS].isna().any(axis=1), "segmento"].tolist()
    if incompletas:
        raise ValueError(f"Faltan variables de {objetivo:%Y-%m} en: {incompletas}")
    return X


def predecir(modelo, X: pd.DataFrame) -> pd.DataFrame:
    """Toneladas predichas y método de cada fila de `X`."""
    return pd.DataFrame(
        {
            "segmento": X["segmento"].to_numpy(),
            "toneladas_predichas": modelo.predict(X[COLUMNAS]),
            "metodo": [modelo.metodo(s) for s in X["segmento"]],
        }
    )


def ejecutar(cfg: Config, periodo: str) -> dict:
    features = lakehouse.leer(cfg.lakehouse, "feature", TABLA_FEATURES)
    version_feature = lakehouse.version_actual(cfg.lakehouse, "feature", TABLA_FEATURES)
    X = filas_a_predecir(features, periodo, cfg.horizonte_meses)
    vigente = modelo_vigente(cfg)
    objetivo = f"{mes_objetivo(periodo, cfg.horizonte_meses):%Y-%m-%d}"

    filas = predecir(cargar_modelo(cfg, vigente.version), X).assign(
        mes=objetivo,
        version_modelo=str(vigente.version),
        run_id=vigente.run_id,
        datos_hasta=periodo,
        delta_version_feature=version_feature,
        fecha_corrida=pd.Timestamp.now(tz="America/Guayaquil").tz_localize(None).floor("s"),
    )
    version = lakehouse.reemplazar_periodo(
        filas, cfg.lakehouse, "predicciones", TABLA_PRONOSTICOS, "mes", objetivo
    )
    pronosticos = lakehouse.leer(cfg.lakehouse, "predicciones", TABLA_PRONOSTICOS)
    # Pronóstico y métricas se publican juntos: el tablero nunca muestra la predicción de un
    # modelo con las métricas de otro
    tablas = publicacion.construir(cfg, pronosticos, features, vigente)
    return {
        "mes": objetivo,
        "version_modelo": str(vigente.version),
        f"predicciones.{TABLA_PRONOSTICOS}": version,
        **publicacion.publicar(cfg, tablas),
    }
