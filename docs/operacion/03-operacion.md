# Operación

Para el administrador del sistema. El sistema corre solo; este documento dice qué revisar, cuándo y qué hacer cuando algo falla. Las consolas de Airflow y MLflow se abren con el túnel SSH ([02-instalacion.md](02-instalacion.md), paso 8).

## Calendario

| Cuándo | DAG | Qué hace |
|---|---|---|
| Día 2 de cada mes, 06:00 | `prediccion_mensual` | Baja de Odoo el último mes cerrado y los dos anteriores, actualiza los datos, predice el mes siguiente al actual y genera los reportes. El 2 de marzo predice abril |
| 5 de enero y 5 de julio, 03:00 | `reentrenamiento` | Vuelve a entrenar el modelo con toda la historia y deja una versión `candidato` en MLflow |
| Todos los días, 08:15 | `vias_diario` | Guarda el estado de las vías del ECU911 de ese día |
| Domingos, 04:00 | `limpieza_logs` | Borra los logs de tareas de más de 90 días |

Las horas son de Ecuador.

### Cambiar las fechas

Los días se cambian en el `.env`, sin tocar código:

| Variable | Por defecto | Qué cambia |
|---|---|---|
| `LOJAGAS_DIA_PREDICCION` | `2` | Día del mes de `prediccion_mensual` |
| `LOJAGAS_DIA_REENTRENAMIENTO` | `5` | Día del mes de `reentrenamiento` |
| `LOJAGAS_MESES_REENTRENAMIENTO` | `1,7` | Meses del reentrenamiento (1 a 12, separados por comas) |

Después: `docker compose up -d`, que vuelve a crear los contenedores de Airflow con los valores nuevos. En Airflow, la columna *Next Run* de cada DAG muestra la fecha nueva.

- **Los días van del 1 al 28**, que existen en todos los meses. Un valor fuera de rango no se ignora en silencio: Airflow deja de cargar los DAGs y muestra el error arriba de la lista. Se corrige el `.env` y se vuelve a levantar.
- **Cualquier día, el sistema solo usa meses cerrados.** Si la predicción corre el 16 de diciembre, procesa noviembre y predice enero; diciembre queda fuera porque no ha terminado. Las fuentes externas ajustan solas su rezago al día elegido.
- **El reentrenamiento se detiene si los datos no están al día.** Antes de entrenar comprueba que los datos lleguen al último mes que la predicción mensual ya debió procesar. Si no llegan (por ejemplo, porque la corrida del mes falló), se detiene con un mensaje que dice qué correr primero, en vez de entrenar con datos viejos. Por eso conviene que el día del reentrenamiento sea posterior al de la predicción; si es anterior, entrena con un mes menos.
- **Cuanto más tarde corre la predicción, menos anticipación queda** para el pedido del mes pronosticado, pero más tiempo tiene Odoo para registrar las facturas tardías del mes cerrado (ADR-0014).
- **Lanzar un DAG a mano funciona cualquier día:** *Trigger DAG*, con `fecha_ejecucion` si se quiere simular otra fecha.

## Cada mes, el día 2 o 3

1. En Airflow, la corrida de `prediccion_mensual` del día está en verde. **`ingesta_externas` puede quedar en rojo sin que importe:** si Copernicus no responde, la predicción sigue, porque el modelo no usa el clima.
2. El tablero (por el túnel SSH, `http://localhost:8000`) muestra el mes nuevo, y en *Reportes* están el Excel y el PDF.
3. En *Predicho frente a vendido*, el mes que se acaba de cerrar ya tiene lo vendido. Un error mucho mayor que el error medio esperado de ese segmento (por ejemplo, más de 5 % en el doméstico) se anota y se investiga: puede ser un problema de datos o un cambio real de la demanda.
4. Respaldo mensual ([04-respaldo.md](04-respaldo.md)).

## Cada semestre, después del 5 de enero y del 5 de julio

Si la corrida de `reentrenamiento` está en verde, no hay nada que hacer: la versión nueva pasó las verificaciones del [ADR-0007](../adr/0007-promocion-modelos.md) y ya está en producción (en MLflow, etiqueta `promocion = automatica`).

Solo hay que actuar en dos casos:

1. **`evaluacion` en rojo.** La versión nueva quedó como `candidato` y no se promovió; el sistema sigue con la anterior. El mensaje dice qué verificación falló (datos desactualizados, imagen con cambios sin commit, el doméstico no supera al método actual o el error empeora más de 25 %). Se revisa la corrida en MLflow y se decide: corregir y volver a lanzar el reentrenamiento, o mover el alias `produccion` a mano si el motivo no invalida la versión. Antes del día de la predicción siguiente.
2. **La corrida no superó al estacional ingenuo.** No hay versión nueva y el sistema sigue con la anterior. Es un hallazgo: se registra y se revisa el modelo.

