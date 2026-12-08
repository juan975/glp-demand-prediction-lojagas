"""Carga el histórico de ventas de Odoo en la zona Raw (una vez, o para rehacerlo).

La corrida mensual solo baja los últimos tres meses. Esto baja un rango completo por la API
de datasets de Lojagas, en tramos de 12 meses, y reemplaza cada mes en Raw:

    uv run --env-file .env python scripts/historico_odoo.py --desde 2023-01-01 --hasta 2026-11-01

Necesita ODOO_URL, ODOO_API_KEY (la key `lgml_` que entrega Lojagas) y LOJAGAS_LAKEHOUSE en
el entorno. Solo imprime meses y versiones Delta: ninguna fila del dataset (trae datos de
clientes).
"""

from __future__ import annotations

import argparse
import json
import logging

from lojagas.comun.config import cargar
from lojagas.comun.periodos import validar_periodo
from lojagas.ingesta.ingesta import ejecutar_odoo_rango


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--desde", required=True, help="Primer mes (YYYY-MM-01)")
    parser.add_argument("--hasta", required=True, help="Último mes (YYYY-MM-01)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    desde = validar_periodo(args.desde).isoformat()
    hasta = validar_periodo(args.hasta).isoformat()
    versiones = ejecutar_odoo_rango(cargar(), desde, hasta)
    print(json.dumps(versiones, indent=1))


if __name__ == "__main__":
    main()
