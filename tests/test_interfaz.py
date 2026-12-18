"""El tablero es de solo lectura (ADR-0011) y eso tiene que quedar fijado por pruebas.

No se prueba la apariencia, se prueban las dos propiedades de las que depende la
decisión de no exigir autenticación: que no exponga rutas de escritura y que no
alcance las zonas con datos personales.
"""

from __future__ import annotations

import pytest

fastapi = pytest.importorskip("fastapi", reason="extra 'interfaz' no instalado")
from fastapi.testclient import TestClient  # noqa: E402

from lojagas.interfaz.app import app  # noqa: E402

cliente = TestClient(app)


def test_salud_responde():
    r = cliente.get("/salud")
    assert r.status_code == 200
    assert r.json()["estado"] == "vivo"


def test_solo_metodos_de_lectura():
    """Ninguna ruta acepta POST, PUT, PATCH ni DELETE."""
    escritura = {"POST", "PUT", "PATCH", "DELETE"}
    for ruta in app.routes:
        metodos = getattr(ruta, "methods", set()) or set()
        assert not (metodos & escritura), f"{ruta.path} expone {metodos & escritura}"


def test_no_referencia_zonas_con_pii():
    """El módulo no menciona raw, curated ni feature: solo lee predicciones."""
    from pathlib import Path

    import lojagas.interfaz.app as modulo

    codigo = Path(modulo.__file__).read_text(encoding="utf-8")
    cuerpo = codigo.split('"""', 2)[-1]  # fuera el docstring, que sí las nombra
    for zona in ('"raw"', '"curated"', '"feature"'):
        assert zona not in cuerpo, f"la interfaz no debe tocar la zona {zona}"


def _publicar(raiz, reportes):
    """Las tablas de la zona Predicciones con la forma que deja `ml/publicacion.py`."""
    from datetime import date

    import pandas as pd

    from lojagas.comun import lakehouse

    demanda = pd.DataFrame(
        {
            "periodo": [date(2026, 12, 1), date(2026, 12, 1), date(2027, 1, 1), date(2027, 1, 1)],
            "segmento": ["domestico", "industrial", "domestico", "industrial"],
            "cantidad_predicha": [3500.0, 60.0, 3400.0, 58.0],
            "cantidad_metodo_actual": [3380.0, 63.0, 3300.0, 57.0],
            "cantidad_observada": [3470.0, 61.0, None, None],
            "metodo": ["elastic_net_relativo", "estacional_dias"] * 2,
            "version_modelo": "2",
            "datos_hasta": [date(2026, 10, 1)] * 2 + [date(2026, 11, 1)] * 2,
        }
    )
    metricas = pd.DataFrame(
        {
            "segmento": ["domestico", "industrial", "total"],
            "version_modelo": "2",
            "alias": "produccion",
            "fecha_entrenamiento": pd.Timestamp("2027-01-05"),
            "mae": 1.0,
            "rmse": 1.0,
            "mape": [1.9, 7.1, 1.8],
            "wape": [1.9, 7.1, 1.8],
            "r2": 0.7,
            "mejora_sobre_ingenuo": [46.0, 2.9, 49.6],
            "periodo_evaluado": "2025-03 a 2026-11",
        }
    )
    importancia = pd.DataFrame(
        {
            "segmento": "domestico",
            "variable": ["estacionalidad (mes del año)", "ventas de hace 2 meses"],
            "importancia_t": [52.8, 0.0],
            "efecto_medio_t": [1.0, 0.0],
        }
    )
    seguimiento = pd.DataFrame(
        {
            "segmento": ["domestico", "industrial", "total"],
            "meses": 1,
            "desde": "2026-12",
            "hasta": "2026-12",
            "wape_sistema": [0.86, 1.64, 0.88],
            "wape_metodo_actual": [2.59, 3.28, 2.62],
            "sesgo_sistema_pct": [0.86, -1.64, 0.82],
            "peor_mes_pct": [0.86, 1.64, 0.88],
            "cumple_criterios": False,
        }
    )
    # 24 meses cerrados (ene-2025 a dic-2026): el doméstico crece 10 t por mes y diciembre
    # de 2026 es lo vendido que trae demanda_mensual
    meses = pd.date_range("2025-01-01", "2026-11-01", freq="MS").date
    ventas = pd.DataFrame(
        [(m, "domestico", 3000.0 + 10 * i) for i, m in enumerate(meses)]
        + [(m, "industrial", 60.0) for m in meses]
        + [(date(2026, 12, 1), "domestico", 3470.0), (date(2026, 12, 1), "industrial", 61.0)],
        columns=["periodo", "segmento", "cantidad_vendida"],
    )
    validacion = pd.DataFrame(
        {
            "periodo": [date(2026, 10, 1), date(2026, 10, 1), date(2026, 11, 1), date(2026, 11, 1)],
            "segmento": ["domestico", "industrial"] * 2,
            "cantidad_sistema": [3210.0, 61.0, 3240.0, 59.0],
            "cantidad_metodo_actual": [3100.0, 63.0, 3110.0, 58.0],
            "cantidad_observada": [3210.0, 60.0, 3220.0, 60.0],
        }
    )
    for nombre, tabla in (
        ("demanda_mensual", demanda),
        ("ventas_mensuales", ventas),
        ("validacion_mensual", validacion),
        ("seguimiento", seguimiento),
        ("metricas_modelo_vigente", metricas),
        ("importancia_variables", importancia),
    ):
        lakehouse.escribir(tabla, raiz, "predicciones", nombre, modo="overwrite")
    reportes.mkdir()
    (reportes / "pronostico_glp_2027-01.xlsx").write_bytes(b"excel")
    (reportes / "pronostico_glp_2026-12.pdf").write_bytes(b"pdf")
    (reportes / "notas.txt").write_text("no es un reporte")


