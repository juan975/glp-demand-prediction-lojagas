# 0007 — Política de promoción de modelos

**Estado:** Propuesto (dic 2026). Se acepta cuando el equipo y Lojagas confirmen quién promueve después de la entrega.

## Contexto
El DAG `reentrenamiento` corre el 5 de enero y el 5 de julio. `evaluacion.py` registra una versión nueva en el Model Registry, con alias `candidato`, solo si la configuración congelada supera al estacional ingenuo en el WAPE del total (criterio de éxito, I-13). `predictor.py` predice con la versión que tenga el alias `produccion`.

La configuración está congelada (notebook 17): cada reentrenamiento es el mismo método con seis meses más de datos. Lo que puede salir mal no es el método, sino los datos: un mes cargado a medias, un cambio de definición en Odoo como el de `canal_venta` en 2025 o una imagen construida con código sin commit. El walk-forward detecta parte de eso, pero no todo.

## Decisión
La promoción es **manual**. La hace el administrador del sistema entre el reentrenamiento (día 5) y la corrida mensual siguiente (día 2 del mes siguiente), en la interfaz de MLflow (por túnel SSH, ADR-0015), después de revisar cuatro cosas en la corrida de reentrenamiento:

1. **Terminó y superó al estacional ingenuo** (etiqueta `supera_estacional_ingenuo = True`). Si no lo superó, `evaluacion.py` no registra versión: no hay nada que promover. Se mantiene la vigente y se abre un issue con el hallazgo.
2. **Se entrenó con los datos y el código correctos:** el parámetro `datos_hasta` es el último mes cerrado y la etiqueta `imagen_tag` es la versión desplegada, sin `-dirty`.
3. **El doméstico, el único segmento con un modelo que aprende, supera al estacional ingenuo** (`congelada.domestico.wape` < `estacional_ingenuo.domestico.wape`).
4. **El WAPE del total no empeora más de un 25 %** frente al de la versión en producción (por ejemplo, de 1,84 % a más de 2,30 %). Las dos versiones se midieron sobre meses de prueba distintos, así que no es una comparación pareada: es una alarma contra un reentrenamiento roto, no un criterio de mejora.

Si las cuatro se cumplen, se mueve el alias `produccion` a la versión nueva y se anota en la descripción de esa versión quién la promovió y cuándo.

**Vuelta atrás:** se mueve el alias `produccion` a la versión anterior. MLflow conserva todas las versiones, y la tabla `demanda_mensual` guarda la versión del modelo de cada pronóstico, así que un mes predicho con otra versión sigue siendo rastreable.

## Alternativas descartadas
- **Promoción automática** (`evaluacion.py` mueve el alias si se cumple el criterio de éxito). Ahorra un paso dos veces al año, pero un problema de datos que no rompa el criterio pasaría a producción sin que nadie lo mire. Revisar cuatro valores cuesta minutos.
- **Exigir una prueba pareada (Wilcoxon) entre la versión nueva y la vigente.** Con seis meses nuevos no tiene potencia: casi nunca rechazaría, y no detecta lo que importa aquí, que es un reentrenamiento roto.

## Consecuencias
- Si nadie promueve, la corrida del día 2 usa la versión anterior y no se detiene. El tablero y el PDF muestran la versión y la fecha de entrenamiento, así que se nota.
- En el primer despliegue no hay versión en producción: `predecir` falla hasta la primera promoción. Es a propósito, porque el primer modelo también se revisa.
- Tras la entrega, promueve el administrador de Lojagas, que es quien tiene el túnel SSH. El manual de operación tiene que incluir esta lista.
- Si algún día el monitoreo (ADR-0008, pendiente) dispara reentrenamientos fuera del calendario, esta política se aplica igual.
