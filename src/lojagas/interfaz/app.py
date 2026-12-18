"""app.py — tablero de consulta de solo lectura (ADR-0011).

Backend y frontend en un mismo proceso: FastAPI resuelve el acceso a los resultados y
Jinja2 renderiza las vistas. No se separan en dos contenedores porque el servidor es
uno solo y la carga son unas pocas consultas al mes.

Se levanta con:
    uvicorn lojagas.interfaz.app:app --host 0.0.0.0 --port 8000

Lo que publica:
    GET /                  tablero: pronóstico por segmento, historia de ventas con lo que
                           pronosticaron el sistema y el método manual, seguimiento y error
                           del modelo vigente
    GET /reportes          listado de los Excel y PDF disponibles
    GET /reportes/{nombre} descarga de uno de esos archivos
    GET /estaticos/...     hoja de estilos y el script de la gráfica (sin CDN: el tablero no
                           depende de nada fuera del servidor)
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
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from lojagas.comun import lakehouse
from lojagas.comun.config import Config, cargar

# Los mismos nombres que `ml/publicacion.py`. No se importan de ahí porque esta imagen no
# instala el extra de ML; una prueba comprueba que coinciden.
TABLA_PREDICCIONES = "demanda_mensual"
TABLA_METRICAS = "metricas_modelo_vigente"
TABLA_IMPORTANCIA = "importancia_variables"
TABLA_SEGUIMIENTO = "seguimiento"
TABLA_VENTAS = "ventas_mensuales"
TABLA_VALIDACION = "validacion_mensual"
# Criterios del modo de acompañamiento (ADR-0017), los mismos de publicacion.py
MESES_MINIMOS = 6
SESGO_MAXIMO_PCT = 2.0
PEOR_MES_MAXIMO_PCT = 5.0
EXTENSIONES_REPORTE = {".xlsx", ".pdf"}
TOTAL = "total"
# Los mismos nombres que usa el PDF (`ml/generar_reportes.py`)
NOMBRES_METODO = {
    "elastic_net_relativo": "elastic net (escala relativa)",
    "estacional_dias": "estacional ajustado por días de venta",
    "estacional_ingenuo": "estacional ingenuo",
}
NOMBRES_SEGMENTO = {
    "domestico": "Doméstico",
    "industrial": "Industrial",
    "agroindustrial": "Agroindustrial",
    TOTAL: "Total",
}
MESES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]
MESES_SPARKLINE = 24
PLANTILLAS = Path(__file__).parent / "plantillas"
ESTATICOS = Path(__file__).parent / "estaticos"

app = FastAPI(title="Lojagas — tablero de predicción de demanda", docs_url=None, redoc_url=None)
app.mount("/estaticos", StaticFiles(directory=str(ESTATICOS)), name="estaticos")
plantillas = Jinja2Templates(directory=str(PLANTILLAS))


def numero(valor, decimales: int = 1) -> str:
    """Formato de Ecuador: punto de miles y coma decimal. Un valor vacío se muestra como —."""
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return "—"
    texto = f"{float(valor):,.{decimales}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def mes_largo(fecha) -> str:
    """enero 2027"""
    fecha = pd.Timestamp(fecha)
    return f"{MESES[fecha.month - 1]} {fecha.year}"


def variacion(actual, anterior) -> float | None:
    """Cambio de `anterior` a `actual`, en %. None si falta alguno de los dos."""
    if actual is None or anterior is None or pd.isna(actual) or pd.isna(anterior) or not anterior:
        return None
    return (actual - anterior) / anterior * 100


def chispa(valores: list, ancho: int = 240, alto: int = 44) -> dict:
    """Trazos SVG de una minigráfica (línea y área bajo ella) en una caja de `ancho` × `alto`.
    La escala es propia de cada serie: muestra la forma, no compara segmentos entre sí."""
    puntos = [(i, v) for i, v in enumerate(valores) if v is not None]
    if len(puntos) < 2:
        return {"linea": "", "area": "", "caja": f"0 0 {ancho} {alto}"}
    bajo, alto_ = min(v for _, v in puntos), max(v for _, v in puntos)
    rango = (alto_ - bajo) or 1
    n = len(valores) - 1
    xy = [(i / n * ancho, 2 + (1 - (v - bajo) / rango) * (alto - 4)) for i, v in puntos]
    linea = "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    area = f"{linea}L{xy[-1][0]:.1f},{alto}L{xy[0][0]:.1f},{alto}Z"
    return {"linea": linea, "area": area, "caja": f"0 0 {ancho} {alto}"}


plantillas.env.filters["numero"] = numero
plantillas.env.filters["chispa"] = chispa
plantillas.env.filters["mes_largo"] = mes_largo
plantillas.env.filters["segmento"] = lambda s: NOMBRES_SEGMENTO.get(s, s)
plantillas.env.globals["variacion"] = variacion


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
    ultimo = ultimo.sort_values("segmento", key=lambda s: s.map(list(NOMBRES_SEGMENTO).index))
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
    """El sistema frente al método manual en los meses cerrados que pronosticó, por segmento
    y el total al final (modo de acompañamiento, ADR-0017). Vacío hasta que cierre el primero."""
    df = _leer(cfg, TABLA_SEGUIMIENTO)
    return [] if df is None else df.to_dict("records")


def leer_ventas(cfg: Config) -> pd.DataFrame | None:
    """Lo vendido en cada mes cerrado, por segmento. None si la última publicación es de una
    versión que todavía no la incluía."""
    df = _leer(cfg, TABLA_VENTAS)
    return None if df is None else df.assign(periodo=pd.to_datetime(df["periodo"]))


def leer_validacion(cfg: Config) -> pd.DataFrame | None:
    """Los meses de prueba del walk-forward del modelo vigente: lo que pronosticaron el
    sistema y el método manual, y lo vendido."""
    df = _leer(cfg, TABLA_VALIDACION)
    return None if df is None else df.assign(periodo=pd.to_datetime(df["periodo"]))


def _por_mes(
    ventas: pd.DataFrame | None,
    validacion: pd.DataFrame | None,
    predicciones: pd.DataFrame | None,
) -> pd.DataFrame:
    """Una fila por mes y segmento, más el total: vendido, sistema y método manual.

    Los pronósticos publicados en producción mandan sobre los de la validación cuando un mes
    está en los dos. El total de un mes solo existe si están todos los segmentos: sumar dos de
    tres daría un total que parece una caída.
    """
    claves = ["periodo", "segmento"]
    columnas = ["vendido", "sistema", "actual"]
    partes = []
    if predicciones is not None:
        partes.append(
            predicciones.set_index(claves).rename(
                columns={
                    "cantidad_observada": "vendido",
                    "cantidad_predicha": "sistema",
                    "cantidad_metodo_actual": "actual",
                }
            )
        )
    if ventas is not None:
        partes.append(ventas.set_index(claves).rename(columns={"cantidad_vendida": "vendido"}))
    if validacion is not None:
        partes.append(
            validacion.set_index(claves).rename(
                columns={
                    "cantidad_observada": "vendido",
                    "cantidad_sistema": "sistema",
                    "cantidad_metodo_actual": "actual",
                }
            )
        )
    if not partes:
        return pd.DataFrame(columns=[*claves, *columnas])
    df = partes[0].reindex(columns=columnas)
    for parte in partes[1:]:
        df = df.combine_first(parte.reindex(columns=columnas))
    df = df.astype(float).reset_index()
    n = df["segmento"].nunique()
    total = df.groupby("periodo", as_index=False)[columnas].sum(min_count=n)
    return pd.concat([df, total.assign(segmento=TOTAL)], ignore_index=True)


def _redondear(valor) -> float | None:
    return None if valor is None or pd.isna(valor) else round(float(valor), 1)


def series(por_mes: pd.DataFrame, proximo: list[dict]) -> list[dict]:
    """Lo que dibuja la gráfica, por segmento y el total primero: cada mes con lo vendido y lo
    que pronosticaron el sistema y el método manual, y el rango del último pronóstico."""
    rangos = {f["segmento"]: f.get("rango") for f in proximo}
    salida = []
    for segmento, nombre in sorted(NOMBRES_SEGMENTO.items(), key=lambda s: s[0] != TOTAL):
        g = por_mes[por_mes["segmento"] == segmento].set_index("periodo").sort_index()
        if g.empty:
            continue
        # Todos los meses, también los que no tienen nada (el que va entre el último cerrado y
        # el pronosticado): el eje x es el tiempo, no la lista de filas
        g = g.reindex(pd.date_range(g.index.min(), g.index.max(), freq="MS")).rename_axis("periodo")
        g = g.reset_index()
        rango = rangos.get(segmento)
        salida.append(
            {
                "clave": segmento,
                "nombre": nombre,
                "puntos": [
                    {
                        "mes": f"{f.periodo:%Y-%m}",
                        "vendido": _redondear(f.vendido),
                        "sistema": _redondear(f.sistema),
                        "actual": _redondear(f.actual),
                    }
                    for f in g.itertuples()
                ],
                "rango": [_redondear(r) for r in rango] if rango else None,
            }
        )
    return salida


def resumen_ventas(por_mes: pd.DataFrame) -> dict | None:
    """Indicadores de la historia de ventas: el último mes cerrado y los últimos 12 meses,
    frente al año anterior, y la participación de cada segmento."""
    vendido = por_mes.dropna(subset=["vendido"])
    total = vendido[vendido["segmento"] == TOTAL].set_index("periodo")["vendido"].sort_index()
    if total.empty:
        return None
    ultimo = total.index.max()
    hace_un_ano = ultimo - pd.DateOffset(months=12)
    doce = total[total.index > hace_un_ano]
    previos = total[
        (total.index <= hace_un_ano) & (total.index > hace_un_ano - pd.DateOffset(months=12))
    ]
    segmentos = []
    for segmento, g in vendido[vendido["segmento"] != TOTAL].groupby("segmento"):
        g = g.set_index("periodo")["vendido"].sort_index()
        recientes = g[g.index > hace_un_ano]
        anteriores = g[
            (g.index <= hace_un_ano) & (g.index > hace_un_ano - pd.DateOffset(months=12))
        ]
        segmentos.append(
            {
                "segmento": segmento,
                "doce_meses": recientes.sum(),
                "participacion": recientes.sum() / doce.sum() * 100,
                "variacion": variacion(recientes.sum(), anteriores.sum())
                if len(anteriores) == 12
                else None,
                "sparkline": [_redondear(v) for v in g.tail(MESES_SPARKLINE)],
            }
        )
    segmentos.sort(key=lambda s: list(NOMBRES_SEGMENTO).index(s["segmento"]))
    return {
        "ultimo_mes": ultimo,
        "ultimo_vendido": total[ultimo],
        "ultimo_variacion": variacion(total[ultimo], total.get(hace_un_ano)),
        "doce_meses": doce.sum(),
        "doce_variacion": variacion(doce.sum(), previos.sum()) if len(previos) == 12 else None,
        "meses_historia": len(total),
        "desde": total.index.min(),
        "segmentos": segmentos,
    }


def error_validacion(validacion: pd.DataFrame | None) -> dict:
    """WAPE del sistema y del método manual en los meses de validación, por segmento y en total
    (la suma de los segmentos de cada mes), como en `ml/pipeline_entrenamiento.resumir`."""
    if validacion is None or validacion.empty:
        return {}
    columnas = ["cantidad_sistema", "cantidad_metodo_actual", "cantidad_observada"]
    partes = {s: g for s, g in validacion.groupby("segmento")}
    partes[TOTAL] = validacion.groupby("periodo")[columnas].sum()
    salida = {}
    for segmento, g in partes.items():
        real = g["cantidad_observada"]
        salida[segmento] = {
            "sistema": (g["cantidad_sistema"] - real).abs().sum() / real.sum() * 100,
            "actual": (g["cantidad_metodo_actual"] - real).abs().sum() / real.sum() * 100,
            "meses": len(g),
        }
    return salida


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
    proximo = proximo_mes(predicciones, metricas)
    validacion = leer_validacion(cfg)
    por_mes = _por_mes(leer_ventas(cfg), validacion, predicciones)
    vigente = (
        None
        if predicciones is None or predicciones.empty
        else predicciones[predicciones["periodo"] == predicciones["periodo"].max()].iloc[0]
    )
    return plantillas.TemplateResponse(
        request=request,
        name="tablero.html",
        context={
            "predicciones": predicciones,
            "metricas": metricas,
            "proximo": proximo,
            "periodo": None if vigente is None else vigente["periodo"],
            "datos_hasta": None if vigente is None else vigente["datos_hasta"],
            "periodo_anterior": None
            if vigente is None
            else vigente["periodo"] - pd.DateOffset(months=12),
            "series": series(por_mes, proximo),
            "ventas": resumen_ventas(por_mes),
            "error": error_validacion(validacion),
            "seguimiento": seguimiento,
            "seguimiento_total": next((f for f in seguimiento if f["segmento"] == TOTAL), None),
            "meses_minimos": MESES_MINIMOS,
            "sesgo_maximo": SESGO_MAXIMO_PCT,
            "peor_mes_maximo": PEOR_MES_MAXIMO_PCT,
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
