# 0001 — Despliegue on-premise

**Estado:** Aceptado (oct 2026). Actualizado el 14 dic 2026: recursos asignados al proyecto y sistema operativo.

## Contexto
El dataset transaccional contiene PII: cédulas, RUC, nombres, coordenadas y números de cheque. La LOPDP (arts. 55-59) y la Res. SPDP-SPD-2026-0004-R regulan la transferencia internacional de datos personales. La carga es batch y de baja frecuencia (mensual y semestral), y el stack es open source y de un solo nodo.

## Decisión
Todo el procesamiento ocurre en un servidor on-premise que provee Lojagas, dentro de una máquina virtual dedicada. El servidor también aloja otros sistemas de la empresa, así que el proyecto no dispone de todo el equipo, solo de lo que se le asigna:

| Recurso | Servidor (total) | Asignado al proyecto (VM) |
|---|---|---|
| RAM | 256 GB | 32 GB |
| CPU | 64 núcleos | por confirmar con Lojagas |
| Disco | — | 3 TB |
| GPU | No | No |
| Sistema operativo | — | Ubuntu Server 24.04 LTS, sin entorno gráfico |

Lojagas prepara la VM. El proyecto instala Docker Engine desde el repositorio oficial de Docker, no Docker Desktop.

## Alternativas descartadas
- **Nube pública:** implica transferencia internacional de PII y un costo recurrente injustificado para una carga mensual.

## Consecuencias
- La conformidad legal del hosting de Odoo (que está en la nube) es un asunto previo y queda fuera del alcance del TIC. La responsabilidad del TIC empieza en el punto de extracción.
- Sin GPU, la LSTM se entrena en CPU. Con aproximadamente 46 puntos por serie no es una limitación real.
- Lo asignado sobra. Con la plataforma en reposo, los contenedores usan unos 3,7 GB de RAM (medido en desarrollo el 14 dic 2026; MLflow ocupa 2,5 GB) y las imágenes, unos 10 GB de disco. Los datos crecen unos 11 MB al mes.
- Sin entorno gráfico. La operación se hace por SSH y el tablero se abre desde los equipos de planificación, así que un escritorio no simplifica nada. En cambio, gasta RAM, suma paquetes que parchear y facilita instalar Docker Desktop, que corre en su propia VM y rompe el túnel a las IP fijas (ADR-0015), el socket que usa el proxy (ADR-0002) y la publicación del tablero en la IP interna (ADR-0012).
- Lojagas opera el servidor y la VM: copias de respaldo de `${LOJAGAS_DATA_ROOT}`, snapshots, parches del sistema operativo y acceso SSH.
