# 0017 — Modo de acompañamiento antes de usar el sistema para el pedido

**Estado:** Propuesto (dic 2026). Se acepta cuando Lojagas confirme los criterios de salida.

## Contexto
En la validación walk-forward, con datos hasta noviembre de 2026 (21 meses de prueba), el sistema se equivoca menos que el método actual de Lojagas, el mismo mes del año anterior: 2,00 % frente a 3,41 % de WAPE en el total.

Pero su comportamiento cambió en 2026. En el doméstico pasó de pronosticar de menos (2025: sesgo −1,9 %, 9 de 10 meses por debajo) a pronosticar de más (julio a noviembre de 2026: +1,8 %, 4 de 5 meses por encima). En ese mismo período, el método actual quedó casi sin sesgo (−0,5 %). La lectura es que la demanda dejó de crecer y el modelo, cuyo nivel es la media de los últimos 12 meses, tarda en absorberlo.

Con eso, Lojagas decidió no usar todavía el sistema para el pedido. Además, la validación es retrospectiva: mide cómo habría funcionado, no cómo funciona en uso.

## Decisión
El sistema se despliega en **modo de acompañamiento**. Lojagas sigue pidiendo con su método. Cada mes el sistema publica su pronóstico junto al del método actual y, cuando el mes cierra, la comparación con lo vendido: la tabla `seguimiento` de `ml/publicacion.py`, que el tablero muestra. La comparación cuenta solo los meses que el sistema pronosticó en uso, no los de la validación.

**Criterios para empezar a usarlo** (sobre el total, en los meses cerrados desde el despliegue):

1. al menos 6 meses comparados;
2. menos error (WAPE) que el método actual;
3. sesgo entre −2 % y +2 %, para que no pronostique sistemáticamente de más ni de menos;
4. ningún mes con más de 5 % de error.

Cuando se cumplen, el tablero lo dice y Lojagas decide si empieza a usarlo. Si a los 12 meses no se cumplen, se revisa el modelo con el mismo procedimiento de evaluación (walk-forward), empezando por el nivel de 12 meses, que es lo que tarda en absorber los cambios. Los umbrales están en `ml/publicacion.py` (`MESES_MINIMOS`, `SESGO_MAXIMO_PCT`, `PEOR_MES_MAXIMO_PCT`).

## Alternativas descartadas
- **Usarlo ya para el pedido.** El error medio lo respalda, pero el sesgo de los últimos meses no.
- **No desplegarlo hasta tener modelos estables.** Sin meses nuevos no hay forma de saber cuándo lo son: la estabilidad se mide con datos que llegan, no esperando.

## Consecuencias
- La comparación se arma sola cada mes: el área de TI no revisa nada para saber cómo va.
- El método actual queda calculado con la misma regla para todos los meses. Lo que Lojagas pidió de verdad puede diferir (ajustes a mano), y eso no se mide.
- Cuando el sistema se use, la misma tabla sirve de monitoreo (ADR-0008, pendiente): lo que la alarma vigilaría ya se publica.
- Para el Word: es la evaluación en el contexto de uso de DSR. Los resultados del acompañamiento van al capítulo de evaluación.
