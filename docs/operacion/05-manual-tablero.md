# Manual del tablero

Para quienes consultan el pronóstico: hoy, el equipo del proyecto y el área de TI de Lojagas (modo de acompañamiento, ADR-0017).

El tablero muestra cuántas toneladas de GLP se espera vender el mes próximo, por segmento, cómo vienen las ventas desde enero de 2023 y qué tan acertados fueron los pronósticos anteriores. Se actualiza solo, el día 2 de cada mes por la mañana. Se ve en modo claro u oscuro, según la configuración del computador, y también en el celular.

## Cómo entrar

El tablero no está publicado en la red: se abre por un túnel SSH al servidor (ADR-0018). En una ventana de PowerShell (o una terminal), con la cuenta SSH del servidor:

```
ssh -N -L 8000:172.31.0.12:8000 <usuario>@<IP del servidor>
```

Mientras esa ventana esté abierta, en el navegador:

**`http://localhost:8000`**

Al cerrar la ventana, el tablero deja de abrir. Si en ese computador corre Docker Desktop con el sistema de desarrollo, `localhost:8000` ya está ocupado: se usa otro puerto, por ejemplo `-L 18000:172.31.0.12:8000` y `http://localhost:18000`. Sin cuenta SSH en el servidor no se llega a él, desde ninguna red. Es a propósito.

## Qué muestra

### Pronóstico

Arriba, en grande, el total pronosticado para el mes, con el rango esperado y cuánto difiere del método manual (lo vendido el mismo mes del año anterior). Al lado, la cifra de cada segmento.

### Indicadores

- **Ventas de los últimos 12 meses:** toneladas vendidas en el último año cerrado y cuánto cambiaron frente a los 12 meses anteriores.
- **Último mes cerrado:** lo vendido el último mes completo y su cambio frente al mismo mes del año anterior.
- **Error del sistema:** el error medio del modelo vigente en su validación (WAPE del total), cuánto menos error tiene que el método manual y el error del método manual en esos mismos meses.
- **Seguimiento:** cuántos meses cerrados se compararon ya con el método manual, de los 6 que pide el criterio para empezar a usarlo.

### Ventas y pronóstico

La gráfica principal. Muestra lo vendido cada mes desde enero de 2023, lo que pronosticó el sistema y lo que habría pronosticado el método manual, y al final el mes pronosticado con su rango esperado. Arriba están los filtros:

- **Segmento:** el total o un segmento. Cada segmento tiene su propia escala, porque el doméstico es cerca del 95 % de las ventas y, en una misma escala, el industrial y el agroindustrial se verían como una línea plana.
- **Meses o Años.** En *Años*, una barra por año con lo vendido y el cambio frente al año anterior. El año en curso aparece con borde punteado y solo con los meses ya cerrados, y se compara con esos mismos meses del año anterior: así no parece una caída por estar incompleto. El sistema no hace un pronóstico anual, así que esta vista muestra solo lo vendido.
- **Período** (solo en *Meses*): los últimos 3 o 12 meses, o toda la historia. Siempre incluye el mes pronosticado.

- La zona sombreada son los meses que el sistema ya pronosticó y se pueden comparar con lo vendido: los de la validación del modelo vigente (pronosticados con dos meses de anticipación, como en la operación) y, desde que se despliega, los de cada corrida mensual.
- Al pasar el cursor, o al recorrer la gráfica con las flechas del teclado, aparece cada mes con sus cifras y el error de cada método.

Debajo, **Error de cada mes medido**: dos barras por mes, el error del sistema y el del método manual, en % de lo vendido. Más bajo es mejor. Arriba a la derecha está el error medio de cada uno en esos meses.

### Comparar períodos

Debajo de la gráfica principal. Cada comparación tiene sus propios filtros:

- **Series:** vendido, sistema y método manual, con los mismos colores y trazos de la gráfica principal. Se activan o quitan con un clic; al menos una queda marcada.
- **Años:** se marcan los que se quieren ver. Con **Mes** en *Todos los meses*, cada año se dibuja de enero a diciembre, uno encima de otro: el más reciente de los elegidos con el color pleno, los anteriores más tenues, y el año rotulado al final de cada línea. Por ejemplo, marcando 2025 y 2026 se ve si el invierno de 2026 vendió más que el de 2025 y qué método acertó más en esos meses. Debajo, una frase resume lo vendido en los dos últimos años elegidos (en los meses que ambos tienen cerrados) y el error de cada método en el último año.
- **Mes:** al elegir uno, por ejemplo marzo, cada año tiene una barra por serie: lo vendido, lo que pronosticó el sistema y el método manual. Debajo del año va el cambio de lo vendido frente al año anterior elegido. Al pasar el cursor aparece el error de cada método ese mes.
- **Segmento:** el total o un segmento, como en la gráfica principal.

El sistema y el método manual solo tienen cifras en los meses que el sistema pronosticó (la validación del modelo vigente y, desde que se despliega, cada corrida mensual). Un mes que todavía no cierra muestra el pronóstico, con un anillo en la línea o la barra punteada, y la marca «pron.».

