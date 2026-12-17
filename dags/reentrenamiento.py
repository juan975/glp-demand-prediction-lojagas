"""Escenario +1 (c): reentrenamiento periódico.

Entrena candidatos con walk-forward (Tracking), evalúa y registra el mejor como
"candidato" (Model Registry). Si pasa las verificaciones del ADR-0007 se promueve sola a
"produccion"; si no, la tarea evaluacion termina en rojo con el motivo.
"""

from __future__ import annotations

from _comun import (
    DIA_REENTRENAMIENTO,
    FECHA_EJECUCION,
    INICIO,
    MESES_REENTRENAMIENTO,
    tarea,
)
from airflow.sdk import DAG, Param

with DAG(
    dag_id="reentrenamiento",
    # Semestral (5 de enero y 5 de julio, según 3.4.4 del documento); se cambia en el .env con
    # LOJAGAS_DIA_REENTRENAMIENTO y LOJAGAS_MESES_REENTRENAMIENTO
    schedule=f"0 3 {DIA_REENTRENAMIENTO} {MESES_REENTRENAMIENTO} *",
    start_date=INICIO,
    catchup=False,
    max_active_runs=1,
    tags=["lojagas", "entrenamiento"],
    params={
        "fecha_ejecucion": Param(
            None,
            type=["null", "string"],
            format="date",
            description="Fecha que se toma como la de la corrida: decide hasta qué mes "
            "tienen que llegar los datos para entrenar.",
        )
    },
) as dag:
    caracteristicas = tarea(
        "ingenieria_caracteristicas", "procesamiento", ["ingenieria-caracteristicas"]
    )
    # entrenar se detiene si los datos no llegan al último mes que ya debió procesarse
    entrenar = tarea(
        "pipeline_entrenamiento", "ml", ["entrenar", "--fecha-ejecucion", FECHA_EJECUCION]
    )
    evaluar = tarea("evaluacion", "ml", ["evaluar"])

    caracteristicas >> entrenar >> evaluar
