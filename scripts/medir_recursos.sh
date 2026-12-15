#!/usr/bin/env bash
# Mide CPU y memoria de todos los contenedores mientras corre un DAG, también los efímeros
# que lanza Airflow (ingesta, procesamiento, ml), que desaparecen al terminar.
#
# Toma una muestra cada INTERVALO segundos hasta Ctrl+C. Entonces imprime el máximo de cada
# contenedor (cada tarea del DAG es uno distinto) y el pico de la suma de todos, que es lo
# que hay que tener libre en el servidor. Una muestra cada 2 segundos puede no ver un pico
# más corto que eso: es una cota inferior.
#
# Uso: scripts/medir_recursos.sh [intervalo_segundos] [archivo.csv]
#   1. en una terminal:  scripts/medir_recursos.sh 2 medicion.csv
#   2. en otra:          lanzar el DAG (p. ej., prediccion_mensual con fecha_ejecucion)
#   3. cuando el DAG termine: Ctrl+C en la primera terminal
set -euo pipefail

INTERVALO="${1:-2}"
SALIDA="${2:-medicion_$(date +%Y%m%d_%H%M).csv}"

echo "hora,contenedor,imagen,cpu_pct,mem_mib" > "$SALIDA"

resumen() {
  echo
  echo "Muestras en $SALIDA"
  awk -F, 'NR > 1 {
      imagen[$2] = $3
      if ($5 > mem[$2]) mem[$2] = $5
      if ($4 > cpu[$2]) cpu[$2] = $4
      total[$1] += $5
    }
    END {
      printf "%-36s %-34s %12s %10s\n", "contenedor", "imagen", "RAM máx MiB", "CPU máx %"
      for (c in mem) printf "%-36s %-34s %12.0f %10.1f\n", c, imagen[c], mem[c], cpu[c]
      for (h in total) if (total[h] > pico) { pico = total[h]; cuando = h }
      printf "\nPico de RAM de todos los contenedores juntos: %.0f MiB (%.1f GiB) a las %s\n",
        pico, pico / 1024, cuando
    }' "$SALIDA"
}
trap 'resumen; exit 0' INT TERM

while true; do
  hora=$(date +%H:%M:%S)
  docker stats --no-stream --format '{{.ID}} {{.Name}} {{.CPUPerc}} {{.MemUsage}}' |
    while read -r id nombre cpu mem _; do
      imagen=$(docker inspect --format '{{.Config.Image}}' "$id" 2>/dev/null || echo terminado)
      # Sin el digest: la imagen del proxy lo lleva fijo y alarga la tabla
      echo "$hora,$nombre,${imagen%@*},${cpu%\%},$mem"
    done |
    # MemUsage viene como "430.3MiB / 7.363GiB": se pasa todo a MiB
    awk -F, -v OFS=, '{
      v = $5; u = v; sub(/[0-9.]+/, "", u); sub(/[A-Za-z]+$/, "", v)
      f = (u == "GiB") ? 1024 : (u == "KiB") ? 1 / 1024 : (u == "B") ? 1 / 1048576 : 1
      print $1, $2, $3, $4, v * f
    }' >> "$SALIDA"
  sleep "$INTERVALO"
done
