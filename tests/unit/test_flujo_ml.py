"""Flujo del contenedor ML con datos sintéticos: entrenar → evaluar → predecir → reportes.

El flujo completo usa un MLflow local (SQLite en una carpeta temporal), sin servidor.
"""

from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.ml import generar_reportes, publicacion
from lojagas.ml.evaluacion import resumen_total, supera_baseline
from lojagas.ml.pipeline_entrenamiento import (
    CANDIDATOS,
    PRINCIPAL,
    TOTAL,
    resumir,
    tabla_entrenamiento,
    verificar_datos_al_dia,
    walk_forward,
)
from lojagas.procesamiento.dias_venta import dias_venta
from lojagas.procesamiento.ingenieria_caracteristicas import construir

BASES = {"domestico": 40.0, "industrial": 2.5, "agroindustrial": 1.0}  # toneladas por día
ULTIMO_CERRADO = "2026-09-01"


def _pesos() -> pd.DataFrame:
    dia = [1.2, 1.2, 1.2, 1.2, 1.2, 0.7, 0.3]  # casi no se vende los domingos
    return pd.DataFrame(
        [(s, d, p) for s in BASES for d, p in enumerate(dia)],
        columns=["segmento", "dia_semana", "peso"],
    )


@pytest.fixture
def features() -> pd.DataFrame:
    """45 meses (ene-2023 a sep-2026): ventas por día de venta con estacionalidad y
    tendencia, multiplicadas por los días de venta de cada mes."""
    rng = np.random.default_rng(7)
    meses = pd.date_range("2023-01-01", ULTIMO_CERRADO, freq="MS")
    partes = []
    for segmento, base in BASES.items():
        df = pd.DataFrame({"mes": meses, "segmento": segmento})
        t = np.arange(len(meses))
        tasa = base * (1 + 0.1 * np.sin(2 * np.pi * meses.month / 12)) * (1 + 0.004 * t)
        ruido = 1 + rng.normal(0, 0.01, len(meses))
        partes.append(df.assign(toneladas=tasa * dias_venta(df, _pesos()).to_numpy() * ruido))
    return construir(pd.concat(partes, ignore_index=True), horizonte=2, pesos=_pesos())


def test_tabla_entrenamiento_deja_fuera_los_meses_futuros_y_los_incompletos(features):
    datos = tabla_entrenamiento(features)
    assert datos["toneladas"].notna().all()
    # media_12 necesita 12 meses cerrados dos meses antes: la primera fila es febrero de 2024
    assert f"{datos['mes'].min():%Y-%m}" == "2024-02"
    assert f"{datos['mes'].max():%Y-%m}" == "2026-09"


def test_walk_forward_y_resumen(features):
    datos = tabla_entrenamiento(features)
    pred = walk_forward(CANDIDATOS[PRINCIPAL], datos, horizonte=2, min_entrenamiento=12)
    # 32 meses utilizables, 12 de entrenamiento mínimo y uno de separación: 19 de prueba
    assert pred["mes"].nunique() == 19
    assert len(pred) == 19 * len(BASES)
    resumen = resumir(pred)
    assert set(resumen.index) == {*BASES, TOTAL}
    total = pred.groupby("mes")[["y", "pred"]].sum()
    esperado = (total["pred"] - total["y"]).abs().sum() / total["y"].sum() * 100
    assert resumen.loc[TOTAL, "wape"] == pytest.approx(esperado)


METRICAS_BUENAS = {
    "congelada.total.wape": 2.0,
    "congelada.domestico.wape": 2.0,
    "estacional_ingenuo.domestico.wape": 3.3,
}


