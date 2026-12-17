# 0007 — Política de promoción de modelos

**Estado:** Propuesto (dic 2026). Se acepta cuando el equipo y Lojagas lo confirmen.

## Contexto
El DAG `reentrenamiento` corre el 5 de enero y el 5 de julio (configurable). `evaluacion.py` registra una versión nueva en el Model Registry, con alias `candidato`, solo si la configuración congelada supera al estacional ingenuo en el WAPE del total (criterio de éxito, I-13). `predictor.py` predice con la versión que tenga el alias `produccion`.

La configuración está congelada (notebook 17): cada reentrenamiento es el mismo método con seis meses más de datos. Lo que puede salir mal no es el método, sino los datos o la versión del código: un mes cargado a medias, un cambio de definición en Odoo como el de `canal_venta` en 2025, una imagen construida con cambios sin commit.

Una promoción manual obliga a alguien de TI a revisar MLflow dos veces al año, aun cuando todo salió bien. El sistema debe ahorrar trabajo, no sumarlo.

## Decisión
La promoción es **automática**, con cuatro verificaciones. `evaluacion.py` las aplica después de registrar la versión nueva:

1. **Superó al estacional ingenuo** en el WAPE del total. Si no lo superó, no hay versión que promover.
2. **Se entrenó con los datos y el código correctos:** el parámetro `datos_hasta` de la corrida es el último mes de la zona Feature, y la etiqueta `imagen_tag` no termina en `-dirty`.
3. **El doméstico, el único segmento con un modelo que aprende, supera al estacional ingenuo** (`congelada.domestico.wape` < `estacional_ingenuo.domestico.wape`).
4. **El WAPE del total no empeora más de un 25 %** frente al de la versión en producción (por ejemplo, de 1,84 % a más de 2,30 %). Las dos versiones se midieron sobre meses de prueba distintos, así que no es una comparación pareada: es una alarma contra un reentrenamiento roto, no un criterio de mejora. En el primer despliegue no hay versión en producción y esta verificación no aplica.

**Si pasa las cuatro,** el alias `produccion` pasa a la versión nueva y la corrida queda con la etiqueta `promocion = automatica`.

**Si falla alguna,** la versión queda como `candidato`, la producción no cambia y la tarea `evaluacion` termina en rojo con el motivo. Esa es la alarma: solo entonces alguien revisa la corrida y decide. Puede corregir y volver a entrenar, o mover el alias a mano si el motivo no invalida la versión.

**Vuelta atrás:** se mueve el alias `produccion` a la versión anterior. MLflow conserva todas las versiones, y la tabla `demanda_mensual` guarda la versión del modelo de cada pronóstico.

## Alternativas descartadas
- **Promoción manual con lista de verificación** (la primera versión de este ADR). Revisar cuatro valores cuesta minutos, pero obliga a una persona a hacerlo cada semestre aunque todo esté bien. La automatización aplica la misma lista y deja a la persona solo los casos en que algo falló.
- **Elegir automáticamente el mejor método de cada segmento en cada reentrenamiento.** Se simuló sin mirar el futuro (14 meses, oct-2025 a nov-2026). Elegir el de menor error del pasado dio 1,97 % de WAPE en el total, contra 1,82 % del método fijo, y cambió de método 5 o 6 veces en los segmentos chicos. Una regla más exigente dio 2,41 %. Lo que se promueve es la configuración congelada; cambiar de método es otra decisión, con meses nuevos (registro prospectivo).
- **Exigir una prueba pareada (Wilcoxon) entre la versión nueva y la vigente.** Con seis meses nuevos no tiene potencia, y no detecta lo que importa aquí, que es un reentrenamiento roto.

## Consecuencias
- En la operación normal nadie revisa MLflow. TI actúa solo si `evaluacion` termina en rojo.
- En el primer despliegue, el primer reentrenamiento deja el modelo en producción sin paso manual.
- Mientras el sistema esté en modo de acompañamiento (ADR-0017), una promoción no afecta el pedido de Lojagas; cuando se use, la misma regla sigue valiendo.
- La tolerancia del 25 % está en `evaluacion.TOLERANCIA_EMPEORAR`.
- Si el monitoreo (ADR-0008, pendiente) dispara reentrenamientos fuera del calendario, esta política se aplica igual.
