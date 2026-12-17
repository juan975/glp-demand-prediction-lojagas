"""app.py — tablero de consulta de solo lectura (ADR-0011).

Backend y frontend en un mismo proceso: FastAPI resuelve el acceso a los resultados y
Jinja2 renderiza las vistas. No se separan en dos contenedores porque el servidor es
uno solo y la carga son unas pocas consultas al mes.

Se levanta con:
    uvicorn lojagas.interfaz.app:app --host 0.0.0.0 --port 8000

Lo que publica:
    GET /                  tablero: pronóstico por segmento, predicho frente a observado y
                           error del modelo vigente
    GET /reportes          listado de los Excel y PDF disponibles
    GET /reportes/{nombre} descarga de uno de esos archivos
    GET /salud             comprobación de vida, para el healthcheck del contenedor

Todo lo que entrega sale de dos rutas montadas en solo lectura: las tablas que publica
`ml/publicacion.py` en la zona Predicciones (el contrato de columnas está ahí) y el volumen
de reportes. Si una de las dos no está disponible, el tablero lo dice en pantalla en lugar
de fallar: para el área de planificación es más útil un aviso que una página en blanco.
"""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from lojagas.comun import lakehouse
from lojagas.comun.config import Config, cargar

# Los mismos nombres que `ml/publicacion.py`. No se importan de ahí porque esta imagen no
# instala el extra de ML; una prueba comprueba que coinciden.
TABLA_PREDICCIONES = "demanda_mensual"
TABLA_METRICAS = "metricas_modelo_vigente"
TABLA_IMPORTANCIA = "importancia_variables"
TABLA_SEGUIMIENTO = "seguimiento"
MESES_MINIMOS = 6  # criterio del modo de acompañamiento (ADR-0017), como en publicacion.py
EXTENSIONES_REPORTE = {".xlsx", ".pdf"}
TOTAL = "total"
# Los mismos nombres que usa el PDF (`ml/generar_reportes.py`)
NOMBRES_METODO = {
    "elastic_net_relativo": "elastic net (escala relativa)",
    "estacional_dias": "estacional ajustado por días de venta",
    "estacional_ingenuo": "estacional ingenuo",
}
PLANTILLAS = Path(__file__).parent / "plantillas"

app = FastAPI(title="Lojagas — tablero de predicción de demanda", docs_url=None, redoc_url=None)
plantillas = Jinja2Templates(directory=str(PLANTILLAS))


def numero(valor, decimales: int = 1) -> str:
    """Formato de Ecuador: punto de miles y coma decimal. Un valor vacío se muestra como —."""
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return "—"
    texto = f"{float(valor):,.{decimales}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


plantillas.env.filters["numero"] = numero


def _leer(cfg: Config, tabla: str) -> pd.DataFrame | None:
    if not lakehouse.existe(cfg.lakehouse, "predicciones", tabla):
        return None
    return lakehouse.leer(cfg.lakehouse, "predicciones", tabla)


def leer_predicciones(cfg: Config) -> pd.DataFrame | None:
    """Predicciones del período vigente y de los meses ya cerrados, por segmento, del más
    reciente al más antiguo. None si todavía no se publicó ninguna.

    Devuelve las columnas del contrato: periodo, segmento, cantidad_predicha y
    cantidad_observada, esta última nula mientras el mes no se haya cerrado, más el error
    del mes en % cuando ya se cerró.
    """
    df = _leer(cfg, TABLA_PREDICCIONES)
    if df is None:
        return None
    df = df.assign(periodo=pd.to_datetime(df["periodo"]))
    if "cantidad_metodo_actual" not in df.columns:
        # Publicada por una versión anterior al modo de acompañamiento (ADR-0017): hasta la
        # próxima predicción, el tablero la muestra vacía en vez de caerse
        df = df.assign(cantidad_metodo_actual=float("nan"))
    real = df["cantidad_observada"]
    return df.assign(
        error_pct=(df["cantidad_predicha"] - real) / real * 100,
        error_metodo_actual_pct=(df["cantidad_metodo_actual"] - real) / real * 100,
    ).sort_values(["periodo", "segmento"], ascending=[False, True], ignore_index=True)


def proximo_mes(predicciones: pd.DataFrame | None, metricas: dict | None) -> list[dict]:
    """El último mes pronosticado, por segmento y en total, con el error medio esperado
    (el WAPE de validación del modelo vigente) y el rango que resulta de aplicarlo."""
    if predicciones is None or predicciones.empty:
        return []
    ultimo = predicciones[predicciones["periodo"] == predicciones["periodo"].max()]
    filas = [
        {
            "segmento": f.segmento,
            "cantidad": f.cantidad_predicha,
            "metodo_actual": f.cantidad_metodo_actual,
            "metodo": NOMBRES_METODO.get(f.metodo, f.metodo),
        }
        for f in ultimo.itertuples()
    ]
    filas.append(
        {
            "segmento": TOTAL,
            "cantidad": ultimo["cantidad_predicha"].sum(),
            "metodo_actual": ultimo["cantidad_metodo_actual"].sum(),
            "metodo": "",
        }
    )
    wape = {m["segmento"]: m["wape"] for m in (metricas or {}).get("segmentos", [])}
    for fila in filas:
        error = wape.get(fila["segmento"])
        fila["error_pct"] = error
        if error is not None:
            fila["rango"] = (
                fila["cantidad"] * (1 - error / 100),
                fila["cantidad"] * (1 + error / 100),
            )
    return filas


