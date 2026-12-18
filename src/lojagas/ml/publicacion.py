"""publicacion.py — lo que el sistema entrega a quien muestra los resultados.

Es el único punto de salida. El tablero del servidor (Contenedor Interfaz), los reportes y
cualquier otro consumidor, como un tablero hecho en Odoo, reciben las mismas tablas con las
mismas columnas. Si cambia qué se publica o a dónde, se cambia este archivo y nada más.

Lo llama `predictor.py` al terminar cada predicción: en el diagrama de despliegue, Predicción
es el componente que consulta el Model Registry y escribe en Predicciones/; Reportes y la
interfaz solo leen.

**demanda_mensual**: una fila por mes pronosticado y segmento.

    periodo              fecha    primer día del mes pronosticado
    segmento             texto    domestico, industrial o agroindustrial
    cantidad_predicha    número   toneladas de GLP
    cantidad_metodo_actual número toneladas vendidas el mismo mes del año anterior: el
                                  pronóstico del método que Lojagas usa hoy
    cantidad_observada   número   toneladas vendidas; vacía mientras el mes no se cierra
    metodo               texto    con qué se pronosticó (ver ml/modelos/por_segmento.py)
    version_modelo       texto    versión del Model Registry de MLflow
    datos_hasta          fecha    último mes cerrado con el que se pronosticó

**metricas_modelo_vigente**: el error del modelo en producción, medido con el walk-forward
al entrenarlo. Una fila por segmento y otra para el total.

    segmento, version_modelo, alias, fecha_entrenamiento, wape, mape, mae, rmse, r2,
    mejora_sobre_ingenuo (% de WAPE frente al estacional ingenuo), periodo_evaluado

**seguimiento**: el sistema frente al método actual en los meses ya cerrados que el sistema
pronosticó (modo de acompañamiento, ADR-0017). Una fila por segmento y otra para el total.

    segmento, meses, desde, hasta, wape_sistema, wape_metodo_actual, sesgo_sistema_pct
    (+ pronosticó de más), peor_mes_pct, cumple_criterios (los del ADR-0017, en el total)

**importancia_variables**: cuánto pesa cada variable en la predicción (SHAP, en toneladas),
de los segmentos que se predicen con un modelo con variables.

    segmento, variable, importancia_t, efecto_medio_t

**ventas_mensuales**: lo vendido cada mes cerrado, por segmento, desde el primer mes que tiene
la zona Feature. Es la historia que el tablero grafica junto al pronóstico.

    periodo, segmento, cantidad_vendida (toneladas)

**validacion_mensual**: los meses de prueba del walk-forward con que se entrenó el modelo
vigente, uno por mes y segmento: lo que pronosticó la configuración congelada y el método
actual, cada uno con dos meses de anticipación, junto a lo vendido. De aquí salen el WAPE de
`metricas_modelo_vigente` y el error mes a mes que muestra el tablero.

    periodo, segmento, cantidad_sistema, cantidad_metodo_actual, cantidad_observada

Todo va agregado por segmento y por mes, nunca por cliente: el tablero no exige
autenticación y esa decisión (ADR-0012) solo se sostiene mientras esto se cumpla.

**Destinos.** `DESTINOS` es la lista de funciones que reciben las tablas (un diccionario
nombre → tabla) y la configuración. Hoy hay una: la zona Predicciones del Lakehouse, que es
lo que leen la interfaz y los reportes. Para publicar también en Odoo se agrega a la lista una
función `enviar_odoo(tablas, cfg)` que escriba las filas en un modelo de Odoo. La conexión la
abre el servidor (saliente, como la ingesta): Odoo está en la nube y no puede entrar al
servidor (ADR-0012). Se ejecutan en orden; si una falla, las anteriores ya quedaron escritas.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import pandas as pd

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.ml import metricas as m
from lojagas.ml.evaluacion import ARCHIVO_IMPORTANCIA
from lojagas.ml.pipeline_entrenamiento import ARCHIVO_WALK_FORWARD, PRINCIPAL, REFERENCIA

TABLA_DEMANDA = "demanda_mensual"
TABLA_METRICAS = "metricas_modelo_vigente"
TABLA_IMPORTANCIA = "importancia_variables"
TABLA_SEGUIMIENTO = "seguimiento"
TABLA_VENTAS = "ventas_mensuales"
TABLA_VALIDACION = "validacion_mensual"
TOTAL = "total"
COLUMNAS_DEMANDA = [
    "periodo",
    "segmento",
    "cantidad_predicha",
    "cantidad_metodo_actual",
    "cantidad_observada",
    "metodo",
    "version_modelo",
    "datos_hasta",
]
COLUMNAS_METRICAS = [
    "segmento",
    "version_modelo",
    "alias",
    "fecha_entrenamiento",
    *m.TODAS,
    "mejora_sobre_ingenuo",
    "periodo_evaluado",
]
COLUMNAS_IMPORTANCIA = ["segmento", "variable", "importancia_t", "efecto_medio_t"]
COLUMNAS_VENTAS = ["periodo", "segmento", "cantidad_vendida"]
COLUMNAS_VALIDACION = [
    "periodo",
    "segmento",
    "cantidad_sistema",
    "cantidad_metodo_actual",
    "cantidad_observada",
]
TIPOS_SEGUIMIENTO = {
    "segmento": "str",
    "meses": "int64",
    "desde": "str",
    "hasta": "str",
    "wape_sistema": "float64",
    "wape_metodo_actual": "float64",
    "sesgo_sistema_pct": "float64",
    "peor_mes_pct": "float64",
    "cumple_criterios": "bool",
}
# Criterios para pasar del modo de acompañamiento al uso (ADR-0017, propuestos), sobre el
# total: al menos estos meses cerrados, menos error que el método actual, y además:
MESES_MINIMOS = 6
SESGO_MAXIMO_PCT = 2.0  # que no pronostique sistemáticamente de más ni de menos
PEOR_MES_MAXIMO_PCT = 5.0  # que ningún mes se equivoque tanto como para cambiar el pedido


def demanda_mensual(pronosticos: pd.DataFrame, observado: pd.DataFrame) -> pd.DataFrame:
    """Cada pronóstico junto a lo que se vendió ese mes, si ya se cerró, y a lo que habría
    pronosticado el método actual de Lojagas: lo vendido el mismo mes del año anterior."""
    real = observado[["mes", "segmento", "toneladas"]].dropna(subset=["toneladas"])
    meses = pd.to_datetime(real["mes"])
    anterior = real.assign(mes=(meses + pd.DateOffset(months=12)).dt.date).rename(
        columns={"toneladas": "cantidad_metodo_actual"}
    )
    real = real.assign(mes=meses.dt.date)
    out = (
        pronosticos.assign(
            mes=pd.to_datetime(pronosticos["mes"]).dt.date,
            datos_hasta=pd.to_datetime(pronosticos["datos_hasta"]).dt.date,
        )
        .merge(real, on=["mes", "segmento"], how="left", validate="one_to_one")
        .merge(anterior, on=["mes", "segmento"], how="left", validate="one_to_one")
    )
    out = out.rename(
        columns={
            "mes": "periodo",
            "toneladas_predichas": "cantidad_predicha",
            "toneladas": "cantidad_observada",
        }
    )
    return out[COLUMNAS_DEMANDA].sort_values(["periodo", "segmento"]).reset_index(drop=True)


def ventas_mensuales(observado: pd.DataFrame) -> pd.DataFrame:
    """Lo vendido en cada mes cerrado, por segmento. Los meses futuros de Feature, que solo
    tienen variables, quedan fuera."""
    real = observado[["mes", "segmento", "toneladas"]].dropna(subset=["toneladas"])
    out = real.assign(periodo=pd.to_datetime(real["mes"]).dt.date).rename(
        columns={"toneladas": "cantidad_vendida"}
    )
    return out[COLUMNAS_VENTAS].sort_values(["periodo", "segmento"]).reset_index(drop=True)


def validacion_mensual(walk_forward: pd.DataFrame) -> pd.DataFrame:
    """Del walk-forward de la corrida (`mes`, `segmento`, `y`, `pred`, `candidato`), lo que
    pronosticaron la configuración congelada y el método actual en cada mes de prueba."""
    claves = ["mes", "segmento"]
    sistema = walk_forward[walk_forward["candidato"] == PRINCIPAL].set_index(claves)
    actual = walk_forward[walk_forward["candidato"] == REFERENCIA].set_index(claves)
    out = pd.DataFrame(
        {
            "cantidad_sistema": sistema["pred"],
            "cantidad_metodo_actual": actual["pred"],
            "cantidad_observada": sistema["y"],
        }
    ).reset_index()
    out["periodo"] = pd.to_datetime(out["mes"]).dt.date
    return out[COLUMNAS_VALIDACION].sort_values(["periodo", "segmento"]).reset_index(drop=True)


def seguimiento(demanda: pd.DataFrame) -> pd.DataFrame:
    """El sistema frente al método actual en los meses cerrados que el sistema pronosticó, por
    segmento y en total (la suma de los segmentos de cada mes). Sin meses cerrados todavía,
    la tabla queda vacía."""
    cerrados = demanda.dropna(subset=["cantidad_observada", "cantidad_metodo_actual"])
    columnas = ["cantidad_predicha", "cantidad_metodo_actual", "cantidad_observada"]
    partes = {s: g for s, g in cerrados.groupby("segmento")}
    if not cerrados.empty:
        partes[TOTAL] = cerrados.groupby("periodo", as_index=False)[columnas].sum()
    filas = []
    for segmento, g in partes.items():
        real = g["cantidad_observada"]
        error = g["cantidad_predicha"] - real
        fila = {
            "segmento": segmento,
            "meses": len(g),
            "desde": f"{pd.Timestamp(g['periodo'].min()):%Y-%m}",
            "hasta": f"{pd.Timestamp(g['periodo'].max()):%Y-%m}",
            "wape_sistema": error.abs().sum() / real.sum() * 100,
            "wape_metodo_actual": (g["cantidad_metodo_actual"] - real).abs().sum()
            / real.sum()
            * 100,
            "sesgo_sistema_pct": error.sum() / real.sum() * 100,
            "peor_mes_pct": (error.abs() / real).max() * 100,
        }
        fila["cumple_criterios"] = bool(
            fila["meses"] >= MESES_MINIMOS
            and fila["wape_sistema"] < fila["wape_metodo_actual"]
            and abs(fila["sesgo_sistema_pct"]) <= SESGO_MAXIMO_PCT
            and fila["peor_mes_pct"] <= PEOR_MES_MAXIMO_PCT
        )
        filas.append(fila)
    tabla = pd.DataFrame(filas, columns=list(TIPOS_SEGUIMIENTO)).astype(TIPOS_SEGUIMIENTO)
    orden = tabla["segmento"].eq(TOTAL)
    return (
        tabla.assign(_o=orden)
        .sort_values(["_o", "segmento"])
        .drop(columns="_o")
        .reset_index(drop=True)
    )


def metricas_vigentes(
    metricas_corrida: dict[str, float],
    *,
    version: str,
    alias: str,
    fecha_entrenamiento: datetime,
    periodo_evaluado: str,
) -> pd.DataFrame:
    """De las métricas de la corrida que entrenó el modelo (`<candidato>.<segmento>.<métrica>`),
    las de la configuración congelada, con su mejora sobre el estacional ingenuo."""
    filas = {}
    for clave, valor in metricas_corrida.items():
        partes = clave.split(".")
        if len(partes) == 3 and partes[0] == PRINCIPAL:
            filas.setdefault(partes[1], {})[partes[2]] = valor
    tabla = pd.DataFrame.from_dict(filas, orient="index").rename_axis("segmento").reset_index()
    vara = tabla["segmento"].map(lambda s: metricas_corrida.get(f"{REFERENCIA}.{s}.wape"))
    tabla["mejora_sobre_ingenuo"] = m.mejora_relativa(tabla["wape"], vara)
    tabla = tabla.assign(
        version_modelo=version,
        alias=alias,
        fecha_entrenamiento=fecha_entrenamiento,
        periodo_evaluado=periodo_evaluado,
    )
    return tabla.reindex(columns=COLUMNAS_METRICAS).sort_values("segmento").reset_index(drop=True)


def construir(
    cfg: Config, pronosticos: pd.DataFrame, observado: pd.DataFrame, vigente
) -> dict[str, pd.DataFrame]:
    """Las tablas del contrato: los pronósticos guardados y la historia de lo vendido
    (Feature), y las métricas, la importancia de las variables y el walk-forward que quedaron
    en la corrida de MLflow que entrenó el modelo vigente (`vigente`, la versión del Model
    Registry)."""
    import mlflow
    from mlflow import MlflowClient

    corrida = MlflowClient(cfg.mlflow_uri).get_run(vigente.run_id)
    params = corrida.data.params
    mlflow.set_tracking_uri(cfg.mlflow_uri)
    # Por la URI de la corrida: `mlflow.load_table` la busca solo en el experimento activo,
    # y en el contenedor de la tarea `predecir`, que arranca de cero, ese es "Default"
    tabla = mlflow.artifacts.load_dict(f"runs:/{vigente.run_id}/{ARCHIVO_IMPORTANCIA}")
    importancia = pd.DataFrame(tabla["data"], columns=tabla["columns"])
    tabla = mlflow.artifacts.load_dict(f"runs:/{vigente.run_id}/{ARCHIVO_WALK_FORWARD}")
    walk_forward = pd.DataFrame(tabla["data"], columns=tabla["columns"])
    demanda = demanda_mensual(pronosticos, observado)
    return {
        TABLA_DEMANDA: demanda,
        TABLA_SEGUIMIENTO: seguimiento(demanda),
        TABLA_METRICAS: metricas_vigentes(
            corrida.data.metrics,
            version=str(vigente.version),
            alias=cfg.alias_produccion,
            fecha_entrenamiento=datetime.fromtimestamp(corrida.info.start_time / 1000),
            periodo_evaluado=f"{params['prueba_desde']} a {params['prueba_hasta']}",
        ),
        TABLA_IMPORTANCIA: importancia.reindex(columns=COLUMNAS_IMPORTANCIA),
        TABLA_VENTAS: ventas_mensuales(observado),
        TABLA_VALIDACION: validacion_mensual(walk_forward),
    }


def escribir_lakehouse(tablas: dict[str, pd.DataFrame], cfg: Config) -> dict:
    """Zona Predicciones: lo que leen la interfaz y los reportes. Se reescriben enteras en cada
    corrida (son pocas filas); las anteriores quedan por time travel."""
    return {
        f"predicciones.{nombre}": lakehouse.escribir(
            tabla, cfg.lakehouse, "predicciones", nombre, modo="overwrite"
        )
        for nombre, tabla in tablas.items()
    }


DESTINOS: list[Callable[[dict[str, pd.DataFrame], Config], dict]] = [escribir_lakehouse]


def publicar(cfg: Config, tablas: dict[str, pd.DataFrame]) -> dict:
    """Entrega las tablas a cada destino, en orden. Devuelve lo que informa cada uno."""
    resultado = {}
    for destino in DESTINOS:
        resultado.update(destino(tablas, cfg) or {})
    return resultado
