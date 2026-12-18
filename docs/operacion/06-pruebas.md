# Ruta de pruebas

Para el administrador del sistema y el equipo del proyecto. Es la verificación de que el sistema es seguro y funciona antes de darlo por instalado. Se corre completa dos veces: primero en el entorno de desarrollo y después en el servidor de Lojagas, donde se agregan las pruebas de red real (marcadas **servidor**). Se repite después de cada actualización del sistema y una vez al año.

Cada prueba dice qué se verifica, cómo y qué tiene que salir. Si una no da lo esperado, el sistema no se da por bueno hasta corregirla. Los resultados se anotan en la tabla del final.

En los comandos, `<…>` es un valor que hay que reemplazar. Se corren desde la carpeta del repositorio en el servidor (o en desarrollo). Ninguna prueba imprime filas de clientes.

## Seguridad

**S1. El tablero solo se abre por túnel** (servidor)
Desde cualquier equipo de la red, sin túnel, y después con el túnel abierto (`-L 8000:172.31.0.12:8000`):
```bash
curl -s -o /dev/null -w "%{http_code}\n" --max-time 5 http://<IP del servidor>:8000/salud   # sin túnel
curl -s -o /dev/null -w "%{http_code}\n" --max-time 5 http://localhost:8000/salud             # con túnel
```
Esperado: `000` sin túnel y `200` con túnel. La prueba que cuenta es la de la IP del servidor: `localhost` puede estar respondiendo un Docker Desktop local (ver [02-instalacion.md](02-instalacion.md), paso 8). Además, `docker compose ps` no muestra puertos publicados en ningún servicio.

**S2. Airflow y MLflow no se publican** (servidor)
Desde cualquier equipo de la red:
```bash
curl -s -o /dev/null -w "%{http_code}\n" --max-time 5 http://<IP del servidor>:8080/
curl -s -o /dev/null -w "%{http_code}\n" --max-time 5 http://<IP del servidor>:5000/
```
Esperado: `000` en los dos. Con el túnel SSH abierto ([02-instalacion.md](02-instalacion.md), paso 8) responden en `localhost`.

**S3. La interfaz no llega a ningún otro contenedor**
Se prueba por IP, no por nombre: un nombre que no resuelve no prueba que la IP sea inalcanzable (ADR-0015).
```bash
for par in postgres:5432 mlflow:5000 airflow-apiserver:8080 docker-proxy:2375; do
  c=${par%:*}; puerto=${par#*:}
  for ip in $(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' lojagas-$c-1); do
    docker compose exec -T interfaz python -c "import socket; s=socket.socket(); s.settimeout(3); print('$c $ip', 'ALCANZABLE' if s.connect_ex(('$ip', $puerto)) == 0 else 'inalcanzable')"
  done
done
```
Esperado: todas las líneas dicen `inalcanzable`.

**S4. El proxy del socket de Docker**
Solo el scheduler lo alcanza, y no permite operaciones fuera de su lista:
```bash
docker compose exec -T airflow-scheduler python -c "import urllib.request as u
try: u.urlopen('http://docker-proxy:2375/volumes', timeout=5); print('VOLUMES permitido')
except Exception as e: print('VOLUMES rechazado:', e)"
```
Esperado: `VOLUMES rechazado`. Que los contenedores de trabajo no lo vean lo prueba S5.

**S5. Cada contenedor monta solo sus zonas**
```bash
docker compose exec airflow-scheduler airflow dags test prueba_humo
docker inspect lojagas-interfaz-1 --format '{{range .Mounts}}{{.Destination}} escritura={{.RW}}{{"\n"}}{{end}}'
```
Esperado en la prueba de humo: `Curated escribe y lee: True`, `Raw: solo lectura`, `Predicciones montada: False`, `proxy desde trabajo: inalcanzable` y `state=success`. En la interfaz: solo `/data/lakehouse/predicciones` y `/data/reportes`, los dos con `escritura=false`.

**S6. Los secretos no quedan a la vista**
```bash
# El comando de airflow-init no lleva la contraseña
docker inspect lojagas-airflow-init-1 --format '{{json .Config.Cmd}}' | grep -o 'password[^,]*'
# Ni el token de Odoo ni la sal aparecen en los logs
docker compose exec -T airflow-scheduler sh -c 'grep -rlF "$ODOO_API_KEY" /opt/airflow/logs | wc -l; grep -rlF "$LOJAGAS_PII_SALT" /opt/airflow/logs | wc -l'
# Nada de la salida de las tareas queda en la base de Airflow
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d db_airflow -tAc "select dag_id, count(*) from xcom group by dag_id"'
```
Esperado: el comando muestra solo `$(cat /run/secrets/airflow_admin_password)`; los dos conteos dan `0`; la consulta de XCom no devuelve filas. Además, en Airflow, *Admin → Variables* y *Connections* están vacías.

