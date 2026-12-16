# 0005 — Ingesta de Odoo por API

**Estado:** Aceptado (dic 2026). Lojagas implementó la opción B.

## Contexto
Odoo está en la nube y Lojagas pidió que la ingesta sea por API. El diccionario `ventas_ml_dataset.md` se construyó con SQL directo sobre PostgreSQL. Esa consulta une modelos estándar (`account.move.line`, `res.partner`, `product.product`, `sale.order`) con modelos propios (`despacho_granelero`, `consumption_spreadsheet`, `loj_turns`, `remission_guide`).

Odoo 19 depreca XML-RPC y JSON-RPC (`/xmlrpc`, `/xmlrpc/2`, `/jsonrpc`) en favor de la API JSON-2, que autentica con una API key en un header bearer. Se eliminan en Odoo Online 21.1 (invierno de 2027) y en self-hosted u Odoo.sh con Odoo 22.

## Opciones
| | A. JSON-2 modelo por modelo | B. Endpoint o vista del lado de Odoo | C. Exportación programada (CSV/SFTP) |
|---|---|---|---|
| Esfuerzo propio | Alto: replicar todos los joins | Bajo | Bajo |
| Dependencia de Lojagas | Solo una API key | Desarrollo en su Odoo | Configurar el job |
| Fidelidad al diccionario | Riesgo de diferencias | Total | Total |
| Vida útil | Larga | Larga | Media |

## Preguntas para Lojagas
1. ¿Qué versión de Odoo usan y en qué hosting (Online, Odoo.sh o un tercero)?
2. ¿Pueden exponer un endpoint o una vista con la consulta del dataset (opción B)?
3. ¿Qué límites de tasa y paginación tiene su instancia?

## Decisión
**B.** Lojagas expuso en su Odoo (`lojagasv17.odoo.com`) una API de datasets de solo lectura que devuelve en CSV el dataset ya armado del lado del servidor:

- `GET /lojagas/ml/dataset/ventas` y `GET /lojagas/ml/dataset/compras`, con `fecha_desde` y `fecha_hasta` (fecha de factura, los dos extremos incluidos).
- Token Bearer propio de la API (prefijo `lgml_`), con alcance ventas, compras o ambos. Lo entrega y lo revoca Lojagas. No sirven las API keys de usuario de Odoo, así que la deprecación de XML-RPC y JSON-RPC deja de afectar a la ingesta.
- Máximo 12 meses calendario por petición. Con `Accept-Encoding: gzip` llega unas 10 veces más chico.
- Errores 500 o 503 cuando la consulta pasa su tiempo límite: hay que pedir un rango menor.

Implementación en `src/lojagas/ingesta/odoo_api.py`:

- La corrida mensual baja el último mes cerrado y los dos anteriores, y reemplaza cada mes en Raw. Así entran las notas de crédito y las facturas publicadas tarde con fecha de un mes ya procesado.
- Un 500 o 503 parte el rango en dos y vuelve a pedir. Un 401 o 403 detiene la corrida sin reintentar.
- Raw guarda el CSV como texto, salvo los identificadores y las cantidades: el esquema Delta no cambia cuando una columna llega vacía en un mes.
- Si la API deja de traer una columna que usa Procesamiento (`linea_id`, `fecha_factura`, `move_type`, `categoria`, `kg_glp`), la ingesta se detiene con ese nombre.
- `scripts/historico_odoo.py` carga el histórico completo, en tramos de 12 meses.

## Consecuencias
- La fidelidad al diccionario `ventas_ml_dataset.md` depende de que Lojagas mantenga el endpoint. El documento de la API dice 157 columnas; el diccionario, unas 170. Lo que importa son las columnas que pasan la lista blanca de `anonimizacion.py`.
- `ODOO_DB` ya no se usa: se quitó del compose, de `dags/_comun.py` y de `comun/config.py` (dic 2026).
- El dataset de compras queda disponible (`extraer_compras`), pero todavía no se guarda en Raw.