@pytest.mark.parametrize(
    ("cambios", "motivo"),
    [
        ({}, None),
        ({"params": {"datos_hasta": "2026-10"}}, "se entrenó con datos hasta 2026-10"),
        ({"tags": {"imagen_tag": "a1b2c3-dirty"}}, "cambios sin commit"),
        ({"metricas": {"congelada.domestico.wape": 3.4}}, "en el doméstico no supera"),
        ({"wape_produccion": 1.5}, "empeora más de 25%"),  # 2,00 > 1,5 × 1,25
        ({"wape_produccion": 1.7}, None),  # 2,00 < 1,7 × 1,25: dentro de la tolerancia
    ],
)
def test_verificaciones_de_promocion(cambios, motivo):
    from lojagas.ml.evaluacion import verificar_promocion

    problemas = verificar_promocion(
        {**METRICAS_BUENAS, **cambios.get("metricas", {})},
        {"datos_hasta": "2026-11", **cambios.get("params", {})},
        {"imagen_tag": "a1b2c3", **cambios.get("tags", {})},
        pd.Timestamp("2026-11-01"),
        cambios.get("wape_produccion"),
    )
    if motivo is None:
        assert problemas == []
    else:
        assert len(problemas) == 1 and motivo in problemas[0]


def test_resumen_total_alimenta_el_criterio_de_exito():
    metricas_corrida = {
        "congelada.total.wape": 1.8,
        "congelada.domestico.wape": 1.9,
        "estacional_ingenuo.total.wape": 3.6,
        "estacional_dias.total.mae": 10.0,
    }
    resumen = resumen_total(metricas_corrida)
    assert resumen["wape"].to_dict() == {"congelada": 1.8, "estacional_ingenuo": 3.6}
    assert supera_baseline(resumen).index.tolist() == ["congelada"]


def test_demanda_mensual_une_pronostico_y_venta():
    pronosticos = pd.DataFrame(
        {
            "mes": ["2026-10-01", "2026-11-01"],
            "segmento": ["domestico", "domestico"],
            "toneladas_predichas": [100.0, 110.0],
            "metodo": "elastic_net_relativo",
            "version_modelo": "3",
            "datos_hasta": ["2026-08-01", "2026-09-01"],
        }
    )
    observado = pd.DataFrame(
        {
            "mes": pd.to_datetime(["2026-10-01", "2026-11-01"]),
            "segmento": "domestico",
            "toneladas": [104.0, np.nan],  # noviembre todavía no se cierra
        }
    )
    tabla = publicacion.demanda_mensual(pronosticos, observado)
    assert tabla.columns.tolist() == publicacion.COLUMNAS_DEMANDA
    assert tabla["cantidad_observada"].iloc[0] == 104.0
    assert pd.isna(tabla["cantidad_observada"].iloc[1])


def test_validacion_mensual_junta_el_sistema_y_el_metodo_actual():
    walk_forward = pd.DataFrame(
        {
            "mes": ["2026-08", "2026-08", "2026-08"],
            "segmento": "domestico",
            "y": 100.0,
            "pred": [98.0, 103.0, 120.0],
            "candidato": [PRINCIPAL, "estacional_ingenuo", "estacional_dias"],
        }
    )
    tabla = publicacion.validacion_mensual(walk_forward)
    assert tabla.columns.tolist() == publicacion.COLUMNAS_VALIDACION
    fila = tabla.iloc[0]
    assert str(fila["periodo"]) == "2026-08-01"
    assert (fila["cantidad_sistema"], fila["cantidad_metodo_actual"]) == (98.0, 103.0)
    assert fila["cantidad_observada"] == 100.0


def test_metricas_vigentes_toma_la_configuracion_congelada():
    metricas_corrida = {
        "congelada.total.wape": 2.0,
        "congelada.total.mape": 2.1,
        "congelada.domestico.wape": 1.9,
        "estacional_ingenuo.total.wape": 4.0,
        "estacional_ingenuo.domestico.wape": 3.8,
        "mejora_sobre_ingenuo.total": 50.0,  # no tiene la forma candidato.segmento.métrica
    }
    tabla = publicacion.metricas_vigentes(
        metricas_corrida,
        version="3",
        alias="produccion",
        fecha_entrenamiento=pd.Timestamp("2027-01-05"),
        periodo_evaluado="2025-03 a 2026-09",
    )
    assert tabla.columns.tolist() == publicacion.COLUMNAS_METRICAS
    assert tabla["segmento"].tolist() == ["domestico", "total"]
    assert tabla.set_index("segmento")["mejora_sobre_ingenuo"].to_dict() == pytest.approx(
        {"domestico": 50.0, "total": 50.0}
    )


