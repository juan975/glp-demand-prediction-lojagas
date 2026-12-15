"""DAG de humo de la plataforma.

Comprueba, sin tocar datos reales, que Airflow lanza un contenedor de trabajo
a través del proxy, que ese contenedor monta sus zonas del Lakehouse con los
permisos del diagrama de despliegue (escribe en Curated, Raw es de solo lectura
y Predicciones no existe), que alcanza MLflow por la red interna y que no ve el
proxy del socket. Se ejecuta solo a mano.
"""

from __future__ import annotations

import pendulum
from _comun import DOCKER_URL, IMAGE_TAG, MONTAJES, NETWORK
from airflow.providers.docker.operators.docker import DockerOperator
from airflow.sdk import DAG

SCRIPT = """
import os, socket, urllib.request
ruta = "/data/lakehouse/curated/_prueba_humo.txt"
with open(ruta, "w") as f:
    f.write(os.environ["LOJAGAS_RUN_ID"])
leido = open(ruta).read()
os.remove(ruta)
print("uid:", os.getuid(), "| Curated escribe y lee:", leido == os.environ["LOJAGAS_RUN_ID"])
try:
    open("/data/lakehouse/raw/_prueba_humo.txt", "w")
    print("Raw: ESCRIBIBLE")
except OSError as e:
    print("Raw: solo lectura ->", type(e).__name__)
print("Predicciones montada:", os.path.exists("/data/lakehouse/predicciones"))
salud = urllib.request.urlopen("http://mlflow:5000/health", timeout=10).read().decode()
print("mlflow /health:", salud)
try:
    socket.create_connection(("docker-proxy", 2375), timeout=3)
    print("proxy desde trabajo: ALCANZABLE")
except OSError as e:
    print("proxy desde trabajo: inalcanzable ->", type(e).__name__)
"""

with DAG(
    dag_id="prueba_humo",
    schedule=None,
    start_date=pendulum.datetime(2026, 11, 1, tz="America/Guayaquil"),
    catchup=False,
    tags=["plataforma"],
):
    DockerOperator(
        task_id="contenedor_lakehouse_mlflow",
        image=f"lojagas/procesamiento:{IMAGE_TAG}",
        entrypoint=["python", "-c"],
        command=[SCRIPT],
        docker_url=DOCKER_URL,
        network_mode=NETWORK,
        mounts=MONTAJES["procesamiento"],
        environment={"LOJAGAS_RUN_ID": "{{ run_id }}"},
        mount_tmp_dir=False,
        auto_remove="success",
        do_xcom_push=False,
    )
