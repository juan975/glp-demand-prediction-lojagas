"""Entrypoint `lojagas <subcomando>`. Es lo único que Airflow invoca en los contenedores.

Cada subcomando corresponde a un artefacto del diagrama de despliegue:
    Contenedor Ingesta        → ingesta-odoo, ingesta-externas   (ingesta.py)
                              → ingesta-vias (diario)            (ingesta.py)
    Contenedor Procesamiento  → curacion                         (curacion.py)
                              → ingenieria-caracteristicas       (ingenieria_caracteristicas.py)
    Contenedor ML             → entrenar                         (pipeline_entrenamiento.py)
                              → evaluar                          (evaluacion.py)
                              → predecir                         (predictor.py)
                              → generar-reportes                 (generar_reportes.py)
"""

from __future__ import annotations

import argparse
import json
from datetime import date


def _ingesta_odoo(cfg, a):
    from lojagas.ingesta.ingesta import ejecutar_odoo

    return ejecutar_odoo(cfg, a.periodo)


def _ingesta_externas(cfg, a):
    from lojagas.ingesta.ingesta import ejecutar_externas

    return ejecutar_externas(cfg, a.periodo)


def _ingesta_vias(cfg, a):
    from lojagas.ingesta.ingesta import ejecutar_vias

    return ejecutar_vias(cfg)


def _curacion(cfg, a):
    from lojagas.procesamiento.curacion import ejecutar

    return ejecutar(cfg, a.periodo)


def _ingenieria(cfg, a):
    from lojagas.procesamiento.ingenieria_caracteristicas import ejecutar

    return ejecutar(cfg)


def _entrenar(cfg, a):
    from lojagas.ml.pipeline_entrenamiento import ejecutar

    # La fecha del DAG decide hasta qué mes tienen que llegar los datos; sin ella, hoy
    return ejecutar(cfg, date.fromisoformat(a.fecha_ejecucion) if a.fecha_ejecucion else None)


def _evaluar(cfg, a):
    from lojagas.ml.evaluacion import ejecutar

    return ejecutar(cfg)


def _predecir(cfg, a):
    from lojagas.ml.predictor import ejecutar

    return ejecutar(cfg, a.periodo)


def _reportes(cfg, a):
    from lojagas.ml.generar_reportes import ejecutar

    return ejecutar(cfg, a.periodo)


# Importaciones diferidas: cada imagen Docker solo instala las dependencias de su contenedor.
# El tercer valor indica si el subcomando necesita saber qué mes procesa.
SUBCOMANDOS = {
    "ingesta-odoo": ("Odoo API → Raw", _ingesta_odoo, True),
    "ingesta-externas": ("Fuentes externas → Raw", _ingesta_externas, True),
    # Diario y sin mes: guarda el estado de vías de hoy (el servicio no tiene historial)
    "ingesta-vias": ("Estado de vías ECU911 (foto del día) → Raw", _ingesta_vias, False),
    "curacion": ("Raw → Curated", _curacion, True),
    "ingenieria-caracteristicas": ("Curated → Feature", _ingenieria, False),
    "entrenar": ("Walk-forward de candidatos → MLflow Tracking", _entrenar, False),
    "evaluar": ("Selección + SHAP → Model Registry (alias candidato)", _evaluar, False),
    "predecir": ("Model Registry → zona Predicciones (y tablas de los tableros)", _predecir, True),
    "generar-reportes": ("Predicciones → Excel/PDF en reportes/", _reportes, True),
}


def _resolver_periodo(args) -> str | None:
    from lojagas.comun.periodos import ultimo_mes_cerrado, validar_periodo

    if args.fecha_ejecucion is not None:
        return ultimo_mes_cerrado(date.fromisoformat(args.fecha_ejecucion)).isoformat()
    if args.periodo is not None:
        return validar_periodo(args.periodo).isoformat()
    return None


def main(argv: list[str] | None = None) -> int:
    from lojagas.comun.config import cargar

    parser = argparse.ArgumentParser(prog="lojagas")
    sub = parser.add_subparsers(dest="comando", required=True)
    for nombre, (ayuda, _, _) in SUBCOMANDOS.items():
        p = sub.add_parser(nombre, help=ayuda)
        cuando = p.add_mutually_exclusive_group()
        cuando.add_argument(
            "--fecha-ejecucion",
            help="Día en que corre el DAG (YYYY-MM-DD); procesa el mes anterior",
        )
        cuando.add_argument("--periodo", help="Último mes cerrado, para reprocesar (YYYY-MM-01)")
    args = parser.parse_args(argv)

    try:
        args.periodo = _resolver_periodo(args)
    except ValueError as e:
        parser.error(str(e))
    if SUBCOMANDOS[args.comando][2] and args.periodo is None:
        parser.error(f"'{args.comando}' necesita --fecha-ejecucion o --periodo")

    resultado = SUBCOMANDOS[args.comando][1](cargar(), args)
    # Airflow muestra esta línea en el log: versiones Delta escritas → linaje
    print(json.dumps({"comando": args.comando, "resultado": resultado}, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
