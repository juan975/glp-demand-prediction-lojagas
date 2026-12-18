"""Entrenamiento y comparación de candidatos con walk-forward, registrado en MLflow.

`ejecutar` mide la configuración congelada (`modelos/por_segmento.py`) con el mismo
walk-forward de los notebooks, junto con sus alternativas y el estacional ingenuo, y deja
en la corrida el modelo final entrenado con todo el histórico. Elegir y registrar lo hace
`evaluacion.py`, que también lo promueve a "produccion" si pasa las verificaciones del
ADR-0007.

`validacion_cruzada` es la versión por fold y con el catálogo, para comparar familias de
modelos en la exploración.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date

import pandas as pd

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.comun.periodos import ultimo_mes_procesado
from lojagas.comun.trazabilidad import etiquetas_corrida
from lojagas.ml import metricas
from lojagas.ml.modelos.catalogo import crear
from lojagas.ml.modelos.por_segmento import (
    COLUMNAS,
    CONGELADA,
    TIPOS_CONFIABLES,
    VARIABLES_A,
    PorSegmento,
)
from lojagas.ml.walk_forward import particiones

TABLA_FEATURES = "demanda_mensual"
TIPO_CORRIDA = "reentrenamiento"
ARTEFACTO_MODELO = "modelo"
ARCHIVO_WALK_FORWARD = "walk_forward.json"
PRINCIPAL = "congelada"
REFERENCIA = "estacional_ingenuo"  # el método actual de Lojagas: la vara del criterio de éxito
TOTAL = "total"

CANDIDATOS: dict[str, Callable[[], PorSegmento]] = {
    PRINCIPAL: lambda: PorSegmento(CONGELADA),
    # Las alternativas del notebook 17: se siguen midiendo para ver, con meses nuevos,
    # si la diferencia con la configuración congelada se mantiene
    "estacional_dias": lambda: PorSegmento(por_defecto="estacional_dias"),
    "elastic_net_relativo": lambda: PorSegmento(por_defecto="elastic_net_relativo"),
    REFERENCIA: lambda: PorSegmento(por_defecto="estacional_ingenuo"),
}


def lags_no_disponibles(features: list[str], horizonte: int) -> list[str]:
    """Lags que usan meses aún no cerrados al predecir con este horizonte."""
    return [f for f in features if f.startswith("lag_") and int(f[4:]) < horizonte]


def validacion_cruzada(
    nombre: str,
    df: pd.DataFrame,
    features: list[str],
    *,
    horizonte: int,
    target: str = "toneladas",
    min_entrenamiento: int = 24,
    opcionales: list[str] | tuple[str, ...] = (),
) -> pd.DataFrame:
    """Métricas por fold. Función pura: se testea sin MLflow.

    Las filas con algún faltante en el target o en `features` se descartan, salvo en las
    variables de `opcionales`: esas pueden faltar y se imputan dentro de cada fold con la
    mediana del entrenamiento. Es para las fuentes externas con huecos (los precios del MAG
    faltan en enero y febrero): sin esto, el `dropna` borraría esos meses del walk-forward y
    las configuraciones A y B ya no se evaluarían sobre los mismos meses.
    """
    fuga = lags_no_disponibles(features, horizonte)
    if fuga:
        raise ValueError(f"Features no disponibles con horizonte {horizonte}: {fuga}")
    ajenas = sorted(set(opcionales) - set(features))
    if ajenas:
        raise ValueError(f"Las variables opcionales no están en features: {ajenas}")
    obligatorias = [f for f in features if f not in opcionales]
    datos = df.dropna(subset=obligatorias + [target]).reset_index(drop=True)
    filas = []
    folds = particiones(datos["mes"], min_entrenamiento, horizonte=horizonte)
    for k, (idx_tr, idx_te) in enumerate(folds):
        modelo = crear(nombre, horizonte, imputar=bool(opcionales))
        modelo.fit(datos.loc[idx_tr, features], datos.loc[idx_tr, target])
        pred = modelo.predict(datos.loc[idx_te, features])
        fila = metricas.calcular(datos.loc[idx_te, target], pred)
        fila.update(fold=k, mes_prueba=datos.loc[idx_te, "mes"].min())
        filas.append(fila)
    return pd.DataFrame(filas)


def tabla_entrenamiento(features: pd.DataFrame) -> pd.DataFrame:
    """Meses cerrados con todas las columnas de `COLUMNAS`: los mismos para todos los
    candidatos. Las filas futuras (sin toneladas) quedan fuera."""
    datos = features.dropna(subset=[*COLUMNAS, "toneladas"]).copy()
    datos["mes"] = pd.to_datetime(datos["mes"]).astype("datetime64[ns]")
    return datos.sort_values(["mes", "segmento"]).reset_index(drop=True)


def walk_forward(
    fabrica: Callable[[], PorSegmento],
    datos: pd.DataFrame,
    *,
    horizonte: int,
    min_entrenamiento: int,
) -> pd.DataFrame:
    """Una fila por mes de prueba y segmento, en toneladas: mes, segmento, y, pred.

    Cada mes de prueba se predice con un modelo nuevo, entrenado solo con los meses que
    estaban cerrados `horizonte` meses antes (ventana expansiva, notebook 19).
    """
    partes = []
    for tr, te in particiones(datos["mes"], min_entrenamiento, horizonte=horizonte):
        modelo = fabrica().fit(datos.loc[tr, COLUMNAS], datos.loc[tr, "toneladas"])
        prueba = datos.loc[te]
        partes.append(
            pd.DataFrame(
                {
                    "mes": prueba["mes"].to_numpy(),
                    "segmento": prueba["segmento"].to_numpy(),
                    "y": prueba["toneladas"].to_numpy(float),
                    "pred": modelo.predict(prueba[COLUMNAS]),
                }
            )
        )
    return pd.concat(partes, ignore_index=True)


def resumir(pred: pd.DataFrame) -> pd.DataFrame:
    """Métricas por segmento y del total (la suma de los segmentos de cada mes)."""
    partes = {segmento: g for segmento, g in pred.groupby("segmento")}
    partes[TOTAL] = pred.groupby("mes")[["y", "pred"]].sum()
    return pd.DataFrame({s: metricas.calcular(g["y"], g["pred"]) for s, g in partes.items()}).T


def verificar_datos_al_dia(datos: pd.DataFrame, fecha: date, dia_prediccion: int) -> None:
    """Detiene el reentrenamiento si Feature no llega al último mes que ya debió procesarse:
    entrenar con datos viejos daría un modelo que parece nuevo y no lo es. Que llegue más
    lejos no es un problema (por ejemplo, si la predicción del mes se lanzó a mano antes)."""
    esperado = pd.Timestamp(ultimo_mes_procesado(fecha, dia_prediccion))
    hasta = datos["mes"].max()
    if hasta < esperado:
        raise ValueError(
            f"Feature llega hasta {hasta:%Y-%m}, pero el {fecha:%d/%m/%Y} ya debería llegar a "
            f"{esperado:%Y-%m}. Corre primero prediccion_mensual de este mes (o revisa por qué "
            "falló) y vuelve a lanzar el reentrenamiento."
        )


def ejecutar(cfg: Config, fecha: date | None = None) -> str:
    """Walk-forward de los candidatos y modelo final, en una corrida de MLflow.

    Devuelve el run_id. Las métricas quedan como `<candidato>.<segmento>.<métrica>` (p. ej.,
    `congelada.total.wape`); el modelo final, como artefacto `modelo`, con su URI en la
    etiqueta `model_uri`.
    """
    import mlflow
    import sklearn
    from mlflow.models import infer_signature

    features = lakehouse.leer(cfg.lakehouse, "feature", TABLA_FEATURES)
    version = lakehouse.version_actual(cfg.lakehouse, "feature", TABLA_FEATURES)
    datos = tabla_entrenamiento(features)
    fecha = fecha or date.today()
    verificar_datos_al_dia(datos, fecha, cfg.dia_ejecucion)

    mlflow.set_tracking_uri(cfg.mlflow_uri)
    mlflow.set_experiment(cfg.experimento_mlflow)
    with mlflow.start_run(run_name=TIPO_CORRIDA) as corrida:
        mlflow.set_tags(
            {**etiquetas_corrida({f"feature.{TABLA_FEATURES}": version}), "tipo": TIPO_CORRIDA}
        )
        pred = pd.concat(
            [
                walk_forward(
                    fabrica,
                    datos,
                    horizonte=cfg.horizonte_meses,
                    min_entrenamiento=cfg.meses_minimos_entrenamiento,
                ).assign(candidato=nombre)
                for nombre, fabrica in CANDIDATOS.items()
            ],
            ignore_index=True,
        )
        mlflow.log_params(
            {
                "fecha_ejecucion": fecha.isoformat(),
                "metodos": json.dumps(CONGELADA, sort_keys=True),
                "variables_elastic_net": ",".join(VARIABLES_A),
                "horizonte_meses": cfg.horizonte_meses,
                "min_entrenamiento": cfg.meses_minimos_entrenamiento,
                "datos_desde": f"{datos['mes'].min():%Y-%m}",
                "datos_hasta": f"{datos['mes'].max():%Y-%m}",
                "prueba_desde": f"{pred['mes'].min():%Y-%m}",
                "prueba_hasta": f"{pred['mes'].max():%Y-%m}",
                "meses_prueba": pred["mes"].nunique(),
            }
        )
        for nombre, g in pred.groupby("candidato"):
            for segmento, fila in resumir(g).iterrows():
                mlflow.log_metrics(
                    {f"{nombre}.{segmento}.{m}": v for m, v in fila.items() if pd.notna(v)}
                )
        # Solo toneladas por mes y segmento: nada a nivel de cliente
        mlflow.log_table(pred.assign(mes=pred["mes"].dt.strftime("%Y-%m")), ARCHIVO_WALK_FORWARD)

        X = datos[COLUMNAS]
        modelo = CANDIDATOS[PRINCIPAL]().fit(X, datos["toneladas"])
        info = mlflow.sklearn.log_model(
            modelo,
            name=ARTEFACTO_MODELO,
            signature=infer_signature(X, modelo.predict(X)),
            skops_trusted_types=TIPOS_CONFIABLES,
            # Explícitos: inferirlos obliga a MLflow a cargar el modelo en otro proceso
            pip_requirements=[f"scikit-learn=={sklearn.__version__}", f"pandas=={pd.__version__}"],
        )
        mlflow.set_tag("model_uri", info.model_uri)
        return corrida.info.run_id
