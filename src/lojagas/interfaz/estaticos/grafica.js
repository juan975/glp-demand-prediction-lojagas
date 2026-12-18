// Gráficas del tablero: ventas mensuales con el pronóstico (por meses o por años), error de
// cada mes validado y comparaciones de períodos (años superpuestos, o un mes en cada año).
// SVG a mano, sin librerías: el tablero no carga nada de fuera del servidor (ADR-0011).
// Los datos los deja el servidor en <script id="datos-grafica" type="application/json">.
(() => {
  "use strict";

  const datos = JSON.parse(document.getElementById("datos-grafica")?.textContent || "null");
  if (!datos || !datos.series.length) return;

  const NS = "http://www.w3.org/2000/svg";
  const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  const MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "octubre", "noviembre", "diciembre"];
  const MAX_COMPARACIONES = 4;
  const formato = (v, d = 0) =>
    v == null ? "—" : v.toLocaleString("es-EC", { minimumFractionDigits: d, maximumFractionDigits: d });
  const cambio = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${formato(v, 1)} %`);
  const mesCorto = (m) => `${MESES[+m.slice(5) - 1]} ${m.slice(2, 4)}`;
  const mesLargo = (m) => `${MESES_LARGOS[+m.slice(5) - 1]} ${m.slice(0, 4)}`;
  const error = (p, real) => (p == null || real == null ? null : ((p - real) / real) * 100);
  const variacion = (a, b) => (a == null || b == null || !b ? null : ((a - b) / b) * 100);
  const sinMovimiento = matchMedia("(prefers-reduced-motion: reduce)");
  const nombreSerie = (s) => (s.clave === "total" ? "del total" : `del segmento ${s.nombre.toLowerCase()}`);
  const serieDe = (clave) => datos.series.find((s) => s.clave === clave) || datos.series[0];
  const facil = "cubic-bezier(0.23, 1, 0.32, 1)";

  function el(nombre, atributos = {}, padre) {
    const nodo = document.createElementNS(NS, nombre);
    for (const [k, v] of Object.entries(atributos)) nodo.setAttribute(k, v);
    if (padre) padre.appendChild(nodo);
    return nodo;
  }
  function texto(padre, atributos, contenido) {
    const t = el("text", atributos, padre);
    t.textContent = contenido;
    return t;
  }

  // Marcas de eje "redondas" (1, 2, 2,5 o 5 × 10^n) que cubren [min, max]
  function marcas(min, max, cuantas = 5) {
    const paso0 = (max - min) / cuantas || Math.abs(max) || 1;
    const pot = 10 ** Math.floor(Math.log10(paso0));
    const paso = [1, 2, 2.5, 5, 10].map((f) => f * pot).find((p) => p >= paso0);
    const desde = Math.floor(min / paso) * paso;
    const hasta = Math.ceil(max / paso) * paso;
    const lista = [];
    for (let v = desde; v <= hasta + paso / 2; v += paso) lista.push(+v.toFixed(6));
    return lista.length > 1 ? lista : [desde, desde + paso];
  }

  // Trazo de una serie; los meses sin valor la cortan en vez de unirla con una recta engañosa
  function trazo(puntos, x, y, valor) {
    let d = "";
    let abierto = false;
    puntos.forEach((p, i) => {
      const v = valor(p, i);
      if (v == null) { abierto = false; return; }
      d += `${abierto ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      abierto = true;
    });
    return d;
  }

  // Barra con el extremo de dato redondeado y la base recta
  function barra(padre, x0, ancho, yTope, yBase, clase) {
    const r = Math.min(4, (yBase - yTope) / 2, ancho / 2);
    return el("path", {
      class: clase,
      d: `M${x0},${yBase}V${yTope + r}Q${x0},${yTope} ${x0 + r},${yTope}H${x0 + ancho - r}` +
        `Q${x0 + ancho},${yTope} ${x0 + ancho},${yTope + r}V${yBase}Z`,
    }, padre);
  }

  // En una comparación, cada serie lleva su color de arriba y el año se lee por la intensidad:
  // el más reciente de los elegidos, pleno; los anteriores, más tenues. El rótulo al final de
  // cada línea dice de qué año es.
  const ANOS = [...new Set(datos.series[0].puntos.map((p) => +p.mes.slice(0, 4)))];
  function intensidad(ano, elegidos) {
    const i = elegidos.indexOf(ano);
    return i < 0 ? 0.3 : elegidos.length > 1 ? 0.35 + (0.65 * i) / (elegidos.length - 1) : 1;
  }

  // ---------- Globo (tooltip) compartido por todas las gráficas ----------

  function globo(contenedor) {
    const nodo = document.createElement("div");
    nodo.className = "globo";
    nodo.setAttribute("role", "status");
    contenedor.appendChild(nodo);
    return {
      mostrar(html, px, py) {
        nodo.innerHTML = html;
        const ancho = contenedor.clientWidth;
        const w = nodo.offsetWidth;
        const h = nodo.offsetHeight;
        // Al lado del cursor, del lado que tenga espacio; nunca tapa el punto que se lee
        let left = px + 16;
        if (left + w > ancho) left = px - w - 16;
        left = Math.max(0, left);
        const top = Math.max(0, Math.min(py - h / 2, contenedor.clientHeight - h));
        nodo.style.transform = `translate(${left}px, ${top}px)`;
        nodo.classList.add("visible");
      },
      ocultar() { nodo.classList.remove("visible"); },
    };
  }

  function fila(color, nombre, valor, extra = "") {
    return `<div class="fila"><span class="marca-serie" style="background:var(--serie-${color})"></span>` +
      `<span>${nombre}</span><span class="valor">${valor}${extra}</span></div>`;
  }
  const notaError = (v) => (v == null ? "" : `<span class="error">${cambio(v)}</span>`);

  // Recorrido de una gráfica con el mouse y con las flechas del teclado. `indice(px)` dice qué
  // elemento queda bajo el cursor; `mostrar(i)` y `ocultar()` los da cada dibujo.
  function interaccion(cont, svg, ancho, n, indice, mostrar, ocultar) {
    svg.addEventListener("pointermove", (ev) => {
      const caja = svg.getBoundingClientRect();
      mostrar(Math.max(0, Math.min(n - 1, indice(((ev.clientX - caja.left) / caja.width) * ancho))));
    });
    svg.addEventListener("pointerleave", ocultar);
    cont._teclado = { total: () => n, mostrar, ocultar };
  }
  function teclado(cont) {
    let i = null;
    cont.addEventListener("keydown", (e) => {
      const pasos = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity };
      if (!cont._teclado) return;
      if (e.key === "Escape") { i = null; cont._teclado.ocultar(); return; }
      if (!(e.key in pasos)) return;
      e.preventDefault();
      const n = cont._teclado.total();
      i = i == null ? n - 1 : Math.max(0, Math.min(n - 1, i + pasos[e.key]));
      cont._teclado.mostrar(i);
    });
    cont.addEventListener("blur", () => { i = null; cont._teclado?.ocultar(); });
  }

  // Un cambio de filtro: fundido corto, con un poco de desenfoque para que se lea como una sola
  // transformación y no como dos gráficas superpuestas
  function fundir(svg) {
    svg.animate(
      sinMovimiento.matches
        ? [{ opacity: 0 }, { opacity: 1 }]
        : [{ opacity: 0, filter: "blur(3px)", transform: "translateY(4px)" }, { opacity: 1, filter: "blur(0)", transform: "none" }],
      { duration: 240, easing: facil },
    );
  }
  function colocar(cont, svg, animar) {
    cont.querySelector("svg")?.remove();
    cont.prepend(svg);
    if (animar) fundir(svg);
  }

  // Lo vendido por año: total, meses cerrados y el cambio frente a los mismos meses del año
  // anterior (un año en curso solo se compara con los meses que ya cerraron)
  function porAno(puntos) {
    const anos = new Map();
    for (const p of puntos) {
      if (p.vendido == null) continue;
      const a = +p.mes.slice(0, 4);
      if (!anos.has(a)) anos.set(a, new Map());
      anos.get(a).set(+p.mes.slice(5), p.vendido);
    }
    return [...anos].map(([ano, meses]) => {
      const total = [...meses.values()].reduce((s, v) => s + v, 0);
      const previo = anos.get(ano - 1);
      const comparable = previo && [...meses.keys()].every((m) => previo.has(m))
        ? [...meses.keys()].reduce((s, m) => s + previo.get(m), 0)
        : null;
      const lista = [...meses.keys()].sort((a, b) => a - b);
      return {
        ano, total, meses: lista, completo: lista.length === 12,
        rango: `${MESES[lista[0] - 1]}–${MESES[lista[lista.length - 1] - 1]}`,
        cambio: variacion(total, comparable), previo: comparable,
      };
    });
  }

  // ======================================================================================
  // Gráfica principal
  // ======================================================================================

  const contVentas = document.getElementById("grafica-ventas");
  const contError = document.getElementById("grafica-error");
  const globoVentas = globo(contVentas);
  const globoError = contError ? globo(contError) : null;
  const estado = { segmento: datos.series[0].clave, vista: "meses", ventana: 0 };
  let primeraVez = true;

  function dibujarMeses(animar) {
    const serie = serieDe(estado.segmento);
    let puntos = serie.puntos;
    if (estado.ventana) {
      const ultimo = puntos.map((p) => p.vendido != null).lastIndexOf(true);
      puntos = puntos.slice(Math.max(0, ultimo - estado.ventana + 1));
    }
    const ancho = Math.max(320, contVentas.clientWidth);
    const alto = ancho < 560 ? 280 : 360;
    const m = { arriba: 28, derecha: ancho < 560 ? 64 : 96, abajo: 30, izquierda: 52 };
    const n = puntos.length;

    const valores = puntos.flatMap((p) => [p.vendido, p.sistema, p.actual]).filter((v) => v != null);
    if (serie.rango) valores.push(...serie.rango);
    const min = Math.min(...valores);
    const max = Math.max(...valores);
    const holgura = (max - min) * 0.08 || max * 0.1;
    const ticks = marcas(Math.max(0, min - holgura), max + holgura);
    const y0 = ticks[0];
    const y1 = ticks[ticks.length - 1];
    const x = (i) => m.izquierda + (n === 1 ? 0 : (i / (n - 1)) * (ancho - m.izquierda - m.derecha));
    const y = (v) => m.arriba + (1 - (v - y0) / (y1 - y0)) * (alto - m.arriba - m.abajo);

    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, "aria-hidden": "true" });

    // Zonas: los meses ya pronosticados y medidos, y el mes pronosticado
    const ultimoVendido = puntos.map((p) => p.vendido != null).lastIndexOf(true);
    const medidos = puntos.map((p, i) => (p.sistema != null && p.vendido != null ? i : -1)).filter((i) => i >= 0);
    const zonas = el("g", {}, svg);
    if (medidos.length) {
      const a = medidos[0];
      const b = medidos[medidos.length - 1];
      el("rect", { class: "zona", x: x(a) - 6, y: m.arriba - 18, width: x(b) - x(a) + 12, height: alto - m.arriba - m.abajo + 18, rx: 8 }, zonas);
      texto(zonas, { class: "zona-texto", x: x(a) + 2, y: m.arriba - 5 }, "Pronósticos ya medidos");
    }
    const futuros = puntos.map((p, i) => (i > ultimoVendido ? i : -1)).filter((i) => i >= 0);
    if (futuros.length) {
      const a = futuros[0];
      el("rect", { class: "zona", x: x(a) - 14, y: m.arriba - 18, width: x(n - 1) - x(a) + 28, height: alto - m.arriba - m.abajo + 18, rx: 8 }, zonas);
    }

    // Rejilla y ejes, recesivos
    const rejilla = el("g", { class: "rejilla" }, svg);
    const eje = el("g", { class: "eje" }, svg);
    ticks.forEach((t) => {
      el("line", { x1: m.izquierda, x2: ancho - m.derecha + 8, y1: y(t), y2: y(t) }, rejilla);
      texto(eje, { x: m.izquierda - 10, y: y(t) + 4, "text-anchor": "end" }, formato(t));
    });
    // Con pocos meses se rotula cada uno, con su año; con muchos, cada trimestre o semestre
    const cadaCuanto = n <= 8 ? 1 : n <= 15 ? (ancho < 560 ? 3 : 2) : ancho < 560 ? 12 : 6;
    puntos.forEach((p, i) => {
      const mes = +p.mes.slice(5);
      if ((mes - 1) % cadaCuanto !== 0) return;
      const rotulo = cadaCuanto === 1 ? mesCorto(p.mes) : mes === 1 ? p.mes.slice(0, 4) : mesCorto(p.mes);
      texto(eje, { x: x(i), y: alto - 8, "text-anchor": "middle" }, rotulo);
    });
    texto(eje, { x: m.izquierda - 10, y: m.arriba - 14, "text-anchor": "end" }, "t");

    // Series: método manual debajo, lo vendido y el sistema encima
    const lineas = el("g", {}, svg);
    el("path", { class: "linea actual", d: trazo(puntos, x, y, (p) => p.actual) }, lineas);
    el("path", { class: "linea vendido trazo", d: trazo(puntos, x, y, (p) => p.vendido), pathLength: 1 }, lineas);
    el("path", { class: "linea sistema trazo", d: trazo(puntos, x, y, (p) => p.sistema), pathLength: 1 }, lineas);

    // El pronóstico: rango esperado, proyección desde el último mes vendido y su valor rotulado
    const final = el("g", { class: "final" }, svg);
    const ultimo = puntos[n - 1];
    if (futuros.length && ultimo.sistema != null) {
      const xf = x(n - 1);
      if (serie.rango) {
        const [bajo, tope] = serie.rango;
        el("rect", { class: "banda", x: xf - 9, y: y(tope), width: 18, height: Math.max(2, y(bajo) - y(tope)), rx: 6 }, final);
        el("line", { class: "bigote", x1: xf, x2: xf, y1: y(tope), y2: y(bajo) }, final);
      }
      if (ultimoVendido >= 0) {
        const pv = puntos[ultimoVendido];
        el("path", { class: "proyeccion", d: `M${x(ultimoVendido)},${y(pv.vendido)}L${xf},${y(ultimo.sistema)}` }, final);
      }
      if (ultimo.actual != null) el("circle", { class: "punto actual", cx: xf, cy: y(ultimo.actual), r: 4.5 }, final);
      el("circle", { class: "punto sistema", cx: xf, cy: y(ultimo.sistema), r: 6 }, final);
      texto(final, { class: "rotulo", x: xf + 12, y: y(ultimo.sistema) + 4 }, `${formato(ultimo.sistema)} t`);
      texto(final, { class: "rotulo-sub", x: xf + 12, y: y(ultimo.sistema) + 19 }, mesCorto(ultimo.mes));
    } else if (ultimoVendido >= 0) {
      const pv = puntos[ultimoVendido];
      el("circle", { class: "punto vendido", cx: x(ultimoVendido), cy: y(pv.vendido), r: 4.5 }, final);
    }

    // Cursor y área sensible: más grande que las marcas, toda la altura del gráfico
    const cursor = el("g", { opacity: 0 }, svg);
    el("line", { class: "cursor", y1: m.arriba - 4, y2: alto - m.abajo }, cursor);
    const claves = ["vendido", "actual", "sistema"];
    const marcasCursor = claves.map((c) => el("circle", { class: `punto ${c}`, r: 4.5 }, cursor));
    el("rect", { x: 0, y: 0, width: ancho, height: alto, fill: "transparent" }, svg);

    function mostrar(i) {
      const p = puntos[i];
      cursor.setAttribute("opacity", 1);
      cursor.firstChild.setAttribute("x1", x(i));
      cursor.firstChild.setAttribute("x2", x(i));
      claves.forEach((c, k) => {
        marcasCursor[k].style.display = p[c] == null ? "none" : "";
        if (p[c] != null) { marcasCursor[k].setAttribute("cx", x(i)); marcasCursor[k].setAttribute("cy", y(p[c])); }
      });
      let html = `<div class="mes">${mesLargo(p.mes)}${i > ultimoVendido ? " · pronóstico" : ""}</div>`;
      if (p.vendido != null) html += fila("vendido", "Vendido", `${formato(p.vendido)} t`);
      if (p.sistema != null) html += fila("sistema", "Sistema", `${formato(p.sistema)} t`, notaError(error(p.sistema, p.vendido)));
      if (p.actual != null) html += fila("actual", "Método manual", `${formato(p.actual)} t`, notaError(error(p.actual, p.vendido)));
      if (i === n - 1 && i > ultimoVendido && serie.rango)
        html += `<div class="fila"><span></span><span>Rango esperado</span><span class="valor">${formato(serie.rango[0])} a ${formato(serie.rango[1])}</span></div>`;
      const escala = contVentas.clientWidth / ancho;
      const yRef = [p.sistema, p.vendido, p.actual].find((v) => v != null);
      globoVentas.mostrar(html, x(i) * escala, y(yRef) * escala);
    }
    function ocultar() { cursor.setAttribute("opacity", 0); globoVentas.ocultar(); }
    interaccion(contVentas, svg, ancho, n,
      (px) => Math.round(((px - m.izquierda) / (ancho - m.izquierda - m.derecha)) * (n - 1)), mostrar, ocultar);

    colocar(contVentas, svg, animar);
    contVentas.setAttribute("aria-label",
      `Ventas mensuales ${nombreSerie(serie)} en toneladas, de ${mesLargo(puntos[0].mes)} a ${mesLargo(puntos[n - 1].mes)}. ` +
      (futuros.length && ultimo.sistema != null ? `Pronóstico de ${mesLargo(ultimo.mes)}: ${formato(ultimo.sistema)} toneladas.` : ""));

    if (primeraVez && !sinMovimiento.matches) {
      contVentas.classList.add("dibujar");
      setTimeout(() => contVentas.classList.remove("dibujar"), 1400);
    }
  }

  // Vista por años: lo vendido en cada año, y el año en curso solo con sus meses cerrados
  function dibujarAnos(animar) {
    const serie = serieDe(estado.segmento);
    const anos = porAno(serie.puntos);
    const ancho = Math.max(320, contVentas.clientWidth);
    const alto = ancho < 560 ? 280 : 360;
    const m = { arriba: 44, derecha: 16, abajo: 46, izquierda: 52 };
    const ticks = marcas(0, Math.max(...anos.map((a) => a.total)) * 1.08);
    const tope = ticks[ticks.length - 1];
    const banda = (ancho - m.izquierda - m.derecha) / anos.length;
    const grosor = Math.min(72, banda * 0.52);
    const y = (v) => m.arriba + (1 - v / tope) * (alto - m.arriba - m.abajo);

    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, "aria-hidden": "true" });
    const resaltado = el("rect", { class: "resaltado", y: m.arriba - 36, height: alto - m.arriba - m.abajo + 36, width: banda, rx: 10, opacity: 0 }, svg);
    const rejilla = el("g", { class: "rejilla" }, svg);
    const eje = el("g", { class: "eje" }, svg);
    ticks.forEach((t) => {
      el("line", { x1: m.izquierda, x2: ancho - m.derecha, y1: y(t), y2: y(t) }, rejilla);
      texto(eje, { x: m.izquierda - 10, y: y(t) + 4, "text-anchor": "end" }, formato(t));
    });
    const barras = el("g", { class: animar || primeraVez ? "crecer" : "" }, svg);
    anos.forEach((a, i) => {
      const centro = m.izquierda + banda * (i + 0.5);
      barra(barras, centro - grosor / 2, grosor, y(a.total), y(0), `barra-ano${a.completo ? "" : " parcial"}`)
        .style.setProperty("--retraso", `${i * 45}ms`);
      texto(svg, { class: "rotulo", x: centro, y: y(a.total) - 22, "text-anchor": "middle" }, `${formato(a.total)} t`);
      if (a.cambio != null)
        texto(svg, { class: "rotulo-sub", x: centro, y: y(a.total) - 8, "text-anchor": "middle" }, cambio(a.cambio));
      texto(eje, { x: centro, y: alto - 24, "text-anchor": "middle", class: "eje-ano" }, String(a.ano));
      texto(eje, { x: centro, y: alto - 9, "text-anchor": "middle" }, a.completo ? "año completo" : `${a.rango} · ${a.meses.length} meses`);
    });
    el("line", { class: "base", x1: m.izquierda, x2: ancho - m.derecha, y1: y(0), y2: y(0) }, svg);
    el("rect", { x: 0, y: 0, width: ancho, height: alto, fill: "transparent" }, svg);

    function mostrar(i) {
      const a = anos[i];
      resaltado.setAttribute("x", m.izquierda + banda * i);
      resaltado.setAttribute("opacity", 1);
      let html = `<div class="mes">${a.ano}${a.completo ? "" : ` · ${a.rango}`}</div>` +
        fila("vendido", "Vendido", `${formato(a.total)} t`);
      if (a.previo != null)
        html += fila("vendido", `${a.ano - 1}${a.completo ? "" : `, ${a.rango}`}`, `${formato(a.previo)} t`, notaError(a.cambio));
      if (!a.completo) html += `<div class="fila"><span></span><span class="error">Solo los meses cerrados</span><span></span></div>`;
      const escala = contVentas.clientWidth / ancho;
      globoVentas.mostrar(html, (m.izquierda + banda * (i + 0.5)) * escala, y(a.total) * escala);
    }
    function ocultar() { resaltado.setAttribute("opacity", 0); globoVentas.ocultar(); }
    interaccion(contVentas, svg, ancho, anos.length, (px) => Math.floor((px - m.izquierda) / banda), mostrar, ocultar);

    colocar(contVentas, svg, false);
    const ultimoAno = anos[anos.length - 1];
    contVentas.setAttribute("aria-label",
      `Ventas por año ${nombreSerie(serie)} en toneladas, de ${anos[0].ano} a ${ultimoAno.ano}.` +
      (ultimoAno.cambio != null ? ` ${ultimoAno.ano} (${ultimoAno.rango}): ${cambio(ultimoAno.cambio)} frente al mismo período de ${ultimoAno.ano - 1}.` : ""));
  }

  function dibujarVentas(animar = false) {
    document.querySelectorAll("[data-vista-solo]").forEach((n) => { n.hidden = n.dataset.vistaSolo !== estado.vista; });
    if (estado.vista === "anos") dibujarAnos(animar);
    else dibujarMeses(animar);
  }
  teclado(contVentas);

  // ---------- Error de cada mes medido ----------

  function dibujarError() {
    if (!contError) return;
    const serie = serieDe(estado.segmento);
    const meses = serie.puntos.filter((p) => p.vendido != null && p.sistema != null && p.actual != null);
    const resumen = document.getElementById("resumen-error");
    const wape = datos.error[estado.segmento];
    if (resumen) {
      resumen.innerHTML = wape
        ? `<span class="chip chip-serie"><i style="background:var(--serie-sistema)"></i>Sistema ${formato(wape.sistema, 2)} %</span>` +
          `<span class="chip chip-serie"><i style="background:var(--serie-actual)"></i>Método manual ${formato(wape.actual, 2)} %</span>`
        : "";
    }
    contError.querySelector("svg")?.remove();
    contError._teclado = null;
    if (!meses.length) return;

    const ancho = Math.max(320, contError.clientWidth);
    const alto = 180;
    const m = { arriba: 12, derecha: 8, abajo: 26, izquierda: 52 };
    const errores = meses.map((p) => ({ mes: p.mes, s: Math.abs(error(p.sistema, p.vendido)), a: Math.abs(error(p.actual, p.vendido)) }));
    const ticks = marcas(0, Math.max(...errores.flatMap((e) => [e.s, e.a])) * 1.05, 4);
    const tope = ticks[ticks.length - 1];
    const banda = (ancho - m.izquierda - m.derecha) / errores.length;
    const grosor = Math.max(2, Math.min(14, (banda - 6) / 2 - 1));
    const y = (v) => m.arriba + (1 - v / tope) * (alto - m.arriba - m.abajo);

    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, "aria-hidden": "true" });
    const resaltado = el("rect", { class: "resaltado", y: m.arriba - 4, height: alto - m.arriba - m.abajo + 4, width: banda, rx: 6, opacity: 0 }, svg);
    const rejilla = el("g", { class: "rejilla" }, svg);
    const eje = el("g", { class: "eje" }, svg);
    ticks.forEach((t) => {
      el("line", { x1: m.izquierda, x2: ancho - m.derecha, y1: y(t), y2: y(t) }, rejilla);
      texto(eje, { x: m.izquierda - 10, y: y(t) + 4, "text-anchor": "end" }, `${formato(t, t < 10 && t % 1 ? 1 : 0)} %`);
    });
    // Dos barras por mes, con 2 px de separación entre el par
    errores.forEach((e, i) => {
      const centro = m.izquierda + banda * (i + 0.5);
      barra(svg, centro - grosor - 1, grosor, y(e.s), y(0), "barra-sistema");
      barra(svg, centro + 1, grosor, y(e.a), y(0), "barra-actual");
      const mes = +e.mes.slice(5);
      if (errores.length <= 12 || (mes - 1) % 3 === 0)
        texto(eje, { x: centro, y: alto - 8, "text-anchor": "middle" }, mes === 1 ? e.mes.slice(0, 4) : MESES[mes - 1]);
    });
    el("line", { class: "base", x1: m.izquierda, x2: ancho - m.derecha, y1: y(0), y2: y(0) }, svg);
    el("rect", { x: 0, y: 0, width: ancho, height: alto, fill: "transparent" }, svg);

    function mostrar(i) {
      const e = errores[i];
      resaltado.setAttribute("x", m.izquierda + banda * i);
      resaltado.setAttribute("opacity", 1);
      const mejor = e.s <= e.a ? "Acertó más el sistema" : "Acertó más el método manual";
      const html = `<div class="mes">${mesLargo(e.mes)}</div>` +
        fila("sistema", "Error del sistema", `${formato(e.s, 1)} %`) +
        fila("actual", "Error del método manual", `${formato(e.a, 1)} %`) +
        `<div class="fila"><span></span><span class="error">${mejor}</span><span></span></div>`;
      const escala = contError.clientWidth / ancho;
      globoError.mostrar(html, (m.izquierda + banda * (i + 0.5)) * escala, y(Math.max(e.s, e.a)) * escala);
    }
    function ocultar() { resaltado.setAttribute("opacity", 0); globoError.ocultar(); }
    interaccion(contError, svg, ancho, errores.length, (px) => Math.floor((px - m.izquierda) / banda), mostrar, ocultar);
    contError.prepend(svg);
    contError.setAttribute("aria-label",
      `Error de cada mes medido, del sistema y del método manual, ${nombreSerie(serie)}.` +
      (wape ? ` En promedio: ${formato(wape.sistema, 2)} % el sistema y ${formato(wape.actual, 2)} % el método manual.` : ""));
  }
  if (contError) teclado(contError);

  // ---------- Controles segmentados (segmento, vista y período) ----------

  function segmentado(selector, alCambiar) {
    if (!selector) return () => {};
    const indicador = selector.querySelector(".selector-indicador");
    const mover = (instantaneo) => {
      const boton = selector.querySelector('[aria-pressed="true"]');
      if (!boton || !indicador || !boton.offsetWidth) return;
      if (instantaneo) indicador.style.transition = "none";
      indicador.style.width = `${boton.offsetWidth}px`;
      indicador.style.transform = `translateX(${boton.offsetLeft}px)`;
      if (instantaneo) requestAnimationFrame(() => { indicador.style.transition = ""; });
    };
    selector.addEventListener("click", (ev) => {
      const boton = ev.target.closest("button[data-valor]");
      if (!boton || boton.getAttribute("aria-pressed") === "true") return;
      selector.querySelectorAll("button[data-valor]").forEach((b) => b.setAttribute("aria-pressed", b === boton));
      mover(false);
      alCambiar(boton.dataset.valor);
    });
    return mover;
  }
  const moverSegmento = segmentado(document.getElementById("selector-segmento"), (v) => {
    estado.segmento = v;
    dibujarVentas(true);
    dibujarError();
    guardar();
  });
  const moverVentana = segmentado(document.getElementById("selector-ventana"), (v) => {
    estado.ventana = +v;
    dibujarVentas(true);
    guardar();
  });
  const moverVista = segmentado(document.getElementById("selector-vista"), (v) => {
    estado.vista = v;
    dibujarVentas(true);
    moverVentana(true); // el selector de período vuelve a verse: su indicador se ubica sin animar
    guardar();
  });
  const moverIndicadores = () => { moverSegmento(true); moverVista(true); moverVentana(true); };

  // ======================================================================================
  // Comparar períodos: años superpuestos mes a mes, o un mes en cada año
  // ======================================================================================

  const lista = document.getElementById("comparaciones");
  const plantilla = document.getElementById("plantilla-comparacion");
  const botonAnadir = document.getElementById("anadir-comparacion");
  const comparaciones = [];

  // Las tres series de la gráfica principal, en el mismo orden, colores y trazos
  const SERIES = [
    { clave: "vendido", letra: "v", nombre: "Vendido", raya: "" },
    { clave: "sistema", letra: "s", nombre: "Sistema", raya: "" },
    { clave: "actual", letra: "m", nombre: "Método manual", raya: "5 4" },
  ];
  const nombreDe = (clave) => SERIES.find((s) => s.clave === clave).nombre;

  // Lo de un mes de un año: lo vendido, lo que pronosticó el sistema (en la validación, en
  // producción o, si el mes todavía no cierra, el pronóstico) y el método manual
  function valoresMes(serie, ano, mes) {
    const p = serie.puntos.find((q) => q.mes === `${ano}-${String(mes).padStart(2, "0")}`);
    if (!p) return null;
    return { vendido: p.vendido, sistema: p.sistema, actual: p.actual, pronostico: p.vendido == null && p.sistema != null };
  }

  // Error de cada método en los meses en que están los tres, como el WAPE de arriba
  function errorMedio(meses) {
    const completos = meses.filter((v) => v && v.vendido != null && v.sistema != null && v.actual != null);
    if (!completos.length) return null;
    const real = completos.reduce((s, v) => s + v.vendido, 0);
    const wape = (k) => (completos.reduce((s, v) => s + Math.abs(v[k] - v.vendido), 0) / real) * 100;
    return { sistema: wape("sistema"), actual: wape("actual"), meses: completos.length };
  }

  function anosPorDefecto() {
    return porAno(datos.series[0].puntos).map((a) => a.ano).slice(-2);
  }

  function chips(contenedor, elementos, activos, alCambiar) {
    elementos.forEach(({ valor, html }) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "chip-ano";
      b.dataset.valor = valor;
      b.setAttribute("aria-pressed", activos().includes(valor));
      b.innerHTML = html;
      contenedor.appendChild(b);
    });
    contenedor.addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-valor]");
      if (!b) return;
      const valor = elementos.find((e) => String(e.valor) === b.dataset.valor).valor;
      const activo = activos().includes(valor);
      if (activo && activos().length === 1) return; // al menos uno: una comparación vacía no dice nada
      b.setAttribute("aria-pressed", !activo);
      alCambiar(valor, !activo);
    });
  }

  function crearComparacion(config, animar) {
    if (comparaciones.length >= MAX_COMPARACIONES) return;
    const nodo = plantilla.content.firstElementChild.cloneNode(true);
    const c = {
      nodo,
      segmento: config.segmento || estado.segmento,
      anos: config.anos?.length ? config.anos : anosPorDefecto(),
      mes: config.mes || 0,
      series: config.series?.length ? config.series : SERIES.map((s) => s.clave),
      grafica: nodo.querySelector(".g-comparacion"),
    };
    c.globo = globo(c.grafica);
    teclado(c.grafica);
    const redibujar = () => { dibujarComparacion(c, true); guardar(); };

    const fSegmento = nodo.querySelector(".f-segmento");
    datos.series.forEach((s) => fSegmento.add(new Option(s.nombre, s.clave, false, s.clave === c.segmento)));
    fSegmento.addEventListener("change", () => { c.segmento = fSegmento.value; redibujar(); });

    const fMes = nodo.querySelector(".f-mes");
    fMes.add(new Option("Todos los meses", "0"));
    MESES_LARGOS.forEach((nombre, i) => fMes.add(new Option(nombre[0].toUpperCase() + nombre.slice(1), String(i + 1))));
    fMes.value = String(c.mes);
    fMes.addEventListener("change", () => { c.mes = +fMes.value; redibujar(); });

    chips(nodo.querySelector(".f-series"),
      SERIES.map((s) => ({
        valor: s.clave,
        html: `<svg viewBox="0 0 22 10" aria-hidden="true"><line x1="2" x2="20" y1="5" y2="5" stroke="var(--serie-${s.clave})" ` +
          `stroke-width="2.5" stroke-linecap="round"${s.raya ? ` stroke-dasharray="${s.raya}"` : ""}/></svg>${s.nombre}`,
      })),
      () => c.series,
      (valor, activo) => {
        c.series = SERIES.map((s) => s.clave).filter((k) => (k === valor ? activo : c.series.includes(k)));
        redibujar();
      });

    chips(nodo.querySelector(".f-anos"),
      ANOS.map((ano) => ({ valor: ano, html: `<i></i>${ano}` })),
      () => c.anos,
      (ano, activo) => {
        c.anos = activo ? [...c.anos, ano].sort((a, b) => a - b) : c.anos.filter((a) => a !== ano);
        pintarAnos(c);
        redibujar();
      });
    pintarAnos(c);

    nodo.querySelector(".quitar").addEventListener("click", () => quitarComparacion(c));
    comparaciones.push(c);
    lista.appendChild(nodo);
    actualizarBotones();
    dibujarComparacion(c, false);
    if (animar) {
      // Aparece desde el botón que la creó: entra hacia arriba, con un poco de escala
      nodo.animate(
        sinMovimiento.matches
          ? [{ opacity: 0 }, { opacity: 1 }]
          : [{ opacity: 0, transform: "translateY(12px) scale(0.985)" }, { opacity: 1, transform: "none" }],
        { duration: 320, easing: facil },
      );
      nodo.scrollIntoView({ block: "nearest", behavior: sinMovimiento.matches ? "auto" : "smooth" });
      fSegmento.focus({ preventScroll: true });
    }
  }

  // La muestra de cada año en su botón, con la intensidad que tiene en la gráfica
  function pintarAnos(c) {
    c.nodo.querySelectorAll(".f-anos button").forEach((b) => {
      b.querySelector("i").style.opacity = c.anos.includes(+b.dataset.valor) ? intensidad(+b.dataset.valor, c.anos) : "";
    });
  }

  function quitarComparacion(c) {
    const i = comparaciones.indexOf(c);
    if (i < 0) return;
    comparaciones.splice(i, 1);
    actualizarBotones();
    guardar();
    // Sale por el mismo camino por el que entró, y más rápido
    const salida = c.nodo.animate(
      sinMovimiento.matches
        ? [{ opacity: 1 }, { opacity: 0 }]
        : [{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(12px) scale(0.985)" }],
      { duration: 200, easing: facil, fill: "forwards" },
    );
    salida.onfinish = () => {
      c.nodo.remove();
      (comparaciones[i] || comparaciones[i - 1])?.nodo.querySelector(".f-segmento").focus({ preventScroll: true });
      if (!comparaciones.length) botonAnadir.focus();
    };
  }

  function actualizarBotones() {
    const lleno = comparaciones.length >= MAX_COMPARACIONES;
    botonAnadir.disabled = lleno;
    botonAnadir.title = lleno ? `Hasta ${MAX_COMPARACIONES} comparaciones a la vez` : "";
    comparaciones.forEach((c, i) => {
      c.nodo.querySelector(".comparacion-numero").textContent = `Comparación ${i + 1}`;
    });
    document.getElementById("sin-comparaciones").hidden = comparaciones.length > 0;
  }

  function dibujarComparacion(c, animar) {
    const serie = serieDe(c.segmento);
    const titulo = c.nodo.querySelector(".comparacion-titulo");
    const anosTexto = c.anos.length > 1 ? `${c.anos.slice(0, -1).join(", ")} y ${c.anos[c.anos.length - 1]}` : String(c.anos[0]);
    titulo.textContent = `${serie.nombre} · ${c.mes ? `${MESES_LARGOS[c.mes - 1]} de ` : ""}${anosTexto}`;
    if (c.mes) dibujarMesEnAnos(c, serie, animar);
    else dibujarAnosSuperpuestos(c, serie, animar);
  }

  const frasePeriodo = (ks) =>
    ks.length === 12 ? "el año completo" : `${MESES[ks[0]]}–${MESES[ks[ks.length - 1]]} (${ks.length} ${ks.length === 1 ? "mes" : "meses"})`;

  // Todos los meses: por cada año, una línea por serie, de enero a diciembre
  function dibujarAnosSuperpuestos(c, serie, animar) {
    const cont = c.grafica;
    const ancho = Math.max(320, cont.clientWidth);
    const alto = ancho < 560 ? 240 : 300;
    const m = { arriba: 16, derecha: ancho < 560 ? 52 : 64, abajo: 28, izquierda: 52 };
    const filas = c.anos.map((ano) => ({ ano, meses: Array.from({ length: 12 }, (_, k) => valoresMes(serie, ano, k + 1)) }));
    const valores = filas.flatMap((f) => f.meses.filter(Boolean).flatMap((v) => c.series.map((k) => v[k]))).filter((v) => v != null);
    const resumen = c.nodo.querySelector(".resumen-comparacion");
    cont.querySelector("svg")?.remove();
    cont._teclado = null;
    if (!valores.length) { resumen.textContent = "No hay datos de esas series en los años elegidos."; return; }

    const min = Math.min(...valores);
    const max = Math.max(...valores);
    const holgura = (max - min) * 0.1 || max * 0.1;
    const ticks = marcas(Math.max(0, min - holgura), max + holgura, 4);
    const y0 = ticks[0];
    const y1 = ticks[ticks.length - 1];
    const x = (k) => m.izquierda + (k / 11) * (ancho - m.izquierda - m.derecha);
    const y = (v) => m.arriba + (1 - (v - y0) / (y1 - y0)) * (alto - m.arriba - m.abajo);

    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, "aria-hidden": "true" });
    const rejilla = el("g", { class: "rejilla" }, svg);
    const eje = el("g", { class: "eje" }, svg);
    ticks.forEach((t) => {
      el("line", { x1: m.izquierda, x2: ancho - m.derecha + 8, y1: y(t), y2: y(t) }, rejilla);
      texto(eje, { x: m.izquierda - 10, y: y(t) + 4, "text-anchor": "end" }, formato(t));
    });
    MESES.forEach((nombre, k) => {
      if (ancho < 560 && k % 2) return;
      texto(eje, { x: x(k), y: alto - 8, "text-anchor": "middle" }, nombre);
    });

    // Por cada año, una línea por serie: el color es el año y el trazo, la serie. El mes que
    // todavía no cierra (el pronóstico) lleva un anillo en vez de un punto lleno.
    const rotulos = [];
    filas.forEach((f) => {
      const g = el("g", { opacity: intensidad(f.ano, c.anos).toFixed(2) }, svg);
      SERIES.filter((s) => c.series.includes(s.clave)).reverse().forEach((s) => {
        el("path", { class: `linea ano ${s.clave}-ano`, d: trazo(f.meses, x, y, (v) => v?.[s.clave] ?? null) }, g);
      });
      if (c.series.includes("sistema")) {
        f.meses.forEach((v, k) => {
          if (v?.pronostico) el("circle", { class: "punto-ano sistema-ano pronostico", cx: x(k), cy: y(v.sistema), r: 4.5 }, g);
        });
      }
      // El rótulo del año va al final de su primera serie visible
      const principal = SERIES.find((s) => c.series.includes(s.clave) && f.meses.some((v) => v?.[s.clave] != null));
      if (!principal) return;
      const k = f.meses.map((v) => v?.[principal.clave] != null).lastIndexOf(true);
      el("circle", { class: `punto-ano ${principal.clave}-ano`, cx: x(k), cy: y(f.meses[k][principal.clave]), r: 3.5 }, g);
      rotulos.push({ ano: f.ano, x: x(k), y: y(f.meses[k][principal.clave]), pronostico: f.meses[k].pronostico });
    });
    // Rótulos directos al final de cada línea, separados para que no se encimen
    rotulos.sort((a, b) => a.y - b.y);
    rotulos.forEach((r, i) => { if (i && r.y - rotulos[i - 1].y < 14) r.y = rotulos[i - 1].y + 14; });
    rotulos.forEach((r) => texto(svg, { class: "rotulo-ano", x: r.x + 9, y: r.y + 4 }, `${r.ano}${r.pronostico ? " (pron.)" : ""}`));

    const cursor = el("line", { class: "cursor", y1: m.arriba, y2: alto - m.abajo, opacity: 0 }, svg);
    el("rect", { x: 0, y: 0, width: ancho, height: alto, fill: "transparent" }, svg);
    function mostrar(k) {
      cursor.setAttribute("x1", x(k));
      cursor.setAttribute("x2", x(k));
      cursor.setAttribute("opacity", 1);
      let html = `<div class="mes">${MESES_LARGOS[k][0].toUpperCase()}${MESES_LARGOS[k].slice(1)}</div>`;
      let previo = null;
      let yRef = null;
      filas.forEach((f) => {
        const v = f.meses[k];
        const cambioAno = v?.vendido != null && previo != null ? ` · ${cambio(variacion(v.vendido, previo))}` : "";
        html += `<div class="subtitulo-globo">${f.ano}${v?.pronostico ? " · pronóstico" : ""}${cambioAno}</div>`;
        c.series.forEach((clave) => {
          const valor = v?.[clave];
          const nota = clave !== "vendido" ? notaError(error(valor, v?.vendido)) : "";
          html += fila(clave, nombreDe(clave), valor != null ? `${formato(valor)} t` : "—", nota);
          if (valor != null) yRef = valor;
        });
        if (v?.vendido != null) previo = v.vendido;
      });
      const escala = cont.clientWidth / ancho;
      c.globo.mostrar(html, x(k) * escala, yRef != null ? y(yRef) * escala : alto / 2);
    }
    function ocultar() { cursor.setAttribute("opacity", 0); c.globo.ocultar(); }
    interaccion(cont, svg, ancho, 12, (px) => Math.round(((px - m.izquierda) / (ancho - m.izquierda - m.derecha)) * 11), mostrar, ocultar);
    colocar(cont, svg, animar);

    // Resumen: lo vendido de los dos últimos años elegidos, en los meses que ambos tienen
    // cerrados, y el error de cada método en el último año elegido
    const frases = [];
    const [a, b] = filas.slice(-2);
    if (a && b && c.series.includes("vendido")) {
      const comunes = [...Array(12).keys()].filter((k) => a.meses[k]?.vendido != null && b.meses[k]?.vendido != null);
      if (comunes.length) {
        const sa = comunes.reduce((s, k) => s + a.meses[k].vendido, 0);
        const sb = comunes.reduce((s, k) => s + b.meses[k].vendido, 0);
        frases.push(`Vendido en ${b.ano} frente a ${a.ano}, ${frasePeriodo(comunes)}: ${formato(sb)} t contra ${formato(sa)} t, ${cambio(variacion(sb, sa))}.`);
      }
    }
    const ultimo = [...filas].reverse().find((f) => errorMedio(f.meses));
    if (ultimo && c.series.includes("sistema") && c.series.includes("actual")) {
      const e = errorMedio(ultimo.meses);
      frases.push(`En ${ultimo.ano} (${e.meses} ${e.meses === 1 ? "mes medido" : "meses medidos"}), el sistema se equivocó ${formato(e.sistema, 2)} % y el método manual ${formato(e.actual, 2)} %.`);
    }
    resumen.textContent = frases.join(" ");
    cont.setAttribute("aria-label",
      `${c.series.map(nombreDe).join(", ")} mes a mes ${nombreSerie(serie)}, años ${c.anos.join(", ")}. ${resumen.textContent}`);
  }

  // Un mes: por cada año, una barra por serie, con los colores de la gráfica principal
  function dibujarMesEnAnos(c, serie, animar) {
    const cont = c.grafica;
    const ancho = Math.max(320, cont.clientWidth);
    const alto = ancho < 560 ? 240 : 300;
    const m = { arriba: 30, derecha: 16, abajo: 44, izquierda: 52 };
    const nombreMes = MESES_LARGOS[c.mes - 1];
    const Mes = nombreMes[0].toUpperCase() + nombreMes.slice(1);
    const series = SERIES.filter((s) => c.series.includes(s.clave));
    const grupos = c.anos.map((ano) => ({ ano, v: valoresMes(serie, ano, c.mes) }));
    const resumen = c.nodo.querySelector(".resumen-comparacion");
    cont.querySelector("svg")?.remove();
    cont._teclado = null;
    const valores = grupos.flatMap((g) => series.map((s) => g.v?.[s.clave])).filter((v) => v != null);
    if (!valores.length) { resumen.textContent = `No hay datos de ${nombreMes} en los años elegidos.`; return; }

    const ticks = marcas(0, Math.max(...valores) * 1.1, 4);
    const tope = ticks[ticks.length - 1];
    const banda = (ancho - m.izquierda - m.derecha) / grupos.length;
    const grosor = Math.max(4, Math.min(32, (banda * 0.7 - 2 * (series.length - 1)) / series.length));
    const y = (v) => m.arriba + (1 - v / tope) * (alto - m.arriba - m.abajo);

    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, "aria-hidden": "true" });
    const resaltado = el("rect", { class: "resaltado", y: m.arriba - 24, height: alto - m.arriba - m.abajo + 24, width: banda, rx: 10, opacity: 0 }, svg);
    const rejilla = el("g", { class: "rejilla" }, svg);
    const eje = el("g", { class: "eje" }, svg);
    ticks.forEach((t) => {
      el("line", { x1: m.izquierda, x2: ancho - m.derecha, y1: y(t), y2: y(t) }, rejilla);
      texto(eje, { x: m.izquierda - 10, y: y(t) + 4, "text-anchor": "end" }, formato(t));
    });
    const grupo = el("g", { class: animar ? "crecer" : "" }, svg);
    let previo = null;
    grupos.forEach((g, i) => {
      const centro = m.izquierda + banda * (i + 0.5);
      const total = series.length * grosor + (series.length - 1) * 2;
      g.cambio = g.v?.vendido != null && previo != null ? variacion(g.v.vendido, previo) : null;
      texto(eje, { x: centro, y: alto - 24, "text-anchor": "middle", class: "eje-ano" }, `${g.ano}${g.v?.pronostico ? " (pron.)" : ""}`);
      if (g.cambio != null) texto(eje, { x: centro, y: alto - 9, "text-anchor": "middle" }, `vendido ${cambio(g.cambio)}`);
      // Barras pegadas por año, con 2 px de separación; el rótulo, solo sobre la más alta
      let masAlta = null;
      series.forEach((s, k) => {
        const v = g.v?.[s.clave];
        if (v == null) return;
        const forma = barra(grupo, centro - total / 2 + k * (grosor + 2), grosor, y(v), y(0),
          `barra-${s.clave}${s.clave === "sistema" && g.v.pronostico ? " pronostico" : ""}`);
        forma.style.setProperty("--retraso", `${i * 45 + k * 20}ms`);
        if (!masAlta || v > masAlta) masAlta = v;
      });
      if (masAlta == null) texto(svg, { class: "rotulo-sub", x: centro, y: y(0) - 8, "text-anchor": "middle" }, "sin datos");
      else {
        const principal = g.v.vendido ?? g.v.sistema;
        if (principal != null)
          texto(svg, { class: "rotulo", x: centro, y: y(masAlta) - 8, "text-anchor": "middle" }, `${formato(principal)} t`);
      }
      if (g.v?.vendido != null) previo = g.v.vendido;
    });
    el("line", { class: "base", x1: m.izquierda, x2: ancho - m.derecha, y1: y(0), y2: y(0) }, svg);
    el("rect", { x: 0, y: 0, width: ancho, height: alto, fill: "transparent" }, svg);

    function mostrar(i) {
      const g = grupos[i];
      resaltado.setAttribute("x", m.izquierda + banda * i);
      resaltado.setAttribute("opacity", 1);
      let html = `<div class="mes">${Mes} ${g.ano}${g.v?.pronostico ? " · pronóstico" : ""}</div>`;
      SERIES.forEach((s) => {
        if (!c.series.includes(s.clave)) return;
        const v = g.v?.[s.clave];
        html += fila(s.clave, s.nombre, v != null ? `${formato(v)} t` : "—", s.clave !== "vendido" ? notaError(error(v, g.v?.vendido)) : "");
      });
      if (g.cambio != null) html += `<div class="fila"><span></span><span>Vendido frente al año anterior elegido</span><span class="valor">${cambio(g.cambio)}</span></div>`;
      const escala = cont.clientWidth / ancho;
      const alto_ = Math.max(...series.map((s) => g.v?.[s.clave] ?? 0));
      c.globo.mostrar(html, (m.izquierda + banda * (i + 0.5)) * escala, y(alto_) * escala);
    }
    function ocultar() { resaltado.setAttribute("opacity", 0); c.globo.ocultar(); }
    interaccion(cont, svg, ancho, grupos.length, (px) => Math.floor((px - m.izquierda) / banda), mostrar, ocultar);
    colocar(cont, svg, false);

    // Resumen: el último año elegido con datos, frente al anterior, y cómo le fue a cada método
    const ultimo = [...grupos].reverse().find((g) => g.v && (g.v.vendido != null || g.v.sistema != null));
    const frases = [];
    if (ultimo?.v.pronostico) {
      frases.push(`${Mes} ${ultimo.ano} todavía no cierra: el sistema pronostica ${formato(ultimo.v.sistema)} t` +
        (ultimo.v.actual != null ? ` y el método manual, ${formato(ultimo.v.actual)} t.` : "."));
    } else if (ultimo) {
      frases.push(`${Mes} ${ultimo.ano}: ${formato(ultimo.v.vendido)} t vendidas` +
        (ultimo.cambio != null ? `, ${cambio(ultimo.cambio)} frente al año anterior elegido.` : "."));
      if (ultimo.v.sistema != null && ultimo.v.actual != null)
        frases.push(`El sistema se equivocó ${cambio(error(ultimo.v.sistema, ultimo.v.vendido))} y el método manual ${cambio(error(ultimo.v.actual, ultimo.v.vendido))}.`);
    }
    resumen.textContent = frases.join(" ");
    cont.setAttribute("aria-label", `${Mes} ${nombreSerie(serie)} en ${c.anos.join(", ")}: ${series.map((s) => s.nombre).join(", ")}. ${resumen.textContent}`);
  }

  // Los filtros y las comparaciones viven en la dirección de la página
  // (#segmento=total&vista=anos&comparar=...): un enlace abre el tablero tal como se ve
  const hash = new URLSearchParams(location.hash.slice(1));

  // Los filtros de la gráfica principal que traiga el enlace
  function marcar(id, valor) {
    const botones = document.querySelectorAll(`#${id} button[data-valor]`);
    if (![...botones].some((b) => b.dataset.valor === String(valor))) return false;
    botones.forEach((b) => b.setAttribute("aria-pressed", b.dataset.valor === String(valor)));
    return true;
  }
  if (marcar("selector-segmento", hash.get("segmento"))) estado.segmento = hash.get("segmento");
  if (marcar("selector-vista", hash.get("vista"))) estado.vista = hash.get("vista");
  if (marcar("selector-ventana", hash.get("periodo"))) estado.ventana = +hash.get("periodo");
  function guardar() {
    const h = new URLSearchParams();
    if (estado.segmento !== datos.series[0].clave) h.set("segmento", estado.segmento);
    if (estado.vista !== "meses") h.set("vista", estado.vista);
    if (estado.ventana) h.set("periodo", estado.ventana);
    const valor = comparaciones
      .map((c) => `${c.segmento}.${c.anos.join("-")}.${c.mes}.${SERIES.filter((x) => c.series.includes(x.clave)).map((x) => x.letra).join("")}`)
      .join("~");
    if (valor) h.set("comparar", valor);
    const texto_ = h.toString().replaceAll("%7E", "~");
    history.replaceState(null, "", texto_ ? `#${texto_}` : location.pathname + location.search);
  }
  function leer() {
    const valor = hash.get("comparar");
    if (!valor || !/^[\w.~-]+$/.test(valor)) return null;
    return valor.split("~").slice(0, MAX_COMPARACIONES).map((parte) => {
      const [segmento, anos, mes, letras] = parte.split(".");
      return {
        series: SERIES.filter((x) => (letras || "").includes(x.letra)).map((x) => x.clave),
        segmento: datos.series.some((s) => s.clave === segmento) ? segmento : undefined,
        anos: (anos || "").split("-").map(Number).filter((a) => ANOS.includes(a)),
        mes: Math.min(12, Math.max(0, +mes || 0)),
      };
    });
  }

  if (lista && plantilla && botonAnadir) {
    botonAnadir.addEventListener("click", () => {
      crearComparacion({}, true);
      guardar();
    });
    (leer() || [{}]).forEach((config) => crearComparacion(config, false));
  }

  // ---------- Primer dibujo y cambios de tamaño ----------

  dibujarVentas();
  dibujarError();
  moverIndicadores();
  primeraVez = false;

  let espera;
  let anchoPrevio = contVentas.clientWidth;
  new ResizeObserver(() => {
    if (contVentas.clientWidth === anchoPrevio) return;
    anchoPrevio = contVentas.clientWidth;
    clearTimeout(espera);
    espera = setTimeout(() => {
      dibujarVentas();
      dibujarError();
      comparaciones.forEach((c) => dibujarComparacion(c, false));
      moverIndicadores();
    }, 120);
  }).observe(contVentas);
})();
