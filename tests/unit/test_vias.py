"""Alertas de vías por corredor desde las fotos diarias del ECU911."""

import pandas as pd
import pytest

from lojagas.procesamiento.contratos import alertas_vias_curated, vias_mensual_curated
from lojagas.procesamiento.vias import (
    cargar_corredores,
    estado_corredores,
    nivel_tramo,
    vias_mensual,
)

CORREDORES = pd.DataFrame(
    [
        ("catamayo_yantzaza", 1, "loja_catamayo", "CATAMAYO - VIA LOJA"),
        ("catamayo_yantzaza", 2, "loja_zamora", "ZAMORA - LOJA"),
        ("catamayo_yantzaza", 2, "loja_zamora", "VIA ANTIGUA ZAMORA  - LOJA"),
        ("catamayo_yantzaza", 3, "zamora_yantzaza", "VÍA ZAMORA - YANTZAZA"),
    ],
    columns=["corredor", "orden", "grupo", "via_ecu911"],
)


def _fotos(filas):
    """(fecha, vía, estado, observación): como raw/ecu911_vias."""
    return pd.DataFrame(filas, columns=["fecha", "via", "estado", "observaciones"])


@pytest.mark.parametrize(
    ("estado", "obs", "nivel"),
    [
        ("CERRADA", "DESLIZAMIENTO", 3),
        ("HABILITADA CON RESTRICCIÓN VEHICULAR", "", 2),
        ("PARCIALMENTE HABILITADA", "PASO RESTRINGIDO PARA TRANSPORTE PESADO", 2),
        ("PARCIALMENTE HABILITADA", "VARIOS DESLIZAMIENTOS", 1),
        ("SIN NOVEDADES", None, 0),
        ("ESTADO NUEVO", "", 1),  # desconocido: se avisa, no se ignora
    ],
)
def test_nivel_de_cada_tramo(estado, obs, nivel):
    assert nivel_tramo(estado, obs) == nivel


def test_sin_novedades_todo_verde():
    fotos = _fotos([("2026-12-01", None, "SIN NOVEDADES", None)])
    df = alertas_vias_curated.validate(estado_corredores(fotos, CORREDORES))
    assert df["nivel_texto"].tolist() == ["verde"]
    assert df["tramo"].isna().all()


def test_la_alterna_abierta_evita_el_rojo():
    # La vía nueva Loja – Zamora cerrada, pero la antigua abierta: el grupo pasa por la alterna
    fotos = _fotos([("2026-12-01", "ZAMORA - LOJA", "CERRADA", "DERRUMBE")])
    assert estado_corredores(fotos, CORREDORES)["nivel"].tolist() == [0]


def test_las_dos_cerradas_y_el_doble_espacio():
    fotos = _fotos(
        [
            ("2026-12-01", "ZAMORA - LOJA", "CERRADA", "DERRUMBE"),
            # El catálogo del ECU911 trae doble espacio; la foto puede venir con uno solo
            ("2026-12-01", "VIA ANTIGUA ZAMORA - LOJA", "CERRADA", "HUNDIMIENTO"),
            ("2026-12-01", "VÍA ZAMORA - YANTZAZA", "PARCIALMENTE HABILITADA", "MAQUINARIA"),
        ]
    )
    fila = estado_corredores(fotos, CORREDORES).iloc[0]
    assert fila["nivel_texto"] == "rojo"
    assert fila["tramo"] in ("ZAMORA - LOJA", "VIA ANTIGUA ZAMORA  - LOJA")


def test_dias_seguidos_en_el_mismo_nivel():
    fotos = _fotos(
        [
            ("2026-12-01", "VÍA ZAMORA - YANTZAZA", "PARCIALMENTE HABILITADA", ""),
            ("2026-12-02", "VÍA ZAMORA - YANTZAZA", "CERRADA", ""),
            ("2026-12-03", "VÍA ZAMORA - YANTZAZA", "CERRADA", ""),
            ("2026-12-05", "VÍA ZAMORA - YANTZAZA", "CERRADA", ""),  # el 4 no hubo foto
        ]
    )
    df = estado_corredores(fotos, CORREDORES)
    assert df["nivel_texto"].tolist() == ["amarillo", "rojo", "rojo", "rojo"]
    assert df["dias_en_nivel"].tolist() == [1, 1, 2, 3]


def test_resumen_mensual_hasta_el_periodo():
    fotos = _fotos(
        [
            ("2026-11-29", "VÍA ZAMORA - YANTZAZA", "CERRADA", ""),
            ("2026-11-30", "CATAMAYO - VIA LOJA", "PARCIALMENTE HABILITADA", ""),
            ("2026-12-01", "VÍA ZAMORA - YANTZAZA", "CERRADA", ""),
        ]
    )
    mensual = vias_mensual_curated.validate(
        vias_mensual(estado_corredores(fotos, CORREDORES), "2026-11-01")
    )
    assert mensual.to_dict("records") == [
        {
            "mes": pd.Timestamp("2026-11-01"),
            "corredor": "catamayo_yantzaza",
            "dias_con_foto": 2,
            "dias_rojo": 1,
            "dias_naranja": 0,
            "dias_amarillo": 1,
        }
    ]


def test_corredores_del_repo():
    # Tres corredores, y la foto sin novedades los deja a todos en verde
    df = estado_corredores(
        _fotos([("2026-12-01", None, "SIN NOVEDADES", None)]), cargar_corredores()
    )
    assert sorted(df["corredor"]) == ["catamayo_yantzaza", "cuenca_catamayo", "guayaquil_catamayo"]
    assert (df["nivel"] == 0).all()
