# Requisitos del servidor

Para el área de TI de Lojagas. Es lo que la máquina virtual tiene que tener **antes** de instalar el sistema. La instalación del sistema la hace el administrador ([02-instalacion.md](02-instalacion.md)).

## Máquina virtual

| | Requisito | Por qué |
|---|---|---|
| Sistema operativo | **Ubuntu Server 24.04 LTS**, 64 bits, **sin entorno gráfico** | Todo se opera por SSH; un escritorio gasta memoria y facilita instalar Docker Desktop, que no sirve aquí (ADR-0001) |
| Memoria | 32 GB asignados | Pico medido en la VM de Lojagas durante la primera corrida completa (18 dic 2026): 5,4 GiB, con MLflow como el contenedor más grande (2,5 GiB). Sobra memoria para los picos y para crecer |
| Procesador | 4 vCPU o más | La carga es mensual y liviana |
| Disco | 3 TB asignados, **cifrado** (LUKS al instalar o cifrado del hipervisor) | El sistema ocupa menos de 20 GB; el resto sirve para respaldos. El disco guarda datos personales de clientes (LOPDP) |
| Red | IP fija en la red interna | Es la IP a la que se entra por SSH; el tablero, Airflow y MLflow se abren por túnel (ADR-0018) |
| Acceso | OpenSSH activo; un usuario para el administrador con permiso de `sudo` | Toda la administración es por SSH |
| Energía | Sin suspensión ni hibernación | Las corridas son automáticas, de madrugada |

**Docker no lo instala TI.** Lo instala el administrador desde el repositorio oficial de Docker (Docker Engine). No se instala Docker Desktop.

## Red y cortafuegos

**Salidas** (desde el servidor hacia internet, HTTPS, puerto 443). Son las únicas que el sistema necesita:

| Destino | Para qué |
|---|---|
| `lojagasv17.odoo.com` | API de datasets de ventas de Odoo |
| `cds.climate.copernicus.eu` | Datos de clima ERA5-Land |
| `ecu911.gob.ec` | Estado de las vías |
| `www.eppetroecuador.ec` | Precios de terminal de Petroecuador |

Además, para instalar y para cada actualización del sistema (`make build`):

| Destino | Para qué |
|---|---|
| `archive.ubuntu.com`, `security.ubuntu.com`, `download.docker.com` | Paquetes de Ubuntu y Docker Engine |
| `github.com` | Clonar y actualizar el repositorio |
| `ghcr.io`, `pkg-containers.githubusercontent.com` | Imagen de `uv`, que usan los Dockerfiles |
| `registry-1.docker.io`, `auth.docker.io`, `production.cloudflare.docker.com` | Imágenes base de Python, PostgreSQL y el proxy |
| `pypi.org`, `files.pythonhosted.org`, `astral.sh` | Librerías de Python y el instalador de `uv` |

Si se filtra por IP en vez de por nombre, GitHub usa varias direcciones (`140.82.112.0/20`): en la instalación, `make build` falló una vez con *no route to host* hacia una de ellas y pasó al reintentar.

**Entradas** (hacia el servidor):

| Puerto | Desde | Para qué |
|---|---|---|
| 22 (SSH) | Solo los equipos de quienes administran o consultan el sistema | Administración y túnel a Airflow, MLflow y el tablero |

Es la única entrada: el sistema no publica ningún otro puerto (ADR-0018). El router perimetral **no** reenvía el 22 desde internet.

## Lo que hay que confirmar con el administrador

1. La IP fija de la VM y la red desde la que se administra.
2. Que las subredes `172.30.0.0/24` y `172.31.0.0/24` no se usan en la red de Lojagas (ni en una VPN desde la que se entre por SSH). El sistema las usa internamente; si chocan, hay que cambiarlas antes de instalar (ADR-0015, ADR-0018).
3. Quién guarda la sal de seudonimización y las contraseñas del sistema (un gestor de contraseñas de Lojagas).
4. Dónde van los respaldos: otro disco u otro equipo, no el mismo disco de la VM ([04-respaldo.md](04-respaldo.md)).