**S7. Los datos personales no salen de donde deben estar**
```bash
LOJAGAS_LAKEHOUSE=<LOJAGAS_DATA_ROOT>/lakehouse uv run --no-dev --extra procesamiento python -c "
import os
from pathlib import Path
from deltalake import DeltaTable
from lojagas.procesamiento.anonimizacion import COLUMNAS_PERMITIDAS, COLUMNAS_HASH, COLUMNAS_COORDENADAS
raiz = Path(os.environ['LOJAGAS_LAKEHOUSE'])
lista = set(COLUMNAS_PERMITIDAS + COLUMNAS_HASH + COLUMNAS_COORDENADAS)
cols = set(DeltaTable(str(raiz / 'curated' / 'ventas_lineas')).schema().to_arrow().names)
print('Curated fuera de la lista blanca:', sorted(cols - lista))
for t in ['demanda_mensual', 'metricas_modelo_vigente', 'importancia_variables']:
    print(t, DeltaTable(str(raiz / 'predicciones' / t)).schema().to_arrow().names)
"
docker compose exec -T airflow-scheduler sh -c 'grep -rlE "\b[0-9]{10}001\b" /opt/airflow/logs | wc -l'
```
Esperado: Curated sin columnas fuera de la lista blanca (`[]`); las tablas de Predicciones solo con segmento, mes, cantidades, métricas y variables, ninguna de cliente; ningún log con un número de RUC (`0`). Solo se leen nombres de columnas, nunca filas.

**S8. Ningún contenedor propio corre como root**
```bash
for i in ingesta procesamiento ml interfaz; do docker run --rm --entrypoint id lojagas/$i:<LOJAGAS_IMAGE_TAG>; done
docker compose exec -T mlflow id
```
Esperado: `uid=<LOJAGAS_UID>` en todos, nunca `uid=0`.

**S9. El tablero no acepta escrituras ni sale de su carpeta**
```bash
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://localhost:8000/
curl -s -o /dev/null -w "%{http_code}\n" "http://localhost:8000/reportes/..%2F..%2Fetc%2Fpasswd"
```
Esperado: `405` y `404`.

**S10. El servidor** (servidor)
```bash
lsblk -f | grep -i crypt            # disco cifrado (o confirmación escrita de TI si cifra el hipervisor)
sudo sshd -T | grep -E '^(passwordauthentication|permitrootlogin)'
stat -c %a .env
grep '^LOJAGAS_IMAGE_TAG=' .env
sudo ufw status
```
Esperado: el disco aparece como `crypto_LUKS`; `passwordauthentication no` y `permitrootlogin no` (SSH solo con llave); `.env` con `600`; la etiqueta de la imagen sin `-dirty`; SSH permitido solo desde los equipos de administración. Lo que TI decida no aplicar (cifrado, llave, restricción por IP) se anota en el acta como riesgo aceptado.

En la VM de Lojagas (17 dic), TI decidió no cifrar el disco, mantener SSH con contraseña y no restringir por IP, porque el servidor no está expuesto a internet; el cortafuegos tampoco hace falta para las consolas, que no publican puertos (ADR-0018). Ahí la prueba se da por buena con `permitrootlogin` distinto de `yes` (en Ubuntu viene `without-password`: root no entra con contraseña), `.env` en `600` y la etiqueta sin `-dirty`, y las tres decisiones van al acta como riesgos aceptados, con el visto bueno escrito de Lojagas sobre el disco sin cifrar.

**S11. Vulnerabilidades conocidas en las dependencias**
```bash
uv export --frozen --no-hashes --all-extras --no-dev --no-emit-project > /tmp/requisitos.txt
uvx --python 3.11 pip-audit -r /tmp/requisitos.txt --no-deps --disable-pip
```
Esperado: `No known vulnerabilities found`, o cada una anotada con su motivo (por ejemplo, una que afecta una función que el sistema no usa, como la CVE de MLflow que el ADR-0015 explica). Una vulnerabilidad con versión corregida se resuelve con `uv lock --upgrade-package <paquete>`, las pruebas y un PR. `--no-emit-project` deja fuera al propio sistema, y `--python 3.11` es la versión del proyecto. Es la única prueba que necesita internet además de las salidas del sistema.

## Funcionamiento

**F1. Las pruebas automáticas** (desarrollo y CI)
```bash
uv run pytest -q && uv run ruff check . && uv run ruff format --check .
```
Esperado: todo en verde. El CI de GitHub corre lo mismo en cada PR.

