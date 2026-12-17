"""El compose del servidor no publica ningún puerto: las tres consolas (Airflow, MLflow y el
tablero) se abren solo por túnel SSH a su IP fija (ADR-0015, ADR-0018). Publicar uno, aunque
sea en 127.0.0.1, lo vuelve alcanzable desde las otras redes de Docker."""

from __future__ import annotations

import ipaddress
from pathlib import Path

import pytest
import yaml

COMPOSE = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
SERVICIOS = COMPOSE["services"]

# Destinos del túnel, como los escriben los manuales (docs/operacion/02-instalacion.md)
TUNEL = {
    "airflow-apiserver": ("lojagas_net", "172.30.0.11"),
    "mlflow": ("lojagas_net", "172.30.0.10"),
    "interfaz": ("interfaz_net", "172.31.0.12"),
}


@pytest.mark.parametrize("servicio", sorted(SERVICIOS))
def test_ningun_servicio_publica_puertos(servicio):
    assert "ports" not in SERVICIOS[servicio], f"{servicio} publica puertos en el servidor"


@pytest.mark.parametrize(("servicio", "red", "ip"), [(s, *d) for s, d in TUNEL.items()])
def test_ip_fija_dentro_de_su_red(servicio, red, ip):
    asignada = SERVICIOS[servicio]["networks"][red]["ipv4_address"]
    subred = COMPOSE["networks"][red]["ipam"]["config"][0]["subnet"]
    assert asignada == ip
    assert ipaddress.ip_address(ip) in ipaddress.ip_network(subred)


def test_la_interfaz_sigue_sola_en_su_red():
    """El tablero no tiene ruta hacia PostgreSQL, MLflow ni el proxy (ADR-0011)."""
    con_interfaz_net = [
        s for s, cfg in SERVICIOS.items() if "interfaz_net" in (cfg.get("networks") or [])
    ]
    assert con_interfaz_net == ["interfaz"]


def test_las_redes_de_docker_no_chocan_con_la_red_de_lojagas():
    """La administración entra desde 192.168.1.0/24: ninguna red de Docker puede solaparse."""
    lan = ipaddress.ip_network("192.168.1.0/24")
    for red, cfg in COMPOSE["networks"].items():
        for bloque in (cfg.get("ipam") or {}).get("config", []):
            assert not ipaddress.ip_network(bloque["subnet"]).overlaps(lan), red
