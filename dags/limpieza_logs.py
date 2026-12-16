"""Mantenimiento de la plataforma: borra los logs de tareas de más de 90 días.

El volumen `airflow_logs` crece con cada tarea y Airflow 3 no borra los logs solo. Corre
los domingos de madrugada, fuera de las corridas del día 2 y del 5. No toca datos ni
modelos: solo archivos `.log` del volumen de logs, en el contenedor del scheduler.
"""

from __future__ import annotations

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Param

with DAG(
    dag_id="limpieza_logs",
    schedule="0 4 * * 0",
    start_date=pendulum.datetime(2026, 12, 1, tz="America/Guayaquil"),
    catchup=False,
    max_active_runs=1,
    tags=["plataforma"],
    params={"dias": Param(90, type="integer", minimum=30, description="Antigüedad mínima")},
):
    BashOperator(
        task_id="borrar_logs_antiguos",
        bash_command=(
            "find /opt/airflow/logs -type f -name '*.log' -mtime +{{ params.dias }} "
            "-print -delete | wc -l | xargs echo 'Logs borrados:'"
        ),
        do_xcom_push=False,  # C-08: nada de la salida llega a db_airflow
    )