## Cuando algo falla

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| `ingesta_odoo` en rojo con 401 o 403, o el mensaje "no es una key de la API de datasets" | El token de la API venció, se revocó o no es el correcto | Pedir a Lojagas un token nuevo (`lgml_…`), ponerlo en `ODOO_API_KEY` del `.env`, `docker compose up -d airflow-scheduler` y *Clear* de la tarea |
| `ingesta_odoo` en rojo por tiempo de espera o sin conexión | El servidor perdió la salida a internet | Revisar con TI la salida a `lojagasv17.odoo.com`; luego *Clear* |
| `predecir` en rojo: "Feature tiene datos hasta…" | La curación o las características no corrieron para ese mes | Ver qué tarea anterior falló, corregirla y hacer *Clear* desde ella |
| `predecir` en rojo: falta el alias `produccion` | Ninguna versión pasó todavía las verificaciones (por ejemplo, el primer reentrenamiento terminó con `evaluacion` en rojo) | Revisar el motivo en `evaluacion`, corregir y relanzar `reentrenamiento`; después *Clear* de `predecir` |
| `evaluacion` en rojo: "quedó como candidato y no se promovió" | Falló una verificación del ADR-0007 | Ver la sección del semestre, caso 1 |
| `curacion` en rojo: "Combinaciones sin segmento en mapa_segmentos.csv" | Odoo trae una categoría de producto que no está en `referencias/mapa_segmentos.csv` | Decidir con planificación a qué segmento va; actualizar el mapa en el repositorio y desplegar la versión nueva |
| El tablero no abre | El túnel SSH no está abierto, o no incluye `-L 8000:172.31.0.12:8000`; o el contenedor `interfaz` se detuvo | Abrir el túnel con las tres consolas; si sigue sin abrir, `docker compose ps` y `docker compose up -d interfaz`. Mientras tanto, los reportes están en `/srv/lojagas/reportes/` |
| Disco lleno | Logs o respaldos | `docker system df` y `du -sh /srv/lojagas/*`; borrar imágenes viejas con `docker image prune` |

Toda corrida se puede repetir: en Airflow, *Trigger DAG* de `prediccion_mensual` con `fecha_ejecucion` = el día 2 del mes que se quiere rehacer. Reemplaza ese mes en los datos y en los pronósticos; no duplica.

## Tareas de mantenimiento

**Actualizar el sistema** a una versión nueva del repositorio:

```bash
cd ~/glp-demand-prediction-lojagas && git pull
make build                      # anotar la etiqueta nueva (sin -dirty)
nano .env                       # LOJAGAS_IMAGE_TAG=<etiqueta nueva>
docker compose up -d
docker compose exec airflow-scheduler airflow dags test prueba_humo
```

No se actualiza entre el día 1 y el día 3 de un mes, ni del 4 al 6 de enero y de julio.

Para bajar versiones nuevas de las imágenes de terceros (PostgreSQL y el proxy), `docker compose pull --ignore-buildable`. Sin `--ignore-buildable`, Compose intenta bajar también las imágenes que el sistema construye (`lojagas/…`) y muestra "pull access denied": es un aviso esperado, no un error. No se usa `pull_policy: build` en el compose porque reconstruye las imágenes en cada `up`, y la imagen dejaría de ser la que se etiquetó con el commit.

**Cambiar la contraseña de la consola de Airflow:**

```bash
docker compose exec airflow-apiserver airflow users reset-password --username <usuario>
```

Pide la contraseña nueva sin mostrarla. Después se actualiza `AIRFLOW_ADMIN_PASSWORD` en el `.env` y en el gestor de contraseñas.

**Medir el consumo** durante una corrida: `scripts/medir_recursos.sh 2 /srv/lojagas/medicion.csv` en una sesión aparte; Ctrl+C al terminar.

**Parches del sistema operativo:** los aplica TI como en cualquier servidor. Después de reiniciar, la plataforma vuelve sola (`restart: unless-stopped`); se confirma con `docker compose ps`.

## Lo que no se hace

- No se publican los puertos de Airflow ni de MLflow (no se usa `compose.dev.yml` en el servidor). Se entra por el túnel SSH.
- No se comparten el `.env` ni la sal de seudonimización por correo, chat o carpetas compartidas.
- No se imprimen ni se exportan filas de Raw o Curated: tienen datos de clientes.