@pytest.fixture
def con_datos(tmp_path, monkeypatch):
    raiz, reportes = tmp_path / "lakehouse", tmp_path / "reportes"
    _publicar(raiz, reportes)
    monkeypatch.setenv("LOJAGAS_LAKEHOUSE", str(raiz))
    monkeypatch.setenv("LOJAGAS_REPORTES", str(reportes))
    return reportes


@pytest.fixture
def sin_datos(tmp_path, monkeypatch):
    monkeypatch.setenv("LOJAGAS_LAKEHOUSE", str(tmp_path / "lakehouse"))
    monkeypatch.setenv("LOJAGAS_REPORTES", str(tmp_path / "reportes"))


def test_tablero_muestra_el_ultimo_mes_el_total_y_el_modelo(con_datos):
    html = cliente.get("/").text
    assert "Pronóstico de enero 2027" in html
    assert "3.458,0" in html  # total de enero: 3400 + 58
    assert "± 1,8 %" in html  # error esperado del total
    assert "Versión 2, entrenada el 05/01/2027" in html
    assert "estacionalidad (mes del año)" in html
    assert "ventas de hace 2 meses" not in html  # peso 0: no se muestra
    assert "3.470,0" in html  # lo vendido en diciembre
    assert "estacional ajustado por días de venta" in html
    assert "3.357,0" in html  # método manual del total de enero: 3300 + 57
    assert "lo vendido en enero 2026" in html
    assert "Seguimiento frente al método manual" in html
    assert "1 de al menos 6 meses comparados" in html


def test_tablero_resume_la_historia_de_ventas(con_datos):
    html = cliente.get("/").text
    # Último mes cerrado, dic-2026: 3470 + 61, frente a 3110 + 60 en dic-2025
    assert "Vendido en diciembre 2026" in html
    assert "3.531 <small>t</small>" in html
    assert "+11,4 % interanual" in html
    # 2026 (38.340 + 721 t) frente a 2025 (36.660 + 720 t)
    assert "39.061 <small>t</small>" in html
    assert "+4,5 % interanual" in html
    assert "desde enero 2025" in html
    # Error del método manual en la validación, con el total como la suma de los segmentos
    # de cada mes: (107 + 112) / (3270 + 3280)
    assert "El método manual: 3,34 %, en 2 meses medidos" in html


def test_tablero_trae_los_filtros_y_la_comparacion_de_periodos(con_datos):
    html = cliente.get("/").text
    for filtro in ("selector-segmento", "selector-vista", "selector-ventana"):
        assert f'id="{filtro}"' in html
    assert 'data-valor="anos"' in html
    assert "Comparar períodos" in html
    assert 'id="plantilla-comparacion"' in html
    assert 'id="anadir-comparacion"' in html


