# 0011 — Interfaz de consulta en un único contenedor, desacoplada por archivos

**Estado:** Aceptado (nov 2026). Actualizado el 14 dic 2026: las métricas las escribe `predictor.py`, no `generar_reportes.py` (diagrama de despliegue nuevo).

## Contexto
La interfaz de consulta de resultados estuvo planteada desde el inicio del proyecto y se retomó tras la revisión del diseño arquitectónico v3. Lojagas pidió además contener el consumo de recursos del servidor on-premise, que ya corre Airflow, PostgreSQL, MLflow y tres contenedores efímeros.

## Decisión
La interfaz es **un solo contenedor persistente** que sirve el backend y el frontend juntos. No se separa en API y cliente.

Ese contenedor **no se comunica con ningún otro contenedor**. Lee únicamente dos rutas del host, montadas en solo lectura:

- `lakehouse/predicciones/` — las predicciones del período vigente y los meses ya cerrados.
- `reportes/` — los archivos Excel y PDF que genera el pipeline.

Las métricas del modelo vigente (WAPE, comparación contra el estacional ingenuo, fecha del último entrenamiento) no se consultan a MLflow por HTTP: `predictor.py` las escribe como una tabla más dentro de `lakehouse/predicciones/` en cada ejecución mensual, junto con la predicción (`publicacion.py`, que define las tablas y sus columnas). En el diagrama de despliegue, Predicción es el único componente que consulta el Model Registry y escribe en Predicciones/; Reportes y la interfaz solo leen.

## Alternativas descartadas
**Backend y frontend separados.** Son dos contenedores persistentes en vez de uno y obligan a justificar una frontera que ninguna carga de este sistema necesita: la interfaz atiende a un puñado de personas de Planificación una vez al mes.

**Consultar MLflow por HTTP desde la interfaz.** Obligaría a poner la interfaz en la misma red que MLflow y a cargar el cliente de MLflow en la imagen. Como el sistema es por lotes mensuales, las métricas vivas no aportan nada frente a las métricas de la última corrida, y a cambio se gana aislamiento total.

## Consecuencias
- La interfaz no tiene ruta hacia PostgreSQL, MLflow ni `docker.sock`. El aislamiento no depende de configurar bien una red: depende de que el contenedor no tenga a dónde ir.
- Lo que muestra la interfaz corresponde a la última ejecución del pipeline, no al estado instantáneo de MLflow. Para una predicción mensual esto es lo correcto, pero hay que decirlo en la documentación para que no se lea como un retraso.
- `predictor.py` pasa a tener una responsabilidad más: publicar el resumen de métricas y la importancia de las variables junto con la predicción. Así el tablero nunca muestra la predicción de un modelo con las métricas de otro. Entra en el contrato de `publicacion.py` y en sus pruebas.
- El mismo contrato sirve para otro consumidor, como un tablero en Odoo: `publicacion.py` tiene una lista de destinos, y Odoo sería uno más, con una conexión saliente desde el servidor.
- La imagen no necesita cliente de base de datos ni de MLflow, solo la librería de lectura de Delta y el framework web.
