"""generar_reportes.py — zona Predicciones → reportes/.

Último paso del flujo mensual. Produce **los reportes** en Excel y PDF, que se depositan en
`reportes/`. Contenido mínimo (sección 3.5 del TIC): predicción por segmento, error
esperado, importancia de variables y versión del modelo. Los filtros por segmento y por
período se resuelven como hojas y autofiltros del Excel.

Solo lee la zona Predicciones: las tablas que `predictor.py` publica al predecir
(`publicacion.py`, donde está el contrato). No consulta MLflow ni la zona Feature, como en el
diagrama de despliegue. Los reportes y los tableros salen de las mismas tablas, así que
muestran las mismas cifras. Lo que sale de aquí lo consume el área de planificación, así que
**todo va agregado por segmento y por mes**. Nada a nivel de cliente: el tablero no exige
autenticación y esa decisión (ADR-0012) solo se sostiene mientras esta condición se cumpla.

Vive en el contenedor de ML aun cuando no usa el modelo. El porqué, y el costo que eso
tiene, están en `docs/arquitectura/03-vista-despliegue/README.md`.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.ml import publicacion
from lojagas.ml.predictor import mes_objetivo

TOTAL = "total"
NOMBRES_METODO = {
    "elastic_net_relativo": "elastic net (escala relativa)",
    "estacional_dias": "estacional ajustado por días de venta",
    "estacional_ingenuo": "estacional ingenuo",
}


def tabla_pronostico(
    demanda: pd.DataFrame, metricas: pd.DataFrame, objetivo: pd.Timestamp
) -> pd.DataFrame:
    """El mes pronosticado por segmento y el total, con el error medio esperado (el WAPE del
    walk-forward), el rango que resulta de aplicarlo y lo que pronostica el método actual."""
    mes = demanda[pd.to_datetime(demanda["periodo"]) == objetivo]
    if mes.empty:
        raise ValueError(f"No hay pronóstico publicado para {objetivo:%Y-%m}")
    tabla = mes[["segmento", "cantidad_predicha", "cantidad_metodo_actual", "metodo"]].copy()
    tabla.loc[len(tabla)] = [
        TOTAL,
        tabla["cantidad_predicha"].sum(),
        tabla["cantidad_metodo_actual"].sum(),
        "suma de los segmentos",
    ]
    wape = metricas.set_index("segmento")["wape"]
    tabla["error_medio_esperado_pct"] = tabla["segmento"].map(wape)
    margen = tabla["cantidad_predicha"] * tabla["error_medio_esperado_pct"] / 100
    tabla["rango_bajo"] = tabla["cantidad_predicha"] - margen
    tabla["rango_alto"] = tabla["cantidad_predicha"] + margen
    tabla["metodo"] = tabla["metodo"].replace(NOMBRES_METODO)
    return tabla.reset_index(drop=True)


def historico(demanda: pd.DataFrame) -> pd.DataFrame:
    """Pronóstico del sistema y del método actual frente a lo vendido, con el error de cada
    uno en los meses ya cerrados (%)."""
    real = demanda["cantidad_observada"]
    return demanda.assign(
        error_pct=(demanda["cantidad_predicha"] - real) / real * 100,
        error_metodo_actual_pct=(demanda["cantidad_metodo_actual"] - real) / real * 100,
    )


def escribir_excel(
    ruta: Path,
    pronostico: pd.DataFrame,
    demanda: pd.DataFrame,
    metricas: pd.DataFrame,
    importancia: pd.DataFrame,
    seguimiento: pd.DataFrame,
) -> Path:
    hojas = {
        "Pronostico": pronostico,
        "Historico": historico(demanda),
        "Seguimiento": seguimiento,
        "Metricas": metricas,
        "Importancia": importancia,
    }
    with pd.ExcelWriter(ruta, engine="openpyxl") as escritor:
        for nombre, tabla in hojas.items():
            tabla.to_excel(escritor, sheet_name=nombre, index=False)
            hoja = escritor.sheets[nombre]
            hoja.auto_filter.ref = hoja.dimensions
            hoja.freeze_panes = "A2"
            for columna in hoja.columns:
                ancho = max(len(str(celda.value or "")) for celda in columna)
                hoja.column_dimensions[columna[0].column_letter].width = min(ancho + 2, 45)
    return ruta


def _numero(valor: float, decimales: int = 1) -> str:
    """Formato de Ecuador: punto de miles y coma decimal."""
    if pd.isna(valor):
        return "-"
    texto = f"{valor:,.{decimales}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def escribir_pdf(
    ruta: Path,
    pronostico: pd.DataFrame,
    metricas: pd.DataFrame,
    importancia: pd.DataFrame,
    objetivo: pd.Timestamp,
) -> Path:
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    vigente = metricas.iloc[0]
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(
        0,
        10,
        f"Pronóstico de demanda de GLP · {objetivo:%m/%Y}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_font("Helvetica", size=9)
    pdf.multi_cell(
        0,
        5,
        f"C.E.M. Lojagas · toneladas por segmento · modelo versión {vigente['version_modelo']}, "
        f"entrenado el {pd.Timestamp(vigente['fecha_entrenamiento']):%d/%m/%Y}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)

    pdf.set_font("Helvetica", size=10)
    with pdf.table(
        col_widths=(28, 22, 24, 36, 26, 54),
        text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT", "RIGHT", "LEFT"),
    ) as tabla:
        tabla.row(
            ["Segmento", "Toneladas", "Error medio", "Rango esperado", "Método actual", "Método"]
        )
        for _, fila in pronostico.iterrows():
            tabla.row(
                [
                    str(fila["segmento"]),
                    _numero(fila["cantidad_predicha"]),
                    f"± {_numero(fila['error_medio_esperado_pct'])} %",
                    f"{_numero(fila['rango_bajo'], 0)} a {_numero(fila['rango_alto'], 0)}",
                    _numero(fila["cantidad_metodo_actual"]),
                    str(fila["metodo"]),
                ]
            )
    pdf.ln(3)
    pdf.set_font("Helvetica", size=8)
    pdf.multi_cell(
        0,
        4,
        "Error medio: WAPE del modelo en la validación walk-forward "
        f"({vigente['periodo_evaluado']}), cada mes pronosticado con dos meses de anticipación. "
        "El rango aplica ese error a la cifra pronosticada; no es un intervalo de confianza. "
        "Método actual: lo vendido el mismo mes del año anterior.",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    if not importancia.empty:
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, "Variables con más peso", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", size=10)
        principales = importancia[importancia["importancia_t"] > 0].groupby("segmento").head(5)
        with pdf.table(col_widths=(30, 70, 30), text_align=("LEFT", "LEFT", "RIGHT")) as tabla:
            tabla.row(["Segmento", "Variable", "Peso medio (t)"])
            for _, fila in principales.iterrows():
                tabla.row(
                    [str(fila["segmento"]), str(fila["variable"]), _numero(fila["importancia_t"])]
                )
        pdf.set_font("Helvetica", size=8)
        pdf.multi_cell(
            0,
            4,
            "Peso medio: cuántas toneladas mueve en promedio cada variable la predicción (SHAP, "
            "últimos 12 meses). Los segmentos con método estacional no usan variables.",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    pdf.output(str(ruta))
    return ruta


def ejecutar(cfg: Config, periodo: str) -> dict:
    """Genera el Excel y el PDF del mes que se predijo en la corrida de `periodo`."""
    demanda, metricas, importancia, seguimiento = (
        lakehouse.leer(cfg.lakehouse, "predicciones", tabla)
        for tabla in (
            publicacion.TABLA_DEMANDA,
            publicacion.TABLA_METRICAS,
            publicacion.TABLA_IMPORTANCIA,
            publicacion.TABLA_SEGUIMIENTO,
        )
    )
    objetivo = mes_objetivo(periodo, cfg.horizonte_meses)
    pronostico = tabla_pronostico(demanda, metricas, objetivo)
    cfg.reportes.mkdir(parents=True, exist_ok=True)
    base = cfg.reportes / f"pronostico_glp_{objetivo:%Y-%m}"
    rutas = [
        escribir_excel(
            base.with_suffix(".xlsx"), pronostico, demanda, metricas, importancia, seguimiento
        ),
        escribir_pdf(base.with_suffix(".pdf"), pronostico, metricas, importancia, objetivo),
    ]
    return {"reportes": [str(r) for r in rutas]}
