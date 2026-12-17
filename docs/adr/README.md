# Architecture Decision Records

Formato: contexto → decisión → alternativas → consecuencias. Un ADR **no se edita** después de aceptado. Si la decisión cambia, se crea uno nuevo que lo reemplaza (`Reemplaza a: 000X`).

| # | Decisión | Estado |
|---|---|---|
| [0001](0001-on-premise.md) | Despliegue on-premise | Aceptado |
| [0002](0002-docker-compose-dockeroperator-proxy.md) | Docker Compose + DockerOperator + proxy del socket | Aceptado |
| [0003](0003-postgresql-unico-motor.md) | PostgreSQL como único motor (db_airflow, db_mlflow) | Aceptado |
| [0004](0004-mlflow-proxy-artefactos.md) | MLflow como proxy de artefactos | Aceptado (la tercera consecuencia la reemplaza el 0015) |
| [0005](0005-ingesta-odoo-api.md) | Ingesta de Odoo por API | Aceptado |
| [0006](0006-delta-lake-sin-dvc.md) | Versionado de datos con Delta Lake, sin DVC | Aceptado |
| [0007](0007-promocion-modelos.md) | Promoción automática de modelos, con verificaciones; manual solo cuando fallan | **Propuesto**: falta confirmarlo con Lojagas |
| [0011](0011-interfaz-contenedor-unico.md) | Interfaz de consulta en un único contenedor, desacoplada por archivos | Aceptado (quién escribe las métricas lo reemplaza el 0016) |
| [0012](0012-acceso-sin-autenticacion-segmentacion.md) | Acceso sin autenticación por segmentación de red, y retiro del SMB | Aceptado (el acceso por la red lo reemplaza el 0018) |
| [0013](0013-vistas-documentadas-con-diagrama.md) | Vistas de arquitectura que se documentan con diagrama | Aceptado |
| [0014](0014-calendario-horizonte.md) | Calendario de ejecución y horizonte de predicción | **Propuesto**: falta la fecha límite de pedido de Lojagas |
| [0015](0015-segmentacion-red.md) | Segmentación de red de la plataforma | Aceptado |
| [0016](0016-publicacion-desde-prediccion.md) | Publicación de resultados desde la predicción (`publicacion.py`) | Aceptado |
| [0017](0017-modo-acompanamiento.md) | Modo de acompañamiento antes de usar el sistema para el pedido | **Propuesto**: faltan los criterios confirmados por Lojagas |
| [0018](0018-tablero-por-tunel.md) | El tablero se abre por túnel SSH, como Airflow y MLflow | Aceptado |

## Pendientes (ya comprometidos en la tesis)

- 0008: umbrales de monitoreo de degradación (qué WAPE dispara el reentrenamiento).
- 0009: mecanismo de entrada para validar cuotas (archivo manual o API).
- 0010: escenario ad hoc. Definir si existe y en qué forma (issue de I-03, etiqueta `tesis`).
