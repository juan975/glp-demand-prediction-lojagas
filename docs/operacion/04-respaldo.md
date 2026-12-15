# Respaldo y recuperación

Para el administrador del sistema y el área de TI. El objetivo: si se pierde la VM, volver a tener el sistema funcionando con su historia, sus modelos y sus pronósticos.

## Qué se respalda

| Qué | Dónde está | Cómo | Si se pierde |
|---|---|---|---|
| Lakehouse, modelos y reportes | `/srv/lojagas/lakehouse`, `mlruns`, `reportes` | Copia de las carpetas | Raw se puede volver a bajar de Odoo; los pronósticos pasados y los modelos entrenados, **no** |
| Bases de Airflow y de MLflow | Contenedor `postgres` | `pg_dump` de cada base | Se pierde el registro de corridas y de versiones de modelos |
| Secretos | `.env` | Gestor de contraseñas de Lojagas (se guarda al instalar y en cada cambio) | **Sin la sal no se pueden comparar los seudónimos nuevos con los viejos; sin la clave Fernet, Airflow no lee sus conexiones** |
| Código | GitHub | Nada: el repositorio es la copia | — |

`pg_data/` no se copia como carpeta con la base encendida: la copia puede quedar inconsistente. Para eso es el `pg_dump`.

Los logs de Airflow (`airflow_logs`) no se respaldan: son registros de ejecución y se borran solos a los 90 días.

## Cuándo

- **Cada mes,** el día 3, después de la corrida del día 2.
- **Cada semestre,** después de promover un modelo nuevo.
- **Antes de actualizar** el sistema.

Se guardan los 12 últimos respaldos mensuales. Ocupan poco: el Lakehouse crece unos 11 MB de ventas por mes.

## Cómo

En el servidor, con la plataforma encendida:

```bash
cd ~/glp-demand-prediction-lojagas
DESTINO=<carpeta de respaldo en OTRO disco o equipo>/$(date +%F)
mkdir -p "$DESTINO"
for base in db_airflow db_mlflow; do
  docker compose exec -T postgres sh -c "pg_dump -U \"\$POSTGRES_USER\" -Fc $base" > "$DESTINO/$base.dump"
done
tar -C /srv/lojagas -czf "$DESTINO/datos.tar.gz" lakehouse mlruns reportes
ls -lh "$DESTINO"
```

El respaldo tiene datos de clientes (Raw): va a un destino cifrado y con acceso restringido, igual que el servidor. Un respaldo en el mismo disco de la VM no protege de una falla del disco. Si TI hace snapshots de la VM, son un complemento, no un reemplazo: un snapshot con la base encendida tampoco garantiza consistencia.

## Recuperación

En una VM nueva que cumpla los [requisitos](01-requisitos-servidor.md):

1. Instalar hasta el paso 5 de [02-instalacion.md](02-instalacion.md), con el `.env` recuperado del gestor de contraseñas (la misma sal, la misma clave Fernet y las mismas contraseñas de las bases).
2. Restaurar los archivos: `tar -C /srv/lojagas -xzf <respaldo>/datos.tar.gz`.
3. Levantar solo la base, que se crea vacía con sus usuarios: `docker compose up -d postgres`.
4. Restaurar las dos bases:
   ```bash
   for base in db_airflow db_mlflow; do
     docker compose exec -T postgres sh -c "pg_restore -U \"\$POSTGRES_USER\" -d $base --clean --if-exists --no-owner --role=${base#db_}" < <respaldo>/$base.dump
   done
   ```
5. `docker compose up -d` y seguir desde el paso 7 de la instalación (cortafuegos y comprobaciones). La carga del histórico y la primera corrida **no** se repiten: los datos y el modelo en producción ya están.

## Probar el respaldo

Una vez, antes de la entrega, y después una vez al año: restaurar el último respaldo en una VM de prueba y comprobar que el tablero muestra los mismos pronósticos y que MLflow tiene la versión en producción. Un respaldo que nunca se restauró no está comprobado.
