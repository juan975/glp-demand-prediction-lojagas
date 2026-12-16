# Operación del sistema en Lojagas

Documentos para poner en marcha, operar y usar el sistema de predicción de demanda de GLP en el servidor de Lojagas. Cada uno está escrito para quien lo va a usar.

| Documento | Para quién | Cuándo se usa |
|---|---|---|
| [Requisitos del servidor](01-requisitos-servidor.md) | Área de TI de Lojagas | Antes de crear la máquina virtual |
| [Instalación](02-instalacion.md) | Administrador del sistema | Una vez, al desplegar |
| [Operación](03-operacion.md) | Administrador del sistema | Cada mes, cada semestre y cuando algo falla |
| [Respaldo y recuperación](04-respaldo.md) | Administrador del sistema y TI | Cada mes, y si se pierde el servidor |
| [Manual del tablero](05-manual-tablero.md) | Área de planificación | Cada mes, al consultar el pronóstico |
| [Ruta de pruebas](06-pruebas.md) | Administrador del sistema y equipo del proyecto | Al instalar, después de cada actualización y una vez al año |

El diseño detrás de estos procedimientos está en la [vista de despliegue](../arquitectura/03-vista-despliegue/README.md) y en los [ADR](../adr/README.md). El entorno de desarrollo, que no se usa en el servidor, está en [`docs/entorno.md`](../entorno.md).
