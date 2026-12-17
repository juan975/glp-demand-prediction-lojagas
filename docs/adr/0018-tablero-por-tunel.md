# 0018 — El tablero se abre por túnel SSH, como Airflow y MLflow

**Estado:** Aceptado (dic 2026). Reemplaza, en el ADR-0012, el acceso al tablero por la red interna restringido por cortafuegos.

## Contexto
El ADR-0012 publicaba el tablero en la IP interna del servidor (puerto 8000), sin autenticación. El acceso quedaba restringido a la subred de planificación por una regla del cortafuegos, en la cadena `DOCKER-USER`, porque Docker publica sus puertos saltándose `ufw`.

En la instalación (17 dic 2026), el área de TI de Lojagas decidió que el tablero se consulte igual que Airflow y MLflow: solo por túnel SSH. El sistema arranca en modo de acompañamiento (ADR-0017), así que por ahora lo consultan el equipo del proyecto y TI, no el área de planificación.

## Decisión
El contenedor de la interfaz **no publica ningún puerto**. Tiene una IP fija, `172.31.0.12`, en su red propia (`interfaz_net`, `172.31.0.0/24`), y se abre con un túnel SSH a esa IP, en el mismo comando que las otras dos consolas:

```
ssh -L 8080:172.30.0.11:8080 -L 5000:172.30.0.10:5000 -L 8000:172.31.0.12:8000 <usuario>@<IP del servidor>
```

Con el túnel abierto, el tablero queda en `http://localhost:8000`. En desarrollo, `compose.dev.yml` lo publica en `127.0.0.1:8000`, como a Airflow y MLflow, porque Docker Desktop no deja llegar a las IP de los contenedores.

## Alternativas descartadas
- **Mantener el ADR-0012** (puerto en la red interna y regla de cortafuegos). Funciona, pero depende de una regla de iptables que alguien tiene que mantener y de que las IP de planificación no cambien. TI prefirió no abrir puertos.
- **Publicar en `127.0.0.1`.** También obliga a usar túnel, pero un puerto publicado es alcanzable desde las otras redes de Docker (ADR-0015). Una IP fija sin puerto es lo mismo que ya hacen Airflow y MLflow.

## Consecuencias
- Fuera del servidor nadie llega al tablero sin una cuenta SSH. Ya no hacen falta la regla de `DOCKER-USER` ni la lista de IP de planificación.
- El aislamiento del ADR-0011 no cambia: la interfaz sigue sola en su red, sin ruta hacia PostgreSQL, MLflow ni el proxy, y solo monta predicciones y reportes, de solo lectura.
- Quien consulte el tablero necesita acceso SSH. Para el equipo del proyecto y TI, es su cuenta de administración. Si planificación lo necesita, no se le da esa cuenta (está en el grupo `docker`, que controla todo el servidor). Se crea un usuario que solo sirve para el túnel: sin terminal y con `PermitOpen 172.31.0.12:8000`.
- `172.31.0.0/24` no puede coincidir con una red desde la que se administre el servidor; hoy se administra desde `192.168.1.0/24`. Una prueba del compose lo exige.
- La condición del ADR-0012 sigue valiendo: nada a nivel de cliente sale por el tablero ni por los reportes.
