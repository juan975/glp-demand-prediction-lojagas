# Manual del tablero

Para quienes consultan el pronóstico: hoy, el equipo del proyecto y el área de TI de Lojagas (modo de acompañamiento, ADR-0017).

El tablero muestra cuántas toneladas de GLP se espera vender el mes próximo, por segmento, y qué tan acertados fueron los pronósticos anteriores. Se actualiza solo, el día 2 de cada mes por la mañana.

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

El mes pronosticado, con una fila por segmento (doméstico, industrial y agroindustrial) y el total.

- **Toneladas:** lo que se espera vender en el mes.
- **Error medio esperado:** cuánto se equivocó el sistema, en promedio, cuando pronosticó meses pasados con la misma anticipación. Por ejemplo, ± 1,8 % en el total.
- **Rango esperado:** las toneladas más y menos ese error. Si el total pronosticado es 3.500 t con ± 1,8 %, lo esperable está entre 3.437 y 3.563 t. No es una garantía: algunos meses el error es mayor.
- **Método:** con qué se pronosticó cada segmento. El doméstico usa un modelo que aprende de la historia. El industrial y el agroindustrial usan las ventas del mismo mes del año anterior, ajustadas por los días de venta del mes: con su historia, ningún modelo lo hizo mejor.

- **Método actual:** lo que se vendió el mismo mes del año anterior, que es como Lojagas estima hoy. Aparece al lado para comparar.

**Cuándo se pronostica qué.** El 2 de cada mes el sistema ya tiene cerrado el mes anterior y pronostica el mes siguiente al actual. El 2 de marzo, con las ventas hasta febrero, pronostica abril. Así queda un mes completo para planificar el pedido.

### Seguimiento frente al método actual

Mientras el sistema está en modo de acompañamiento (ADR-0017), Lojagas sigue pidiendo con su método y el tablero compara los dos en cada mes que ya cerró:

- **Error del sistema** y **error del método actual:** cuánto se equivocó cada uno, en promedio, en esos meses. El que tiene el número más bajo acertó más.
- **Sesgo del sistema:** si tiende a pronosticar de más (positivo) o de menos (negativo).
- **Peor mes:** el error más grande del sistema en un solo mes.

Debajo, el tablero dice si el sistema ya cumple los criterios para empezar a usarlo: al menos 6 meses comparados, menos error que el método actual en el total, un sesgo de ± 2 % como máximo y ningún mes con más de 5 % de error. La decisión de empezar a usarlo es de Lojagas.

### Modelo vigente

Qué tan bien funciona el sistema, medido al entrenarlo con más de un año de meses que no había visto:

- **WAPE:** el error medio en toneladas, como porcentaje de lo vendido. Es la medida principal.
- **Mejora sobre el método actual:** cuánto menos error tiene el sistema que pronosticar con las ventas del mismo mes del año anterior. En el total, el sistema se equivoca la mitad.
- **Variables con más peso:** de qué depende más el pronóstico del doméstico (la época del año, los días de venta del mes y las ventas del mismo mes del año anterior).

### Predicho frente a vendido

Cada mes pronosticado por el sistema y por el método actual, junto a lo que realmente se vendió y el error de cada uno. Mientras el mes no termina, lo vendido aparece vacío. Sirve para ver, mes a mes, si el sistema sigue acertando.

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