def leer_seguimiento(cfg: Config) -> list[dict]:
    """El sistema frente al método actual en los meses cerrados que pronosticó, por segmento
    y el total al final (modo de acompañamiento, ADR-0017). Vacío hasta que cierre el primero."""
    df = _leer(cfg, TABLA_SEGUIMIENTO)
    return [] if df is None else df.to_dict("records")


def leer_metricas(cfg: Config) -> dict | None:
    """Resumen del modelo vigente que deja `predictor.py` en cada corrida mensual.

    Es la alternativa a consultar MLflow por HTTP: así este contenedor no necesita
    ninguna conexión de red hacia los demás (ADR-0011). Devuelve la versión, la fecha de
    entrenamiento, el período evaluado, las métricas de cada segmento (el total al final)
    y las variables con más peso.
    """
    df = _leer(cfg, TABLA_METRICAS)
    if df is None or df.empty:
        return None
    df = df.assign(orden=df["segmento"] == TOTAL).sort_values(["orden", "segmento"])
    importancia = _leer(cfg, TABLA_IMPORTANCIA)
    principales = (
        []
        if importancia is None
        else importancia[importancia["importancia_t"] > 0]
        .sort_values("importancia_t", ascending=False)
        .groupby("segmento")
        .head(5)
        .to_dict("records")
    )
    primera = df.iloc[0]
    return {
        "version_modelo": primera["version_modelo"],
        "fecha_entrenamiento": pd.Timestamp(primera["fecha_entrenamiento"]),
        "periodo_evaluado": primera["periodo_evaluado"],
        "segmentos": df.drop(columns="orden").to_dict("records"),
        "importancia": principales,
    }


def _tamano(bytes_: int) -> str:
    return f"{bytes_ / 1024:.0f} KB" if bytes_ < 1024**2 else f"{bytes_ / 1024**2:.1f} MB"


def listar_reportes(cfg: Config) -> list[dict]:
    """Archivos disponibles en el volumen de reportes, del más reciente al más antiguo."""
    if not cfg.reportes.is_dir():
        return []
    archivos = [
        p for p in cfg.reportes.iterdir() if p.is_file() and p.suffix in EXTENSIONES_REPORTE
    ]
    # Los nombres terminan en el mes pronosticado (pronostico_glp_2027-01.xlsx)
    return [
        {
            "nombre": p.name,
            "periodo": p.stem.rsplit("_", 1)[-1],
            "tamano": _tamano(p.stat().st_size),
        }
        for p in sorted(archivos, key=lambda p: (p.stem.rsplit("_", 1)[-1], p.suffix), reverse=True)
    ]


@app.get("/salud")
def salud() -> JSONResponse:
    cfg = cargar()
    return JSONResponse(
        {
            "estado": "vivo",
            "predicciones": lakehouse.ruta_tabla(
                cfg.lakehouse, "predicciones", TABLA_PREDICCIONES
            ).exists(),
            "reportes": cfg.reportes.exists(),
        }
    )


@app.get("/", response_class=HTMLResponse)
def tablero(request: Request) -> HTMLResponse:
    cfg = cargar()
    predicciones, metricas = leer_predicciones(cfg), leer_metricas(cfg)
    seguimiento = leer_seguimiento(cfg)
    return plantillas.TemplateResponse(
        request=request,
        name="tablero.html",
        context={
            "predicciones": predicciones,
            "metricas": metricas,
            "proximo": proximo_mes(predicciones, metricas),
            "seguimiento": seguimiento,
            "seguimiento_total": next((f for f in seguimiento if f["segmento"] == TOTAL), None),
            "meses_minimos": MESES_MINIMOS,
        },
    )


@app.get("/reportes", response_class=HTMLResponse)
def reportes(request: Request) -> HTMLResponse:
    cfg = cargar()
    return plantillas.TemplateResponse(
        request=request, name="reportes.html", context={"archivos": listar_reportes(cfg)}
    )


@app.get("/reportes/{nombre}")
def descargar_reporte(nombre: str) -> FileResponse:
    """Solo entrega un archivo que esté en el listado: el nombre se compara con lo que hay
    en la carpeta, nunca se arma una ruta con lo que llega en la URL."""
    cfg = cargar()
    disponibles = {a["nombre"] for a in listar_reportes(cfg)}
    if nombre not in disponibles:
        raise HTTPException(status_code=404, detail="Reporte no encontrado")
    return FileResponse(cfg.reportes / nombre, filename=nombre)
