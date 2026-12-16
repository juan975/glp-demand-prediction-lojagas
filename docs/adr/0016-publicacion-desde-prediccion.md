# 0016 — Publicación de resultados desde la predicción

**Estado:** Aceptado (dic 2026). Reemplaza, en el ADR-0011, quién escribe las métricas del modelo vigente (`generar_reportes.py`) y la tercera consecuencia.

## Contexto
El ADR-0011 dejó a `generar_reportes.py` la tarea de escribir las métricas del modelo vigente en la zona Predicciones, para que la interfaz no tuviera que consultar MLflow.

El diagrama de despliegue de diciembre de 2026 dibuja otra cosa: en el Contenedor ML, Predicción es el único componente que consulta el Model Registry y escribe en Predicciones/; Reportes solo lee Predicciones/ y escribe en `reportes/`. Además, Lojagas podría armar sus tableros en Odoo, así que los mismos datos tienen que poder salir hacia más de un consumidor.

## Decisión
`predictor.py`, al terminar cada predicción, publica las tablas que leen los consumidores a través de `ml/publicacion.py`, que es el único punto de salida:

- `demanda_mensual`: pronóstico frente a lo vendido, por mes y segmento;
- `metricas_modelo_vigente`: el error del modelo en producción, por segmento y total;
- `importancia_variables`: cuánto pesa cada variable (SHAP).

`publicacion.py` define las tablas, sus columnas y la lista de destinos. Hoy hay uno, la zona Predicciones, que leen la interfaz y los reportes. Un tablero en Odoo sería un destino más, con una conexión saliente desde el servidor. `generar_reportes.py` solo lee esas tablas: no consulta MLflow ni la zona Feature.

## Alternativas descartadas
- **Mantener la escritura en `generar_reportes.py`.** Contradice el diagrama, y los reportes necesitarían MLflow y la zona Feature.
- **Una tarea `publicar` aparte en el DAG.** Agrega una tarea y un punto de falla entre la predicción y sus métricas, sin nada a cambio.

## Consecuencias
- La predicción y las métricas se escriben en la misma tarea: el tablero nunca muestra la predicción de un modelo con las métricas de otro.
- Los reportes se generan sin MLflow (lo comprueba `tests/unit/test_flujo_ml.py`).
- El aislamiento de la interfaz que decidió el ADR-0011 no cambia: sigue leyendo archivos de solo lectura.
- Cambiar qué se publica o a dónde toca un solo archivo, `publicacion.py`.
