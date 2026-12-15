"""«Contenedor ML» (diagrama de despliegue).

- pipeline_entrenamiento.py → MLflow Tracking (HTTP 5000)
- evaluacion.py             → selección del candidato y SHAP; Model Registry
- predictor.py              → carga desde Model Registry; escribe en zona Predicciones y
                              publica las tablas de los tableros (publicacion.py)
- generar_reportes.py       → lee Predicciones; escribe Excel/PDF en reportes/
- publicacion.py            → contrato de lo que se entrega y destinos (Lakehouse; Odoo)
- modelos/por_segmento.py   → configuración congelada: un método por segmento
"""