**F2. La plataforma está arriba**
```bash
docker compose ps
```
Esperado: `postgres`, `mlflow`, `docker-proxy`, `airflow-apiserver`, `airflow-scheduler`, `airflow-dag-processor` e `interfaz` encendidos (la interfaz `healthy`); `airflow-init` terminado con código 0.

**F3. La prueba de humo** es la de S5: `state=success`.

**F4. La ingesta trae todo el histórico y un reintento no duplica**
Después de la carga del histórico ([02-instalacion.md](02-instalacion.md), paso 9), contar meses y filas por mes; volver a correr un mes y contar otra vez:
```bash
LOJAGAS_LAKEHOUSE=<LOJAGAS_DATA_ROOT>/lakehouse uv run --no-dev --extra ingesta python -c "
import os; from pathlib import Path; from deltalake import DeltaTable
dt = DeltaTable(str(Path(os.environ['LOJAGAS_LAKEHOUSE']) / 'raw' / 'ventas_lineas'))
c = dt.to_pyarrow_table(columns=['_periodo']).to_pandas()['_periodo'].value_counts().sort_index()
print(len(c), 'meses'); print(c.tail(3).to_string())
"
```
Esperado: un mes por cada mes desde enero de 2023 hasta el último cerrado, y el mismo conteo de filas del último mes antes y después del reintento.

**F5. Curación y características**
En Airflow, la corrida de `prediccion_mensual` muestra `curacion` e `ingenieria_caracteristicas` en verde: los contratos de datos se validaron (si un contrato falla, la tarea se detiene). La tarea `predecir` comprueba sola que Feature llega hasta el último mes cerrado y que el mes a predecir tiene todas sus variables.

**F6. El reentrenamiento reproduce el resultado esperado**
Lanzar `reentrenamiento` y, en MLflow, abrir su corrida.
Esperado: `congelada.total.wape` menor que `estacional_ingenuo.total.wape`; etiqueta `supera_estacional_ingenuo = True`; la versión nueva con los alias `candidato` y `produccion` y la etiqueta `promocion = automatica`; etiquetas `git_sha`, `imagen_tag` y `delta_version.feature.demanda_mensual` presentes. Con datos hasta noviembre de 2026, el total da 2,00 % frente a 3,41 % (21 meses de prueba); con más meses cambia, y se anota.

**F7. La predicción llega igual a todas partes**
Después de promover el modelo y correr `predecir` y `generar_reportes`:
Esperado: el tablero muestra el mes que corresponde (el 2 de marzo, abril) con los tres segmentos y el total; el Excel y el PDF de ese mes tienen las mismas cifras que el tablero.

**F8. Las fallas se controlan**
Una por vez, y se deja todo como estaba después de cada una:

| Falla provocada | Cómo | Esperado |
|---|---|---|
| Copernicus no responde | En desarrollo, una `CDSAPI_KEY` inválida en el `.env` y `docker compose up -d airflow-scheduler` | `ingesta_externas` en rojo; el resto de la corrida en verde y el tablero actualizado |
| Token de Odoo inválido | Un `ODOO_API_KEY` que no empiece con `lgml_` | `ingesta_odoo` en rojo con el mensaje "no es una key de la API de datasets"; nada después corre |
| Sin modelo en producción | En MLflow, quitar el alias `produccion` | `predecir` en rojo; el tablero sigue mostrando el mes anterior |
| Mes repetido | *Trigger DAG* de `prediccion_mensual` con la misma `fecha_ejecucion` dos veces | Ningún mes duplicado en Raw ni en el tablero |

**F9. El servidor se reinicia y todo vuelve** (servidor)
`sudo reboot`; al volver, `docker compose ps` como en F2 y el tablero abre por el túnel.

**F10. Respaldo y restauración**
Seguir [04-respaldo.md](04-respaldo.md) y restaurar en una VM de prueba.
Esperado: el tablero muestra los mismos pronósticos y MLflow tiene la misma versión con alias `produccion`.

**F11. Recursos y duración**
Durante una corrida completa, en otra sesión: `scripts/medir_recursos.sh 2 <archivo.csv>` y Ctrl+C al terminar.
Esperado: pico de RAM de todos los contenedores muy por debajo de lo asignado (en desarrollo, el 16 de diciembre de 2026: 4,0 GiB; en la VM de Lojagas, el 18 de diciembre: 5,4 GiB, con MLflow en 2,5 GiB). Se anota también cuánto tardó la corrida.

**F12. La primera corrida automática** (servidor)
El día 3 del primer mes después de instalar: la corrida de `prediccion_mensual` del día 2 está en verde sin que nadie la lanzara, y el tablero muestra el mes nuevo.

## Registro de resultados

| Prueba | Fecha | Entorno | Resultado | Observación |
|---|---|---|---|---|
| S1 a S11 | | | | |
| F1 a F12 | | | | |
