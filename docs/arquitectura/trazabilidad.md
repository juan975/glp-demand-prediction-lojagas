# Trazabilidad arquitectura ↔ código

Esta tabla demuestra la correspondencia entre las vistas del 4+1 (ISO/IEC/IEEE 42010). Cada componente del **diagrama de despliegue** tiene su archivo en el código (la correspondencia de nombres está debajo de la tabla). Si una fila queda sin código o un archivo queda sin fila, hay una inconsistencia que se corrige en el mismo PR.

| Conceptual (diseño arquitectónico) | Contenedor (diagrama de despliegue) | Artefacto del diagrama → código | Tarea del DAG |
|---|---|---|---|
| Ingesta e integración de datos | Ingesta | `ingesta.py` → `src/lojagas/ingesta/ingesta.py` (+ `odoo_api.py`, `externas/`) | `ingesta_odoo`, `ingesta_externas` |
| Lakehouse: zona cruda | `Data Lakehouse/Zona Raw/` | `comun/lakehouse.py` | — |
| Preparación de datos | Procesamiento | `curacion.py` → `procesamiento/curacion.py` | `curacion` |
| Lakehouse: zona curada | `Data Lakehouse/Zona Curated/` | `comun/lakehouse.py` | — |
| Preparación de datos | Procesamiento | `ingenieria_caracteristicas.py` → `procesamiento/ingenieria_caracteristicas.py` | `ingenieria_caracteristicas` |
| Lakehouse: zona de características | `Data Lakehouse/Zona Feature/` | `comun/lakehouse.py` | — |
| Modelado: selección del modelo | ML | `pipeline_entrenamiento.py` → `ml/pipeline_entrenamiento.py` | `pipeline_entrenamiento` |
| Modelado: entrenamiento | ML | `pipeline_entrenamiento.py` (+ `walk_forward.py`) | `pipeline_entrenamiento` |
| Modelado: evaluación | ML | `evaluacion.py` → `ml/evaluacion.py` (+ `metricas.py`) | `evaluacion` |
| Gestión: registro de experimentos | MLflow: Tracking | `comun/config.py` (`experimento_mlflow`) | — |
| Gestión: modelo seleccionado | MLflow: Model Registry | `comun/config.py` (alias `candidato` / `produccion`) | — |
| Gestión: monitoreo de desempeño | _(sin artefacto, ver I-11)_ | — | — |
| _(implícito en el modelado)_ | ML | `predictor.py` → `ml/predictor.py` | `predecir` |
| Lakehouse: zona de predicciones | `Data Lakehouse/Predicciones/` | `comun/lakehouse.py` (zona `predicciones`) | — |
| Reportes: entrega periódica | ML → `reportes/` | `generar_reportes.py` → `ml/generar_reportes.py` | `generar_reportes` |
| Aprovisionamiento de resultados | ML → `Predicciones/` (tablas de los tableros) | `ml/publicacion.py`, llamado por `predictor.py` | `predecir` |
| Modelado: configuración congelada | ML | `ml/modelos/por_segmento.py` | `pipeline_entrenamiento`, `predecir` |
| Tablero de consulta: interfaz web | Interfaz | `app.py` → `src/lojagas/interfaz/app.py` | — |
| Aprovisionamiento de resultados | Interfaz (solo lectura sobre `predicciones/` y `reportes/`) | `interfaz/app.py` | — |
| Orquestación de procesos | Airflow: API Server + Scheduler + DAG Processor | `dags/` | — |
| _(no aparece en el conceptual)_ | Proxy Docker (HAProxy, TCP 2375) | `docker-compose.yml` → `docker-proxy` | — |
| _(no aparece en el conceptual)_ | PostgreSQL: `db_airflow`, `db_mlflow` → `pg_data/` | `docker/postgres/init/01-bases.sh` | — |
| _(verificación de la plataforma)_ | Airflow → contenedor de trabajo | `dags/prueba_humo.py` | `contenedor_lakehouse_mlflow` |
| _(mantenimiento de la plataforma)_ | Airflow (scheduler) → `airflow_logs` | `dags/limpieza_logs.py` | `borrar_logs_antiguos` |

### Componentes del diagrama de despliegue → código

El diagrama de despliegue nombra componentes, no archivos:

| Componente del diagrama | Código |
|---|---|
| Ingesta | `ingesta/ingesta.py` (+ `odoo_api.py`, `externas/`) |
| Curación · Ingeniería de Características | `procesamiento/curacion.py` · `procesamiento/ingenieria_caracteristicas.py` |
| Entrenamiento · Evaluación | `ml/pipeline_entrenamiento.py` · `ml/evaluacion.py` |
| Predicción · Reportes | `ml/predictor.py` · `ml/generar_reportes.py` |
| Aplicación web (backend + frontend) | `interfaz/app.py` |
| Dashboard Airflow · Scheduler · DAG Processor | servicios `airflow-apiserver`, `airflow-scheduler` y `airflow-dag-processor` de `docker-compose.yml`; DAGs en `dags/` |
| Docker Socket Proxy (HAProxy) | servicio `docker-proxy` de `docker-compose.yml` |
| Motor DBMS PostgreSQL · `db_airflow` · `db_mlflow` | servicio `postgres`; `docker/postgres/init/01-bases.sh` |
| Tracking · Model Registry | servicio `mlflow`; `docker/mlflow/Dockerfile` |
| Servidor SSH | el del sistema operativo de la VM (ADR-0015); no es un contenedor |
| «mount» ro/rw de los contenedores efímeros | `dags/_comun.py` (`MONTAJES`) |
| «mount» de los contenedores permanentes | `docker-compose.yml` |
| `referencias/` | se copia en las imágenes (`docker/*/Dockerfile`); no se monta |

«Dashboard Airflow» es el API Server de Airflow 3, que sirve la interfaz web (I-30).

El proxy del socket y PostgreSQL no aparecen en el diagrama conceptual a propósito: son decisiones de despliegue, no capacidades del sistema. Mezclarlas en la vista conceptual la volvería una vista de infraestructura, que es justamente lo que el docente pidió evitar.

## Huecos detectados (issues con la etiqueta `tesis`)

- **I-11 (abierto):** el conceptual promete «monitoreo de desempeño» dentro de la gestión del modelo, y la sección 2.5.2 del Word habla de detección de drift, pero ningún artefacto lo implementa. Hasta que exista, el monitoreo es una lectura manual de las métricas que `predictor.py` publica en la zona de predicciones (la tabla `demanda_mensual` trae lo predicho junto a lo vendido).
- **I-30 (resuelto):** Despliegue_v4 ya dibuja API Server, Scheduler y DAG Processor. El *Webserver* no existe en Airflow 3 y el diagrama dejó de nombrarlo.
- **I-31 (resuelto):** la zona de predicciones aparece ahora en las dos vistas y en el Word.
- **I-10 (resuelto):** el conceptual v3 incorpora el bloque de gestión del modelo, con registro de experimentos y modelo seleccionado, y el modelado se dibuja como proceso iterativo.
- **I-36 a I-40 (resueltos):** la interfaz de consulta está en la vista lógica, en el despliegue y en el código (las vistas que llevan diagrama, ADR-0013). El acceso sin autenticación quedó registrado en el ADR-0012 y la sección 1.6 ya declara DSR como metodología y CRISP-DM como subproceso.