Con **Añadir comparación** se agrega otra debajo, hasta cuatro, y la **×** la quita. Los filtros y las comparaciones quedan en la dirección de la página: copiar el enlace (por ejemplo, `http://localhost:8000/#vista=anos&comparar=total.2025-2026.0.vsm`) abre el tablero tal como se estaba viendo.

El sistema trabaja por meses: no hay días ni semanas, porque el tablero solo recibe totales mensuales por segmento (ADR-0012).

### Segmentos

Una tarjeta por segmento con lo vendido en los últimos 12 meses, su participación en el total, el cambio frente al año anterior, la forma de las ventas en los últimos dos años y su pronóstico del mes.

### Pronóstico en detalle

La tabla del mes pronosticado, con una fila por segmento (doméstico, industrial y agroindustrial) y el total.

- **Toneladas:** lo que se espera vender en el mes.
- **Error medio esperado:** cuánto se equivocó el sistema, en promedio, cuando pronosticó meses pasados con la misma anticipación. Por ejemplo, ± 1,8 % en el total.
- **Rango esperado:** las toneladas más y menos ese error. Si el total pronosticado es 3.500 t con ± 1,8 %, lo esperable está entre 3.437 y 3.563 t. No es una garantía: algunos meses el error es mayor.
- **Método:** con qué se pronosticó cada segmento. El doméstico usa un modelo que aprende de la historia. El industrial y el agroindustrial usan las ventas del mismo mes del año anterior, ajustadas por los días de venta del mes: con su historia, ningún modelo lo hizo mejor.

- **Método manual:** lo que se vendió el mismo mes del año anterior, que es como Lojagas estima hoy. Aparece al lado para comparar.

**Cuándo se pronostica qué.** El 2 de cada mes el sistema ya tiene cerrado el mes anterior y pronostica el mes siguiente al actual. El 2 de marzo, con las ventas hasta febrero, pronostica abril. Así queda un mes completo para planificar el pedido.

### Seguimiento frente al método manual

Mientras el sistema está en modo de acompañamiento (ADR-0017), Lojagas sigue pidiendo con su método y el tablero compara los dos en cada mes que ya cerró:

- **Error del sistema** y **error del método manual:** cuánto se equivocó cada uno, en promedio, en esos meses. El que tiene el número más bajo acertó más.
- **Sesgo del sistema:** si tiende a pronosticar de más (positivo) o de menos (negativo).
- **Peor mes:** el error más grande del sistema en un solo mes.

Debajo, la lista de los criterios para empezar a usarlo, marcados cuando se cumplen: al menos 6 meses comparados, menos error que el método manual en el total, un sesgo de ± 2 % como máximo y ningún mes con más de 5 % de error. La decisión de empezar a usarlo es de Lojagas.

### Modelo vigente

Qué tan bien funciona el sistema, medido al entrenarlo con más de un año de meses que no había visto:

- **WAPE:** el error medio en toneladas, como porcentaje de lo vendido. Es la medida principal.
- **Mejora sobre el método manual:** cuánto menos error tiene el sistema que pronosticar con las ventas del mismo mes del año anterior. En el total, el sistema se equivoca la mitad.
- **Variables con más peso:** de qué depende más el pronóstico del doméstico (la época del año, los días de venta del mes y las ventas del mismo mes del año anterior).

### Predicho frente a vendido

Al final, plegada (se abre con un clic). Cada mes pronosticado en producción por el sistema y por el método manual, junto a lo que realmente se vendió y el error de cada uno. Mientras el mes no termina, lo vendido aparece vacío. Sirve para ver, mes a mes, si el sistema sigue acertando.

## Reportes

En **Reportes** están, para cada mes pronosticado, un Excel y un PDF para descargar:

- **PDF:** una página con el pronóstico, el error esperado y las variables con más peso, lista para imprimir o enviar.
- **Excel:** las mismas cifras en hojas filtrables (*Pronostico*, *Historico*, *Metricas* e *Importancia*), para cruzarlas con otras planillas.

## Límites que conviene tener presentes

- **El agroindustrial es el segmento menos predecible:** su error medio ronda el 20 %. Depende de cosechas y de pocos clientes grandes. Conviene leerlo como un orden de magnitud y cruzarlo con lo que planificación sabe de esos clientes.
- **El sistema solo conoce lo que pasó.** Un cambio que no tiene antecedentes en la historia (un cliente grande nuevo, un cambio de precio o de subsidio, un corte de vías prolongado) no está en el pronóstico.
- **El total anual** se obtiene sumando los pronósticos mensuales. No hay un pronóstico anual aparte.
- **Todo está agregado por segmento y por mes.** El tablero no muestra clientes.

## Si algo no se ve bien

- El tablero dice "Todavía no hay predicciones publicadas" o muestra un mes viejo después del día 3: avisar al administrador del sistema.
- Un mes vendido muy distinto de lo pronosticado: avisar también. Puede ser un cambio real de la demanda o un problema en los datos, y vale la pena revisarlo.
