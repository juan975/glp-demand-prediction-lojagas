"""Qué mes procesa cada corrida (ADR-0014).

El DAG corre el día 2 del mes M y procesa el último mes cerrado, M−1: el 2 de noviembre
procesa octubre y, con horizonte 2, predice diciembre. El cálculo vive aquí y no en una
plantilla de Airflow: en Airflow 3 un cron sin intervalos hace que `data_interval_start`
sea la fecha de la propia corrida, no el inicio del mes anterior.
"""

from __future__ import annotations

from datetime import date, timedelta


def ultimo_mes_cerrado(fecha_ejecucion: date) -> date:
    """Primer día del mes anterior a la fecha de ejecución."""
    return (fecha_ejecucion.replace(day=1) - timedelta(days=1)).replace(day=1)


def validar_periodo(texto: str) -> date:
    """Un período es el primer día de un mes (YYYY-MM-01)."""
    periodo = date.fromisoformat(texto)
    if periodo.day != 1:
        raise ValueError(f"El período debe ser el día 1 de un mes: {texto}")
    return periodo


def ultimo_mes_procesado(fecha: date, dia_prediccion: int) -> date:
    """Último mes que la corrida mensual ya debió procesar en `fecha`.

    Si la corrida de este mes ya pasó (el día `dia_prediccion` o después), es el mes anterior;
    si todavía no, el de antes. Con la corrida el día 2: el 5 de enero, diciembre; el 1 de
    enero, noviembre.
    """
    cerrado = ultimo_mes_cerrado(fecha)
    return cerrado if fecha.day >= dia_prediccion else ultimo_mes_cerrado(cerrado)