def _demanda_cerrada(errores_sistema, errores_metodo, real=1000.0):
    """Meses cerrados de un segmento con el error (%) de cada método."""
    meses = pd.date_range("2027-01-01", periods=len(errores_sistema), freq="MS").date
    return pd.DataFrame(
        {
            "periodo": meses,
            "segmento": "domestico",
            "cantidad_predicha": [real * (1 + e / 100) for e in errores_sistema],
            "cantidad_metodo_actual": [real * (1 + e / 100) for e in errores_metodo],
            "cantidad_observada": real,
        }
    )


def test_seguimiento_compara_con_el_metodo_actual_y_aplica_los_criterios():
    # 6 meses, menos error que el método actual, sesgo +0,5 % y ningún mes sobre 5 %: cumple
    cumple = publicacion.seguimiento(_demanda_cerrada([2, -1, 1, -1, 1, 1], [3, -3, 4, -3, 3, -3]))
    total = cumple.set_index("segmento").loc[publicacion.TOTAL]
    assert total["meses"] == 6
    assert total["wape_sistema"] == pytest.approx(7 / 6)
    assert total["wape_metodo_actual"] == pytest.approx(19 / 6)
    assert total["sesgo_sistema_pct"] == pytest.approx(0.5)
    assert total["cumple_criterios"]

    # Pronostica de más todos los meses (sesgo +2,5 %): no cumple aunque tenga menos error
    sesgado = publicacion.seguimiento(_demanda_cerrada([3, 2, 3, 2, 3, 2], [4, -4, 4, -4, 4, -4]))
    assert not sesgado.set_index("segmento").loc[publicacion.TOTAL, "cumple_criterios"]

    # Con menos de 6 meses todavía no cumple
    corto = publicacion.seguimiento(_demanda_cerrada([1, -1, 1], [3, -3, 3]))
    assert not corto.set_index("segmento").loc[publicacion.TOTAL, "cumple_criterios"]


