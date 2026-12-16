"""evaluacion.py — Selección del candidato y explicabilidad.

Toma la última corrida de `pipeline_entrenamiento`, exige que la configuración congelada
supere al estacional ingenuo en el WAPE del total y, si lo supera, registra su modelo en el
Model Registry con alias "candidato". La promoción a "produccion" es manual, con la
lista de verificación del ADR-0007. La importancia de las variables (SHAP) se calcula
sobre los últimos 12 meses cerrados y queda en la misma corrida, para los reportes.
"""

from __future__ import annotations

import pandas as pd

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.ml import metricas
from lojagas.ml.modelos.por_segmento import COLUMNAS
from lojagas.ml.pipeline_entrenamiento import (
    PRINCIPAL,
    TABLA_FEATURES,
    TIPO_CORRIDA,
    tabla_entrenamiento,
)

ARCHIVO_IMPORTANCIA = "importancia.json"
MESES_IMPORTANCIA = 12
_ESTACIONALIDAD = "estacionalidad (mes del año)"
NOMBRES_VARIABLE = {
    "lag_2_rel": "ventas de hace 2 meses",
    "lag_3_rel": "ventas de hace 3 meses",
    "lag_12_rel": "ventas del mismo mes del año anterior",
    "media_3_rel": "media de los 3 últimos meses cerrados",
    "dias_rel": "días de venta del mes",
    "mes_sin": _ESTACIONALIDAD,
    "mes_cos": _ESTACIONALIDAD,
    "mes_sin2": _ESTACIONALIDAD,
    "mes_cos2": _ESTACIONALIDAD,
}


def supera_baseline(resumen: pd.DataFrame, metrica: str = "wape") -> pd.DataFrame:
    """Criterio de éxito: modelos con menor WAPE que el estacional ingenuo (el método actual
    de Lojagas), con su mejora relativa en `mejora_sobre_ingenuo` (%). En producción el WAPE
    es el del total mensual de los tres segmentos, sobre todos los meses de prueba juntos
    (`resumen_total`): Lojagas pide el cupo como un único volumen.

    Un umbral fijo de MAPE no sirve como criterio: el estacional ingenuo ya da entre 3,5 %
    y 3,7 % sobre la serie total, según el corte de datos. Si ningún modelo lo supera, el
    resultado vacío es un HALLAZGO que se reporta, no un error que se oculta."""
    vara = resumen.loc["estacional_ingenuo", metrica]
    out = resumen[resumen[metrica] < vara].sort_values(metrica).copy()
    out["mejora_sobre_ingenuo"] = metricas.mejora_relativa(out[metrica], vara)
    return out


def resumen_total(metricas_corrida: dict[str, float], metrica: str = "wape") -> pd.DataFrame:
    """De las métricas de una corrida (`<candidato>.<segmento>.<métrica>`), la del total de
    cada candidato: la tabla que recibe `supera_baseline`."""
    sufijo = f".total.{metrica}"
    valores = {k.removesuffix(sufijo): v for k, v in metricas_corrida.items() if k.endswith(sufijo)}
    return pd.DataFrame({metrica: valores})


def valores_shap(modelo, X: pd.DataFrame) -> pd.DataFrame:
    """Contribución de cada variable a cada predicción, en toneladas, de los segmentos que se
    predicen con un modelo con variables. Los métodos estacionales no tienen variables y no
    aparecen. Columnas: mes, segmento, variable, shap."""
    partes = []
    for segmento, filas in X.groupby("segmento").indices.items():
        estimador = modelo.estimadores_[segmento]
        if not hasattr(estimador, "contribuciones"):
            continue
        contribuciones = estimador.contribuciones(X.iloc[filas]).assign(
            mes=X["mes"].iloc[filas].to_numpy(), segmento=segmento
        )
        partes.append(
            contribuciones.melt(["mes", "segmento"], var_name="variable", value_name="shap")
        )
    columnas = ["mes", "segmento", "variable", "shap"]
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=columnas)


def importancia(shap: pd.DataFrame) -> pd.DataFrame:
    """Por segmento y variable: la media de |SHAP| (importancia) y la media con signo
    (hacia dónde empuja), en toneladas, de mayor a menor importancia.

    Las variables llevan el nombre que entiende el área de planificación, y las cuatro del
    mes del año se suman en una sola, la estacionalidad: SHAP es aditivo, así que el aporte
    del grupo en cada mes es la suma de los aportes de sus variables.
    """
    nombre = shap["variable"].map(NOMBRES_VARIABLE).fillna(shap["variable"])
    agrupado = shap.assign(variable=nombre).groupby(["mes", "segmento", "variable"])["shap"].sum()
    tabla = (
        agrupado.reset_index()
        .assign(abs=lambda d: d["shap"].abs())
        .groupby(["segmento", "variable"])
        .agg(importancia_t=("abs", "mean"), efecto_medio_t=("shap", "mean"))
        .reset_index()
    )
    return tabla.sort_values(["segmento", "importancia_t"], ascending=[True, False])


def ultima_corrida(cfg: Config):
    """La corrida de reentrenamiento terminada más reciente."""
    import mlflow

    mlflow.set_tracking_uri(cfg.mlflow_uri)
    corridas = mlflow.search_runs(
        experiment_names=[cfg.experimento_mlflow],
        filter_string=f"tags.tipo = '{TIPO_CORRIDA}' and attributes.status = 'FINISHED'",
        order_by=["attributes.start_time DESC"],
        max_results=1,
        output_format="list",
    )
    if not corridas:
        raise RuntimeError("No hay ninguna corrida de reentrenamiento terminada en MLflow")
    return corridas[0]


def registrar_candidato(cfg: Config, model_uri: str, run_id: str) -> str:
    """Registra el modelo y le pone el alias "candidato". Devuelve la versión."""
    import mlflow
    from mlflow import MlflowClient

    version = mlflow.register_model(model_uri, cfg.modelo_registrado, tags={"run_id": run_id})
    MlflowClient(cfg.mlflow_uri).set_registered_model_alias(
        cfg.modelo_registrado, cfg.alias_candidato, version.version
    )
    return version.version


def ejecutar(cfg: Config) -> dict:
    import mlflow
    from mlflow import MlflowClient

    corrida = ultima_corrida(cfg)
    run_id = corrida.info.run_id
    ganadores = supera_baseline(resumen_total(corrida.data.metrics))
    supera = PRINCIPAL in ganadores.index
    cliente = MlflowClient(cfg.mlflow_uri)
    cliente.set_tag(run_id, "supera_estacional_ingenuo", str(supera))
    if not supera:
        # Hallazgo, no error: queda en la corrida y el modelo en producción no cambia
        return {"run_id": run_id, "registrado": False}
    cliente.log_metric(
        run_id, "mejora_sobre_ingenuo.total", ganadores.loc[PRINCIPAL, "mejora_sobre_ingenuo"]
    )

    model_uri = corrida.data.tags["model_uri"]
    modelo = mlflow.sklearn.load_model(model_uri)
    datos = tabla_entrenamiento(lakehouse.leer(cfg.lakehouse, "feature", TABLA_FEATURES))
    recientes = datos[datos["mes"] > datos["mes"].max() - pd.DateOffset(months=MESES_IMPORTANCIA)]
    tabla = importancia(valores_shap(modelo, recientes[["mes", *COLUMNAS]]))
    mlflow.log_table(tabla, ARCHIVO_IMPORTANCIA, run_id=run_id)

    version = registrar_candidato(cfg, model_uri, run_id)
    return {"run_id": run_id, "registrado": True, "version": version}
