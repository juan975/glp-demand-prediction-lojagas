"""Contratos de datos (pandera). Evidencia medible de la dimensión "Calidad"
del instrumento de madurez y de los requisitos de calidad de ISO/IEC 5259.

Un contrato que falla detiene el DAG: es preferible no predecir a predecir con basura.
"""

from __future__ import annotations

import pandera.pandas as pa

ventas_raw = pa.DataFrameSchema(
    {
        "linea_id": pa.Column(int, unique=True),
        "factura_id": pa.Column(int),
        "fecha_factura": pa.Column("datetime64[ns]", nullable=False),
        "move_type": pa.Column(str, pa.Check.isin(["out_invoice", "out_refund"])),
        "state": pa.Column(str, pa.Check.eq("posted")),
        "canal_venta": pa.Column(
            str,
            pa.Check.isin(
                ["despacho", "planilla", "turno", "proyecto", "cotizacion", "sin_origen"]
            ),
        ),
        # Clave de mapa_segmentos.csv: sin ella no se puede asignar el segmento
        "categoria": pa.Column(str, nullable=True),
        "cantidad": pa.Column(float),
        "kg_glp": pa.Column(float, pa.Check.ge(0), nullable=True),
    },
    strict=False,  # Raw trae ~150 columnas; aquí solo se exigen las críticas
    coerce=True,
)

ventas_mensual_curated = pa.DataFrameSchema(
    {
        "mes": pa.Column("datetime64[ns]"),
        "segmento": pa.Column(str),
        "toneladas": pa.Column(float),
    },
    unique=["mes", "segmento"],
    strict=True,
    coerce=True,
)

actividad_dia_semana_curated = pa.DataFrameSchema(
    {
        "segmento": pa.Column(str),
        "dia_semana": pa.Column(int, pa.Check.in_range(0, 6)),  # 0 = lunes
        "peso": pa.Column(float, pa.Check.ge(0)),
        "desde": pa.Column("datetime64[ns]"),
        "hasta": pa.Column("datetime64[ns]"),
    },
    unique=["segmento", "dia_semana"],
    strict=True,
    coerce=True,
)

# Los rangos atrapan un error de unidades (Kelvin, metros) antes de que llegue al modelo
clima_mensual_curated = pa.DataFrameSchema(
    {
        "mes": pa.Column("datetime64[ns]"),
        "provincia": pa.Column(str),
        "temp_media_c": pa.Column(float, pa.Check.in_range(-10, 40)),
        "precip_mm": pa.Column(float, pa.Check.ge(0)),
        "humedad_rel_pct": pa.Column(float, pa.Check.in_range(0, 100.5)),
        "pixeles": pa.Column(int, pa.Check.gt(0)),
        "preliminar": pa.Column(bool),
        # Sin años de la normal 1991-2020 en Raw no hay anomalía
        "temp_anom_c": pa.Column(float, nullable=True),
        # Fracción frente a la normal: −1 es un mes sin lluvia
        "precip_anom_rel": pa.Column(float, pa.Check.ge(-1), nullable=True),
    },
    unique=["mes", "provincia"],
    strict=True,
    coerce=True,
)

# Rangos amplios: atrapan un error de lectura del PDF (coma por punto, kg por galón)
petroecuador_mensual_curated = pa.DataFrameSchema(
    {
        "mes": pa.Column("datetime64[ns]", unique=True),
        "glp_industrial_usd_kg": pa.Column(float, pa.Check.in_range(0.1, 5)),
        "diesel_premium_industrial_usd_gal": pa.Column(float, pa.Check.in_range(0.5, 20)),
        "ratio_glp_diesel_energia": pa.Column(float, pa.Check.gt(0)),
    },
    strict=True,
    coerce=True,
)

precios_mag_mensual_curated = pa.DataFrameSchema(
    {
        "mes": pa.Column("datetime64[ns]"),
        "provincia": pa.Column(str),
        "producto": pa.Column(str),
        "precio_usd": pa.Column(float, pa.Check.gt(0)),
    },
    unique=["mes", "provincia", "producto"],
    strict=True,
    coerce=True,
)

alertas_vias_curated = pa.DataFrameSchema(
    {
        "fecha": pa.Column("datetime64[ns]"),
        "corredor": pa.Column(str),
        "nivel": pa.Column(int, pa.Check.in_range(0, 3)),
        "nivel_texto": pa.Column(str, pa.Check.isin(["verde", "amarillo", "naranja", "rojo"])),
        "dias_en_nivel": pa.Column(int, pa.Check.ge(1)),
        "tramo": pa.Column(str, nullable=True),
        "estado": pa.Column(str, nullable=True),
        "observaciones": pa.Column(str, nullable=True),
    },
    unique=["fecha", "corredor"],
    strict=True,
    coerce=True,
)

vias_mensual_curated = pa.DataFrameSchema(
    {
        "mes": pa.Column("datetime64[ns]"),
        "corredor": pa.Column(str),
        "dias_con_foto": pa.Column(int, pa.Check.in_range(1, 31)),
        "dias_rojo": pa.Column(int, pa.Check.ge(0)),
        "dias_naranja": pa.Column(int, pa.Check.ge(0)),
        "dias_amarillo": pa.Column(int, pa.Check.ge(0)),
    },
    unique=["mes", "corredor"],
    strict=True,
    coerce=True,
)
