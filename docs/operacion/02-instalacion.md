# Instalación en el servidor

Para el administrador del sistema. Se hace una vez, en la VM que preparó TI ([01-requisitos-servidor.md](01-requisitos-servidor.md)), conectado por SSH. Lleva medio día, sobre todo por la construcción de las imágenes y la carga del histórico.

En los comandos, `<…>` es un valor que hay que reemplazar.

## 1. Docker Engine

Desde el repositorio oficial de Docker (el paquete `docker.io` de Ubuntu es más viejo; Docker Desktop no sirve):

```bash
sudo apt-get update && sudo apt-get install -y ca-certificates curl git make
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"   # cerrar la sesión SSH y volver a entrar
docker run --rm hello-world
```

Estar en el grupo `docker` equivale a ser root en el servidor: solo el administrador.

**Si `apt-get update` se queda esperando** en una dirección IPv6 (`Connecting to … (2800:…)`) o termina con *Network is unreachable*, la red del servidor no tiene salida por IPv6. Pasó en la instalación del 17 dic. Se obliga a apt a usar IPv4:

```bash
echo 'Acquire::ForceIPv4 "true";' | sudo tee /etc/apt/apt.conf.d/99force-ipv4
```

Si el espejo de Ecuador (`ec.archive.ubuntu.com`) sigue fallando, se cambia por el principal en `/etc/apt/sources.list.d/ubuntu.sources` (`sudo sed -i 's#http://ec.archive.ubuntu.com#http://archive.ubuntu.com#' /etc/apt/sources.list.d/ubuntu.sources`) y se repite `sudo apt-get update`.

## 2. Código y carpeta de datos

```bash
git clone https://github.com/juan975/glp-demand-prediction-lojagas.git ~/glp-demand-prediction-lojagas
cd ~/glp-demand-prediction-lojagas
sudo mkdir -p /srv/lojagas && sudo chown "$USER": /srv/lojagas   # en el disco cifrado
id -u   # anotar: va en AIRFLOW_UID y LOJAGAS_UID
```

## 3. Archivo `.env`

```bash
cp .env.example .env && chmod 600 .env
```

Valores de producción (los que no están aquí se dejan como vienen):

