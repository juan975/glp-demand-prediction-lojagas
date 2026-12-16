from datetime import date

import pytest

from lojagas.comun.config import Config
from lojagas.comun.periodos import ultimo_mes_cerrado, ultimo_mes_procesado, validar_periodo


@pytest.mark.parametrize(
    ("ejecucion", "periodo"),
    [
        (date(2026, 11, 2), date(2026, 10, 1)),  # el 2 de noviembre procesa octubre
        (date(2027, 1, 2), date(2026, 12, 1)),  # cambio de año
        (date(2026, 3, 2), date(2026, 2, 1)),  # febrero corto
    ],
)
def test_procesa_el_mes_anterior_a_la_ejecucion(ejecucion, periodo):
    assert ultimo_mes_cerrado(ejecucion) == periodo


def test_periodo_es_el_dia_1_de_un_mes():
    assert validar_periodo("2026-10-01") == date(2026, 10, 1)
    with pytest.raises(ValueError):
        validar_periodo("2026-10-26")


@pytest.mark.parametrize(
    ("fecha", "dia_prediccion", "procesado"),
    [
        (date(2027, 1, 5), 2, date(2026, 12, 1)),  # la corrida del 2 de enero ya procesó diciembre
        (date(2027, 1, 1), 2, date(2026, 11, 1)),  # todavía no corre la de enero: noviembre
        (date(2027, 1, 2), 2, date(2026, 12, 1)),  # el mismo día de la corrida cuenta
        (date(2027, 1, 4), 5, date(2026, 11, 1)),  # con la corrida el día 5, el 4 aún no
    ],
)
def test_ultimo_mes_procesado(fecha, dia_prediccion, procesado):
    assert ultimo_mes_procesado(fecha, dia_prediccion) == procesado


def test_el_dia_de_la_prediccion_se_lee_del_entorno(monkeypatch):
    assert Config().dia_ejecucion == 2
    monkeypatch.setenv("LOJAGAS_DIA_PREDICCION", "5")
    assert Config().dia_ejecucion == 5
