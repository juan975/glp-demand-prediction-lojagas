"""Fábrica de tareas DockerOperator compartida por los DAGs.

Airflow no ejecuta lógica de negocio: lanza las imágenes ingesta, procesamiento y ml
con un subcomando de `lojagas` (ver src/lojagas/cli.py).
"""

from __future__ import annotations

import os

import pendulum
from airflow.providers.docker.operators.docker import DockerOperator
from docker.types import Mount

DATA_ROOT = os.environ["LOJAGAS_DATA_ROOT"]  # ruta en el HOST, no en el contenedor Airflow
IMAGE_TAG = os.environ.get("LOJAGAS_IMAGE_TAG", "dev")
DOCKER_URL = os.environ.get("LOJAGAS_DOCKER_URL", "tcp://docker-proxy:2375")
NETWORK = os.environ.get("LOJAGAS_NETWORK", "lojagas_net")


def _dia(variable: str, defecto: int) -> int:
    """Un día del mes tomado del .env. Del 1 al 28, que existen en todos los meses: con un 30,
    la corrida de febrero no ocurriría. Un valor inválido detiene la carga del DAG con este
    mensaje (Airflow lo muestra arriba de la lista de DAGs) en vez de correr en otra fecha."""
    valor = os.environ.get(variable, str(defecto)).strip()
    if not valor.isdigit() or not 1 <= int(valor) <= 28:
        raise ValueError(f"{variable}={valor!r} en el .env: tiene que ser un día del 1 al 28")
    return int(valor)


def _meses(variable: str, defecto: str) -> str:
    """Meses del año (1 a 12, separados por comas) tomados del .env, como los pide un cron."""
    valor = os.environ.get(variable, defecto).strip()
    meses = [m.strip() for m in valor.split(",") if m.strip()]
    if not meses or not all(m.isdigit() and 1 <= int(m) <= 12 for m in meses):
        raise ValueError(f"{variable}={valor!r} en el .env: meses del 1 al 12 separados por comas")
    return ",".join(str(m) for m in sorted({int(m) for m in meses}))


# Calendario de los DAGs. Se cambia en el .env sin tocar código (docs/operacion/03-operacion.md).
DIA_PREDICCION = _dia("LOJAGAS_DIA_PREDICCION", 2)
DIA_REENTRENAMIENTO = _dia("LOJAGAS_DIA_REENTRENAMIENTO", 5)
MESES_REENTRENAMIENTO = _meses("LOJAGAS_MESES_REENTRENAMIENTO", "1,7")

# Desde cuándo existen los DAGs, no cuándo corren (eso lo dicen los schedule). Va en el pasado
# para que lanzarlos a mano funcione cualquier día: con una fecha futura, Airflow marca la
# corrida en verde sin ejecutar nada. Con catchup=False no se recuperan corridas pasadas.
INICIO = pendulum.datetime(2026, 11, 1, tz="America/Guayaquil")


def montaje(ruta: str, *, solo_lectura: bool) -> Mount:
    """Carpeta de `${LOJAGAS_DATA_ROOT}` montada en `/data`. Los bind mounts se resuelven en
    el host, así que el origen es una ruta del servidor, y tiene que existir antes de lanzar
    la tarea: Docker no la crea."""
    return Mount(
        source=f"{DATA_ROOT}/{ruta}", target=f"/data/{ruta}", type="bind", read_only=solo_lectura
    )


# Cada imagen monta solo las zonas que usa, con los permisos del diagrama de despliegue.
# Raw, con PII, solo lo ven la ingesta, que lo escribe, y el procesamiento, que lo lee;
# el contenedor de ML no ve ni Raw ni Curated.
MONTAJES = {
    "ingesta": [montaje("lakehouse/raw", solo_lectura=False)],
    "procesamiento": [
        montaje("lakehouse/raw", solo_lectura=True),
        montaje("lakehouse/curated", solo_lectura=False),
        montaje("lakehouse/feature", solo_lectura=False),
    ],
    "ml": [
        montaje("lakehouse/feature", solo_lectura=True),
        montaje("lakehouse/predicciones", solo_lectura=False),
        montaje("reportes", solo_lectura=False),
    ],
}

ENV_COMUN = {
    "LOJAGAS_LAKEHOUSE": "/data/lakehouse",
    "LOJAGAS_REPORTES": "/data/reportes",
    "MLFLOW_TRACKING_URI": "http://mlflow:5000",
    "LOJAGAS_IMAGE_TAG": IMAGE_TAG,
    # El mismo día del schedule: ingeniería de características y reentrenamiento lo usan
    "LOJAGAS_DIA_PREDICCION": str(DIA_PREDICCION),
}

# Día en que corre el DAG; el CLI deduce el mes cerrado (lojagas.comun.periodos).
# `params.fecha_ejecucion` permite simular o reprocesar una corrida desde la UI.
FECHA_EJECUCION = "{{ params.fecha_ejecucion or ds }}"

SECRETOS_ODOO = ("ODOO_URL", "ODOO_API_KEY")
SECRETO_PII = ("LOJAGAS_PII_SALT",)
SECRETOS_CDS = ("CDSAPI_URL", "CDSAPI_KEY")  # ERA5-Land (Copernicus)


def tarea(
    task_id: str,
    imagen: str,
    comando: list[str],
    secretos: tuple[str, ...] = (),
    **kwargs,
) -> DockerOperator:
    """Crea una tarea que corre `lojagas <comando>` en la imagen indicada.

    Cada tarea recibe solo los secretos que usa (R12): la API de Odoo, la ingesta;
    la clave de Copernicus, la ingesta externa;
    la sal de PII, la curación. El resto no ve ninguno.
    """
    return DockerOperator(
        task_id=task_id,
        image=f"lojagas/{imagen}:{IMAGE_TAG}",
        command=comando,
        docker_url=DOCKER_URL,
        network_mode=NETWORK,
        mounts=MONTAJES[imagen],
        environment={**ENV_COMUN, "LOJAGAS_RUN_ID": "{{ run_id }}"},
        private_environment={k: os.environ.get(k, "") for k in secretos},  # no salen en la UI
        mount_tmp_dir=False,  # con el proxy, la carpeta temporal de Airflow no existe en el host
        auto_remove="success",
        do_xcom_push=False,  # C-08 (R11): nada de la salida del contenedor llega a db_airflow
        **kwargs,
    )
