# Requisitos del servidor

Para el área de TI de Lojagas. Es lo que la máquina virtual tiene que tener **antes** de instalar el sistema. La instalación del sistema la hace el administrador ([02-instalacion.md](02-instalacion.md)).

## Máquina virtual

| | Requisito | Por qué |
|---|---|---|
| Sistema operativo | **Ubuntu Server 24.04 LTS**, 64 bits, **sin entorno gráfico** | Todo se opera por SSH; un escritorio gasta memoria y facilita instalar Docker Desktop, que no sirve aquí (ADR-0001) |
| Memoria | 32 GB asignados | La plataforma usa unos 4 GB en reposo; el resto cubre los picos de la corrida mensual con holgura |
| Procesador | 4 vCPU o más | La carga es mensual y liviana |
| Disco | 3 TB asignados, **cifrado** (LUKS al instalar o cifrado del hipervisor) | El sistema ocupa menos de 20 GB; el resto sirve para respaldos. El disco guarda datos personales de clientes (LOPDP) |
| Red | IP fija en la red interna | El tablero se publica en esa IP |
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

Además, la salida necesaria para instalar paquetes de Ubuntu y de Docker y para clonar el repositorio desde GitHub.

**Entradas** (hacia el servidor):

| Puerto | Desde | Para qué |
|---|---|---|
| 22 (SSH) | Solo el equipo del administrador | Administración |
| 8000 (HTTP) | Solo la subred del área de planificación | Tablero de consulta |

El router perimetral **no** reenvía ninguno de los dos desde internet.

**Importante sobre el puerto 8000.** Docker publica sus puertos con sus propias reglas de iptables y **salta las reglas de `ufw`**. La restricción del puerto 8000 a la subred de planificación tiene que ir en la cadena `DOCKER-USER` (lo hace el administrador, [02-instalacion.md](02-instalacion.md), paso 7). Una regla de `ufw` sola no alcanza.

## Lo que hay que confirmar con el administrador

1. La IP fija de la VM y la subred del área de planificación.
2. Que la subred `172.30.0.0/24` no se usa en la red de Lojagas. El sistema la usa internamente; si choca, hay que cambiarla antes de instalar (ADR-0015).
3. Quién guarda la sal de seudonimización y las contraseñas del sistema (un gestor de contraseñas de Lojagas).
4. Dónde van los respaldos: otro disco u otro equipo, no el mismo disco de la VM ([04-respaldo.md](04-respaldo.md)).