def test_series_de_la_grafica():
    import pandas as pd

    from lojagas.interfaz.app import _por_mes, series

    ventas = pd.DataFrame(
        {
            "periodo": pd.to_datetime(["2026-11-01"] * 2 + ["2026-12-01"]),
            "segmento": ["domestico", "industrial", "domestico"],
            "cantidad_vendida": [3000.0, 60.0, 3100.0],
        }
    )
    validacion = pd.DataFrame(
        {
            "periodo": pd.to_datetime(["2026-11-01"] * 2),
            "segmento": ["domestico", "industrial"],
            "cantidad_sistema": [2990.0, 61.0],
            "cantidad_metodo_actual": [2900.0, 59.0],
            "cantidad_observada": [3000.0, 60.0],
        }
    )
    salida = {s["clave"]: s for s in series(_por_mes(ventas, validacion, None), [])}
    assert list(salida) == ["total", "domestico", "industrial"]
    total = salida["total"]["puntos"]
    assert total[0] == {"mes": "2026-11", "vendido": 3060.0, "sistema": 3051.0, "actual": 2959.0}
    # Diciembre no tiene el industrial: el total queda vacío en vez de parecer una caída
    assert total[1]["vendido"] is None


def test_tablero_sin_publicaciones_avisa_en_vez_de_fallar(sin_datos):
    r = cliente.get("/")
    assert r.status_code == 200
    assert "Todavía no hay predicciones publicadas" in r.text
    assert "No hay métricas del modelo vigente" in r.text
    assert "Todavía no cerró ningún mes pronosticado" in r.text
    assert "grafica.js" not in r.text  # sin datos no hay gráfica


def test_reportes_lista_solo_excel_y_pdf_y_los_descarga(con_datos):
    html = cliente.get("/reportes").text
    assert html.index("pronostico_glp_2027-01.xlsx") < html.index("pronostico_glp_2026-12.pdf")
    assert "notas.txt" not in html
    r = cliente.get("/reportes/pronostico_glp_2027-01.xlsx")
    assert r.status_code == 200 and r.content == b"excel"


@pytest.mark.parametrize("nombre", ["notas.txt", "..%2F..%2Fetc%2Fpasswd", "no_existe.pdf"])
def test_descarga_solo_archivos_del_listado(con_datos, nombre):
    assert cliente.get(f"/reportes/{nombre}").status_code == 404


def test_nombres_de_tablas_iguales_a_los_de_la_publicacion():
    pytest.importorskip("sklearn", reason="extra 'ml' no instalado")
    from lojagas.interfaz import app as interfaz
    from lojagas.ml import publicacion

    assert interfaz.TABLA_PREDICCIONES == publicacion.TABLA_DEMANDA
    assert interfaz.TABLA_METRICAS == publicacion.TABLA_METRICAS
    assert interfaz.TABLA_IMPORTANCIA == publicacion.TABLA_IMPORTANCIA
    assert interfaz.TABLA_SEGUIMIENTO == publicacion.TABLA_SEGUIMIENTO
    assert interfaz.TABLA_VENTAS == publicacion.TABLA_VENTAS
    assert interfaz.TABLA_VALIDACION == publicacion.TABLA_VALIDACION
    assert interfaz.MESES_MINIMOS == publicacion.MESES_MINIMOS
    assert interfaz.SESGO_MAXIMO_PCT == publicacion.SESGO_MAXIMO_PCT
    assert interfaz.PEOR_MES_MAXIMO_PCT == publicacion.PEOR_MES_MAXIMO_PCT
    from lojagas.ml.generar_reportes import NOMBRES_METODO

    assert interfaz.NOMBRES_METODO == NOMBRES_METODO


def test_tablero_tolera_tablas_publicadas_por_la_version_anterior(con_datos, tmp_path):
    """Al actualizar el sistema, las tablas de la zona Predicciones siguen siendo las de la
    versión anterior hasta la próxima predicción: el tablero no puede caerse por eso."""
    import shutil

    from lojagas.comun import lakehouse

    raiz = tmp_path / "lakehouse"
    vieja = lakehouse.leer(raiz, "predicciones", "demanda_mensual").drop(
        columns="cantidad_metodo_actual"
    )
    lakehouse.escribir(vieja, raiz, "predicciones", "demanda_mensual", modo="overwrite")
    # Las versiones anteriores tampoco publicaban la historia ni la validación
    for tabla in ("ventas_mensuales", "validacion_mensual"):
        shutil.rmtree(lakehouse.ruta_tabla(raiz, "predicciones", tabla))
    r = cliente.get("/")
    assert r.status_code == 200
    assert "Pronóstico de enero 2027" in r.text
    assert "grafica.js" in r.text  # con lo que hay en demanda_mensual


def test_estaticos_se_sirven_y_no_salen_de_su_carpeta():
    assert cliente.get("/estaticos/grafica.js").status_code == 200
    assert cliente.get("/estaticos/tablero.css").status_code == 200
    assert cliente.get("/estaticos/..%2Fapp.py").status_code == 404