def test_flujo_completo_con_mlflow_local(tmp_path, features):
    import mlflow
    from mlflow import MlflowClient

    from lojagas.ml import evaluacion, pipeline_entrenamiento, predictor

    cfg = Config(
        lakehouse=tmp_path / "lakehouse",
        reportes=tmp_path / "reportes",
        mlflow_uri=f"sqlite:///{tmp_path / 'mlflow.db'}",
    )
    lakehouse.escribir(features, cfg.lakehouse, "feature", "demanda_mensual", modo="overwrite")
    mlflow.set_tracking_uri(cfg.mlflow_uri)
    mlflow.create_experiment(
        cfg.experimento_mlflow, artifact_location=(tmp_path / "artefactos").as_uri()
    )

    # El 5 de octubre de 2026 la corrida del día 2 ya procesó septiembre, el último mes de los datos
    run_id = pipeline_entrenamiento.ejecutar(cfg, date(2026, 10, 5))
    resultado = evaluacion.ejecutar(cfg)
    assert resultado["registrado"] and resultado["run_id"] == run_id

    # Pasó las verificaciones del ADR-0007: queda en producción sin intervención
    assert resultado["promovido"]
    vigente = MlflowClient(cfg.mlflow_uri).get_model_version_by_alias(
        cfg.modelo_registrado, cfg.alias_produccion
    )
    assert vigente.version == resultado["version"]
    # En la plataforma, `predecir` corre en un contenedor nuevo: su experimento activo es
    # "Default", no el del entrenamiento. Nada de la predicción puede depender de eso
    mlflow.set_experiment(experiment_id="0")
    predictor.ejecutar(cfg, ULTIMO_CERRADO)
    predictor.ejecutar(cfg, ULTIMO_CERRADO)  # un reintento de Airflow no duplica filas
    # Reportes solo lee la zona Predicciones (diagrama de despliegue): funciona sin MLflow
    salida = generar_reportes.ejecutar(
        replace(cfg, mlflow_uri="http://sin-mlflow:1"), ULTIMO_CERRADO
    )

    demanda = lakehouse.leer(cfg.lakehouse, "predicciones", publicacion.TABLA_DEMANDA)
    assert len(demanda) == len(BASES)
    assert {str(p) for p in demanda["periodo"]} == {"2026-11-01"}
    assert demanda["cantidad_observada"].isna().all()
    assert (demanda["cantidad_predicha"] > 0).all()

    metricas = lakehouse.leer(cfg.lakehouse, "predicciones", publicacion.TABLA_METRICAS)
    importancia = lakehouse.leer(cfg.lakehouse, "predicciones", publicacion.TABLA_IMPORTANCIA)
    assert importancia.columns.tolist() == publicacion.COLUMNAS_IMPORTANCIA
    assert set(metricas["segmento"]) == {*BASES, TOTAL}

    assert [p.rsplit("/", 1)[-1] for p in salida["reportes"]] == [
        "pronostico_glp_2026-11.xlsx",
        "pronostico_glp_2026-11.pdf",
    ]
    hojas = pd.read_excel(salida["reportes"][0], sheet_name=None)
    assert set(hojas) == {"Pronostico", "Historico", "Seguimiento", "Metricas", "Importancia"}
    # El método actual del mes pronosticado es lo vendido el mismo mes del año anterior
    assert demanda["cantidad_metodo_actual"].notna().all()
    seguimiento = lakehouse.leer(cfg.lakehouse, "predicciones", publicacion.TABLA_SEGUIMIENTO)
    assert seguimiento.empty  # ningún mes pronosticado está cerrado todavía

    # Toda la historia cerrada, por segmento, y los meses de prueba del modelo vigente
    ventas = lakehouse.leer(cfg.lakehouse, "predicciones", publicacion.TABLA_VENTAS)
    assert ventas.columns.tolist() == publicacion.COLUMNAS_VENTAS
    assert len(ventas) == 45 * len(BASES)  # ene-2023 a sep-2026, sin los meses futuros
    validacion = lakehouse.leer(cfg.lakehouse, "predicciones", publicacion.TABLA_VALIDACION)
    assert validacion.columns.tolist() == publicacion.COLUMNAS_VALIDACION
    assert validacion.notna().all().all()
    # El WAPE publicado del total sale de esos mismos meses
    meses = validacion.groupby("periodo")[["cantidad_sistema", "cantidad_observada"]].sum()
    wape = (meses["cantidad_sistema"] - meses["cantidad_observada"]).abs().sum() / meses[
        "cantidad_observada"
    ].sum()
    assert metricas.set_index("segmento").loc[TOTAL, "wape"] == pytest.approx(wape * 100)
    assert hojas["Pronostico"]["segmento"].tolist()[-1] == generar_reportes.TOTAL
    assert set(hojas["Importancia"]["segmento"]) == {"domestico"}


def test_predecir_falla_si_feature_no_llega_al_mes_de_la_corrida(features):
    from lojagas.ml.predictor import filas_a_predecir

    with pytest.raises(ValueError, match="datos hasta 2026-09"):
        filas_a_predecir(features, "2026-10-01", horizonte=2)
    X = filas_a_predecir(features, ULTIMO_CERRADO, horizonte=2)
    assert set(X["segmento"]) == set(BASES)
    assert {f"{m:%Y-%m}" for m in pd.to_datetime(X["mes"])} == {"2026-11"}


@pytest.mark.parametrize(
    ("fecha", "detiene"),
    [
        (date(2026, 10, 5), False),  # la corrida del 2 de octubre ya procesó septiembre
        (date(2026, 10, 1), False),  # antes del día 2 basta con agosto; septiembre sobra
        (date(2026, 11, 5), True),  # falta octubre: la corrida del 2 de noviembre no llegó
    ],
)
def test_reentrenar_exige_datos_hasta_el_ultimo_mes_procesado(features, fecha, detiene):
    datos = tabla_entrenamiento(features)  # llega hasta septiembre de 2026
    if detiene:
        with pytest.raises(ValueError, match="Feature llega hasta 2026-09"):
            verificar_datos_al_dia(datos, fecha, dia_prediccion=2)
    else:
        verificar_datos_al_dia(datos, fecha, dia_prediccion=2)