| Variable | Valor |
|---|---|
| `LOJAGAS_DATA_ROOT` | `/srv/lojagas` |
| `AIRFLOW_UID`, `LOJAGAS_UID` | el resultado de `id -u` |
| `ODOO_URL` | `https://lojagasv17.odoo.com` |
| `ODOO_API_KEY` | el token de la API de datasets que entrega Lojagas (empieza con `lgml_`) |
| `CDSAPI_URL`, `CDSAPI_KEY` | los de la cuenta de Copernicus |
| `AIRFLOW_ADMIN_USER`, `AIRFLOW_ADMIN_PASSWORD` | usuario y contraseña de la consola de Airflow |
| `POSTGRES_PASSWORD`, `AIRFLOW_DB_PASSWORD`, `MLFLOW_DB_PASSWORD` | contraseñas largas y distintas |
| `LOJAGAS_DIA_PREDICCION`, `LOJAGAS_DIA_REENTRENAMIENTO`, `LOJAGAS_MESES_REENTRENAMIENTO` | opcionales: el calendario de los DAGs (2, 5 y `1,7` si no se ponen; [03-operacion.md](03-operacion.md#cambiar-las-fechas)) |

**No se define `COMPOSE_FILE`.** `compose.dev.yml` es solo para desarrollo: publica Airflow y MLflow, y en el servidor no deben estar publicados.

Los secretos se generan en el servidor:

```bash
# AIRFLOW_FERNET_KEY
python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
# AIRFLOW_JWT_SECRET y LOJAGAS_PII_SALT (uno distinto cada vez)
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

La sal (`LOJAGAS_PII_SALT`), la clave Fernet y las contraseñas se guardan **en el gestor de contraseñas de Lojagas** antes de seguir. Si se pierden no se recuperan ([04-respaldo.md](04-respaldo.md)). El `.env` nunca se copia a un correo, a un chat ni a una carpeta compartida.

## 4. Carpetas

```bash
make dirs
```

Crea dentro de `/srv/lojagas` el Lakehouse (`raw`, `curated`, `feature`, `predicciones`), `mlruns`, `pg_data` y `reportes`. Docker no las crea por su cuenta: una tarea falla si falta la suya.

## 5. Imágenes

```bash
make build
```

Construye todas las imágenes con las versiones exactas de `uv.lock` y las etiqueta con el commit. Al final imprime la etiqueta: se copia en `LOJAGAS_IMAGE_TAG` del `.env`. **Si la etiqueta termina en `-dirty`, hay cambios sin commit en el servidor:** no se despliega así.

## 6. Levantar la plataforma

```bash
docker compose up -d
docker compose ps
```

Tienen que quedar encendidos `postgres`, `mlflow`, `docker-proxy`, `airflow-apiserver`, `airflow-scheduler`, `airflow-dag-processor` e `interfaz` (este último, `healthy`), y `airflow-init` terminado con código 0.

## 7. Acceso por SSH

El sistema no publica ningún puerto: Airflow, MLflow y el tablero se abren por túnel SSH (ADR-0018). La única entrada al servidor es el SSH, así que es lo que hay que proteger. Recomendado: SSH solo desde los equipos de quienes administran, con cuidado de no cerrarse la puerta:

```bash
sudo ufw allow from <IP del administrador> to any port 22 proto tcp
sudo ufw enable
```

Y SSH solo con llave, nunca con contraseña. Primero, desde el equipo del administrador, `ssh-copy-id <usuario>@<IP de la VM>` y comprobar que entra sin pedir contraseña. Después, en el servidor:

```bash
printf "PasswordAuthentication no\nPermitRootLogin no\n" | sudo tee /etc/ssh/sshd_config.d/90-lojagas.conf
sudo systemctl reload ssh
```

Antes de cerrar la sesión abierta, entrar desde otra terminal para confirmar que la llave funciona. Si TI decide no restringir por IP o no usar llave, se anota en el acta de entrega como riesgo aceptado.

## 8. Comprobaciones

Desde el equipo del administrador, abrir el túnel a las consolas (la ventana queda abierta):

```bash
ssh -L 8080:172.30.0.11:8080 -L 5000:172.30.0.10:5000 -L 8000:172.31.0.12:8000 <usuario>@<IP de la VM>
```

Airflow queda en `http://localhost:8080`, MLflow en `http://localhost:5000` y el tablero en `http://localhost:8000`. Al cerrar la ventana del túnel, los tres dejan de abrir.

**Si el equipo desde el que se abre el túnel tiene Docker Desktop con el entorno de desarrollo**, los puertos 8080, 5000 y 8000 de `localhost` ya están ocupados por ese entorno, y el navegador muestra el sistema local, no el del servidor (pasó en la instalación del 17 dic). En ese caso se usan otros puertos locales: `ssh -L 18080:172.30.0.11:8080 -L 15000:172.30.0.10:5000 -L 18000:172.31.0.12:8000 <usuario>@<IP de la VM>`, y se abren `localhost:18080`, `localhost:15000` y `localhost:18000`. Para saber qué programa ocupa un puerto en Windows: `netstat -ano | findstr :8000` y `tasklist /FI "PID eq <número>"`. Luego, la [ruta de pruebas](06-pruebas.md) completa, que incluye las seis comprobaciones de la [vista de despliegue](../arquitectura/03-vista-despliegue/README.md#qué-comprobar-antes-de-dar-el-despliegue-por-bueno). La segunda es la prueba de humo:

```bash
docker compose exec airflow-scheduler airflow dags test prueba_humo
```

En la salida tienen que aparecer: `Curated escribe y lee: True`, `Raw: solo lectura`, `Predicciones montada: False`, `mlflow /health: OK`, `proxy desde trabajo: inalcanzable` y `state=success`.

## 9. Histórico de ventas

Una sola vez, desde el servidor. Necesita `uv`, que instala Python y las librerías de la ingesta en el usuario:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.bashrc
LOJAGAS_LAKEHOUSE=/srv/lojagas/lakehouse uv run --no-dev --extra ingesta --env-file .env \
  python scripts/historico_odoo.py --desde 2023-01-01 --hasta <último mes cerrado, AAAA-MM-01>
```

Pide los datos a la API en tramos de 12 meses y los guarda en Raw. Solo imprime meses y versiones, nunca filas.

## 10. Primera corrida

Con el túnel abierto. Se mide a la vez el consumo real, en otra sesión SSH:

```bash
cd ~/glp-demand-prediction-lojagas && scripts/medir_recursos.sh 2 /srv/lojagas/medicion_inicial.csv
```

1. En Airflow, activar (quitar la pausa) `prediccion_mensual` y `reentrenamiento`: un DAG pausado no corre ni lanzado a mano, la corrida se queda en cola. **Al activar `prediccion_mensual`, Airflow lanza solo la corrida del último día de predicción que ya pasó** (`scheduled__AAAA-MM-02…`); esa es la primera corrida y no hace falta lanzarla a mano. Si el día de predicción del mes todavía no llegó, se lanza con *Trigger DAG* y `fecha_ejecucion` = el día 2 del mes en curso. La ingesta, la curación y las características terminan en verde. **`predecir` falla, y es lo esperado:** todavía no hay modelo en producción.
2. `reentrenamiento` → *Trigger DAG*. Al terminar, en MLflow aparece la versión 1 del modelo `lojagas_demanda_glp` con los alias `candidato` y `produccion`: pasó las verificaciones del [ADR-0007](../adr/0007-promocion-modelos.md) y se promovió sola. Si la tarea `evaluacion` quedó en rojo, el mensaje dice qué verificación falló ([03-operacion.md](03-operacion.md#cuando-algo-falla)).
3. En Airflow, en la corrida del paso 1, tarea `predecir` → *Clear*, incluyendo las siguientes. Terminan en verde.
4. Con el túnel abierto, `http://localhost:8000`: el tablero muestra el pronóstico. En `/srv/lojagas/reportes/` quedan el Excel y el PDF.
5. Ctrl+C en la medición: imprime el pico de RAM de cada contenedor y el total.

## 11. Dejarlo en automático

En Airflow, activar (quitar la pausa) `vias_diario` y `limpieza_logs`; los otros dos ya quedaron activos en el paso 10. Desde ahí corre solo ([03-operacion.md](03-operacion.md)).
