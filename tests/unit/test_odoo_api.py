"""API de datasets de Lojagas (Odoo) con respuestas falsas: nunca sale a internet."""

from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from lojagas.comun import lakehouse
from lojagas.comun.config import Config
from lojagas.ingesta import odoo_api
from lojagas.ingesta.ingesta import ejecutar_odoo, ejecutar_odoo_rango

KEY = "lgml_prueba"
CABECERA = "linea_id,factura_id,fecha_factura,move_type,categoria,kg_glp,cliente_nombre,placa"


def _cfg(tmp_path=None) -> Config:
    return replace(
        Config(),
        odoo_url="https://odoo.prueba/",
        odoo_api_key=KEY,
        lakehouse=tmp_path or Config().lakehouse,
    )


def _fila(i, fecha, kg="15", placa=""):
    return f"{i},{i // 2},{fecha},out_invoice,GLP / GLP DOMESTICO,{kg},Cliente {i},{placa}"


class ApiFalsa:
    """Responde con las filas cuya fecha cae en el rango pedido, como la API real."""

    def __init__(self, filas, fallan=(), codigo=200):
        self.filas = filas
        self.fallan = set(fallan)  # (desde, hasta) que responden 503
        self.codigo = codigo
        self.pedidos = []

    def __call__(self, url, params, headers):
        desde, hasta = params["fecha_desde"], params["fecha_hasta"]
        self.pedidos.append((url, desde, hasta, headers))
        if self.codigo != 200:
            return self.codigo, b"mensaje del servidor"
        if (desde, hasta) in self.fallan:
            return 503, b"la consulta supero su tiempo limite"
        dentro = [f for f in self.filas if desde <= f.split(",")[2] <= hasta]
        return 200, "\n".join([CABECERA, *dentro]).encode()


def test_tramos_de_hasta_12_meses_sin_repetir_dias():
    t = odoo_api.tramos(date(2023, 1, 1), date(2025, 6, 30))
    assert t == [
        (date(2023, 1, 1), date(2023, 12, 31)),
        (date(2024, 1, 1), date(2024, 12, 31)),
        (date(2025, 1, 1), date(2025, 6, 30)),
    ]
    assert odoo_api.tramos(date(2025, 10, 1), date(2025, 10, 31)) == [
        (date(2025, 10, 1), date(2025, 10, 31))
    ]
    # A mitad de mes: no pasa de 12 meses calendario (marzo 2025 a febrero 2026)
    assert odoo_api.tramos(date(2025, 3, 15), date(2026, 6, 30))[0] == (
        date(2025, 3, 15),
        date(2026, 2, 28),
    )
    with pytest.raises(ValueError, match="posterior"):
        odoo_api.tramos(date(2025, 2, 1), date(2025, 1, 1))


def test_pide_con_bearer_y_gzip_y_une_los_tramos():
    api = ApiFalsa([_fila(1, "2024-03-05"), _fila(2, "2025-02-10"), _fila(3, "2025-09-01")])
    df = odoo_api.extraer_facturas(_cfg(), date(2024, 1, 1), date(2025, 12, 31), get=api)

    assert sorted(df["linea_id"]) == [1, 2, 3]
    url, desde, hasta, headers = api.pedidos[0]
    assert url == "https://odoo.prueba/lojagas/ml/dataset/ventas"
    assert (desde, hasta) == ("2024-01-01", "2024-12-31")
    assert headers == {"Authorization": f"Bearer {KEY}", "Accept-Encoding": "gzip"}
    assert len(api.pedidos) == 2


def test_texto_como_texto_y_numeros_como_numeros():
    api = ApiFalsa([_fila(1, "2025-10-02", kg="45.5"), _fila(2, "2025-10-03", kg="")])
    df = odoo_api.extraer_facturas(_cfg(), date(2025, 10, 1), date(2025, 10, 31), get=api)
    assert df["kg_glp"].dtype == "float64"
    assert pd.isna(df["kg_glp"].iloc[1])
    # Vacía en todo el mes, pero sigue siendo texto: el esquema Delta no cambia
    assert df["placa"].dtype == "string"


def test_un_503_parte_el_rango_y_vuelve_a_pedir():
    filas = [_fila(1, "2025-01-15"), _fila(2, "2025-08-20")]
    api = ApiFalsa(filas, fallan={("2025-01-01", "2025-12-31")})
    df = odoo_api.extraer_facturas(_cfg(), date(2025, 1, 1), date(2025, 12, 31), get=api)
    assert sorted(df["linea_id"]) == [1, 2]
    assert len(api.pedidos) == 3  # el año que falló y sus dos mitades


@pytest.mark.parametrize(("codigo", "texto"), [(401, "revocó"), (403, "alcance")])
def test_errores_de_la_key_no_se_reintentan(codigo, texto):
    api = ApiFalsa([], codigo=codigo)
    with pytest.raises(odoo_api.ErrorOdoo, match=texto):
        odoo_api.extraer_facturas(_cfg(), date(2025, 1, 1), date(2025, 1, 31), get=api)
    assert len(api.pedidos) == 1


def test_rechaza_una_key_de_usuario_sin_mostrarla():
    cfg = replace(_cfg(), odoo_api_key="abc123secreta")
    with pytest.raises(odoo_api.ErrorOdoo, match="lgml_") as e:
        odoo_api.extraer_facturas(cfg, date(2025, 1, 1), date(2025, 1, 31), get=ApiFalsa([]))
    assert "abc123" not in str(e.value)


def test_falta_una_columna_que_usa_procesamiento():
    def sin_move_type(url, params, headers):
        return 200, b"linea_id,fecha_factura,categoria,kg_glp\n1,2025-01-02,GLP,15"

    with pytest.raises(odoo_api.ErrorOdoo, match="move_type"):
        odoo_api.extraer_facturas(_cfg(), date(2025, 1, 1), date(2025, 1, 31), get=sin_move_type)


def test_rango_sin_datos_trae_solo_la_cabecera():
    df = odoo_api.extraer_facturas(
        _cfg(), date(2022, 1, 1), date(2022, 1, 31), get=ApiFalsa([_fila(1, "2025-01-02")])
    )
    assert df.empty
    assert "move_type" in df.columns


def test_escribe_cada_mes_en_raw_y_un_reintento_no_duplica(tmp_path, monkeypatch):
    filas = [
        _fila(1, "2026-08-10", placa="ABC-123"),
        _fila(2, "2026-09-03"),  # placa vacía en todo septiembre
        _fila(3, "2026-10-30"),
    ]
    monkeypatch.setattr(odoo_api, "_get", ApiFalsa(filas))
    cfg = _cfg(tmp_path)

    versiones = ejecutar_odoo(cfg, "2026-10-01")  # octubre y los dos meses anteriores
    assert list(versiones) == ["2026-08-01", "2026-09-01", "2026-10-01"]
    ejecutar_odoo(cfg, "2026-10-01")  # reintento de Airflow

    raw = lakehouse.leer(tmp_path, "raw", "ventas_lineas")
    assert sorted(raw["linea_id"]) == [1, 2, 3]
    assert raw.groupby("_periodo").size().to_dict() == {
        "2026-08-01": 1,
        "2026-09-01": 1,
        "2026-10-01": 1,
    }


def test_un_mes_sin_facturas_no_se_escribe(tmp_path, monkeypatch):
    monkeypatch.setattr(odoo_api, "_get", ApiFalsa([_fila(1, "2023-02-01")]))
    versiones = ejecutar_odoo_rango(_cfg(tmp_path), "2023-01-01", "2023-02-01")
    assert list(versiones) == ["2023-02-01"]
