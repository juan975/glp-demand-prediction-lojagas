# Model card — Predicción de demanda de GLP (Lojagas)

Formato de *model card* (Mitchell et al., 2019), organizado según los componentes de un sistema de ML que define ISO/IEC 23053:2022. La norma es un marco conceptual: no exige una model card, pero da el vocabulario para describir el modelo (sección 3.4.6 del TIC). Se completa a medida que avanza CRISP-DM. **Cada cambio de target, features o métricas actualiza este archivo en el mismo PR.**

## 1. Uso previsto
- **Usuarios:** planificación comercial de Lojagas.
- **Decisión que apoya:** volumen mensual a solicitar a Petroecuador por segmento.
- **Fuera de alcance:** predicción por cliente individual, horizontes mayores a 2 meses (ADR-0014) y zonas fuera de Loja y Zamora Chinchipe.

## 2. Target
- Volumen físico de GLP en **toneladas** por mes y segmento (no USD).
- Fuente: `kg_glp` de las líneas de factura publicadas; las notas de crédito restan.
- Regla de segmentos: `referencias/mapa_segmentos.csv` (versión: _[commit]_). Provisional, por categoría de producto: doméstico, industrial y agroindustrial; la venta de envases de cilindro (≈ 0,75 % de los kg) se excluye porque no es gas. Pendiente de I-04.
- Solo meses cerrados: la curación descarta lo posterior al último mes cerrado, para que un mes en curso o una exportación cortada no parezcan una caída de la demanda.
- Anual = suma de las predicciones mensuales. No es un modelo aparte.

## 3. Datos
| Fuente | Periodo | Granularidad | `delta_version` | Disponible al predecir |
|---|---|---|---|---|
| Odoo (facturas) | 2023-01 → | línea de factura | | t−1 |
| Calendario de eventos | | día | git | t (se conoce de antemano) |
| INAMHI | | mes | | _[verificar latencia]_ |

## 4. Candidatos y protocolo
- **Horizonte provisional de 2**, sujeto al ADR-0014: el sistema corre el día 2 del mes M con datos cerrados hasta M−1 y predice M+1 (el 2 de noviembre predice diciembre). Ninguna feature usa un mes posterior a M−1: los rezagos empiezan en t−2 y las medias móviles se desplazan dos meses.
- Baselines: ingenuo (t−2, el último mes cerrado) y estacional ingenuo (t−12, el método actual de Lojagas).
- Candidatos explorados (notebooks 05 y 06): Lasso, Ridge, Elastic Net, Random Forest, XGBoost y LightGBM, en toneladas y en escala relativa, con un modelo conjunto o uno por segmento. La LSTM queda como trabajo futuro.
- **Configuración congelada** (notebook 17, `ml/modelos/por_segmento.py`): el doméstico con la configuración A (Elastic Net por segmento sobre la escala relativa: rezagos 2, 3 y 12, media de 3 meses, días de venta y estacionalidad, divididos por la media de los últimos 12 meses cerrados); el industrial y el agroindustrial con el estacional ingenuo ajustado por días de venta. Ninguna variable externa (configuración B) cumplió la regla de adopción.
- Walk-forward con ventana expansiva, mínimo 12 meses de entrenamiento y un mes de separación entre entrenamiento y prueba: para evaluar diciembre se entrena hasta octubre. Con ventana expansiva, el mínimo solo decide desde qué mes se evalúa (notebook 19).
- **Criterio de éxito:** menor WAPE que el estacional ingenuo, calculado sobre el total mensual de los tres segmentos y sobre todos los meses de prueba juntos; se reporta la mejora relativa. El MAPE < 10 % del documento se informa pero no decide (issue I-13): el estacional ingenuo ya da entre 3,5 % y 3,7 % sobre la serie total.
- **Reentrenamiento semestral** (5 de enero y 5 de julio). Simulado sobre los mismos meses, no empeora el error frente a reentrenar cada mes (total 1,68 % frente a 1,75 %, 13 meses).
- Dos configuraciones con las mismas particiones, algoritmos y presupuesto de búsqueda: **A**, solo variables derivadas del histórico de ventas, y **B**, A más las fuentes contextuales. La comparación pareada por fold y por segmento responde la pregunta de investigación.
- Hiperparámetros con Optuna **dentro** de cada fold (validación anidada).

## 5. Resultados
Walk-forward con el corte de datos del 13 de noviembre de 2026: 19 meses de prueba (marzo de 2025 a septiembre de 2026), horizonte 2. Los reproduce `ml/pipeline_entrenamiento.py` con el código de producción. Se actualizan con la corrida oficial en la plataforma.

| Segmento | Modelo | WAPE (%) | Mejora sobre el estacional ingenuo (%) | MAPE (%) | MAE (t) | RMSE (t) | R² |
|---|---|---|---|---|---|---|---|
| Total | configuración congelada | 1,84 | 49,6 | 1,81 | 67,8 | 91,8 | 0,68 |
| Total | estacional ingenuo | 3,65 | — | 3,60 | 134,6 | 166,5 | −0,05 |
| Doméstico | A (Elastic Net relativo) | 1,89 | 46,0 | 1,87 | 66,8 | 84,7 | 0,70 |
| Industrial | estacional ajustado por días | 7,12 | 2,9 | 7,08 | 4,8 | 6,4 | −0,16 |
| Agroindustrial | estacional ajustado por días | 21,10 | 3,3 | 21,40 | 16,8 | 20,4 | 0,65 |

El agroindustrial no cumple el MAPE < 10 % del documento con ningún método evaluado (I-13).

## 6. Supuestos y limitaciones
- Aproximadamente 46 meses de historia: la varianza de las métricas entre folds es alta. Se reporta media ± desviación.
- El MAPE se indefine con meses en cero y explota en segmentos de bajo volumen. Se reporta WAPE como métrica principal y MAPE porque lo usa el documento.

## 7. Explicabilidad
SHAP del Elastic Net del doméstico, sobre los últimos 12 meses cerrados (`evaluacion.py`). En un modelo lineal los valores SHAP son exactos (coeficiente por desviación de la media del entrenamiento), así que no se usa la librería. Las cuatro variables del mes del año se suman como «estacionalidad». El Elastic Net deja en cero los rezagos de 2 y 3 meses y la media de 3: el doméstico se explica por la estacionalidad, los días de venta y el mismo mes del año anterior. Los métodos estacionales no tienen variables.

## 8. Versionado
`git_sha`, `imagen_tag` y `delta_version.*` quedan etiquetados en cada corrida de MLflow.
