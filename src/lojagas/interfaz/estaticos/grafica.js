// Gráficas del tablero: ventas mensuales con el pronóstico, y error de cada mes validado.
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
  const formato = (v, d = 0) =>
    v == null ? "—" : v.toLocaleString("es-EC", { minimumFractionDigits: d, maximumFractionDigits: d });
  const mesCorto = (m) => `${MESES[+m.slice(5) - 1]} ${m.slice(2, 4)}`;
  const mesLargo = (m) => `${MESES_LARGOS[+m.slice(5) - 1]} ${m.slice(0, 4)}`;
  const error = (p, real) => (p == null || real == null ? null : ((p - real) / real) * 100);
  const sinMovimiento = matchMedia("(prefers-reduced-motion: reduce)");
  const nombreSerie = (s) => (s.clave === "total" ? "del total" : `del segmento ${s.nombre.toLowerCase()}`);

  function el(nombre, atributos = {}, padre) {
    const nodo = document.createElementNS(NS, nombre);
    for (const [k, v] of Object.entries(atributos)) nodo.setAttribute(k, v);
    if (padre) padre.appendChild(nodo);
    return nodo;
  }

  // Marcas de eje "redondas" (1, 2, 2,5 o 5 × 10^n) que cubren [min, max]
  function marcas(min, max, cuantas = 5) {
    const paso0 = (max - min) / cuantas;
    const pot = 10 ** Math.floor(Math.log10(paso0));
    const paso = [1, 2, 2.5, 5, 10].map((f) => f * pot).find((p) => p >= paso0);
    const desde = Math.floor(min / paso) * paso;
    const hasta = Math.ceil(max / paso) * paso;
    const lista = [];
    for (let v = desde; v <= hasta + paso / 2; v += paso) lista.push(+v.toFixed(6));
    return lista;
  }

  // Trazo de una serie; los meses sin valor la cortan en vez de unirla con una recta engañosa
  function trazo(puntos, x, y, clave) {
    let d = "";
    let abierto = false;
    puntos.forEach((p, i) => {
      if (p[clave] == null) { abierto = false; return; }
      d += `${abierto ? "L" : "M"}${x(i).toFixed(1)},${y(p[clave]).toFixed(1)}`;
      abierto = true;
    });
    return d;
  }

  // ---------- Globo (tooltip) compartido por las dos gráficas ----------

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

  function fila(clase, nombre, valor, extra = "") {
    return `<div class="fila"><span class="marca-serie" style="background:var(--serie-${clase})"></span>` +
      `<span>${nombre}</span><span class="valor">${valor}${extra}</span></div>`;
  }

  // Cursor por teclado: las flechas recorren los meses de una gráfica enfocada
  function teclado(nodo, total, mover, salir) {
    let indice = null;
    nodo.addEventListener("keydown", (e) => {
      const pasos = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity };
      if (e.key === "Escape") { indice = null; salir(); return; }
      if (!(e.key in pasos)) return;
      e.preventDefault();
      const n = total();
      indice = indice == null ? n - 1 : Math.max(0, Math.min(n - 1, indice + pasos[e.key]));
      mover(indice);
    });
    nodo.addEventListener("blur", () => { indice = null; salir(); });
  }

  // ---------- Ventas mensuales y pronóstico ----------

  const contVentas = document.getElementById("grafica-ventas");
  const contError = document.getElementById("grafica-error");
  const globoVentas = globo(contVentas);
  const globoError = contError ? globo(contError) : null;
  let actual = datos.series[0].clave;
  let primeraVez = true;

  function dibujarVentas() {
    const serie = datos.series.find((s) => s.clave === actual);
    const puntos = serie.puntos;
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

    // Zonas: los meses de validación del modelo y el mes pronosticado
    const ultimoVendido = puntos.map((p) => p.vendido != null).lastIndexOf(true);
    const conPronostico = puntos.map((p, i) => (p.sistema != null && p.vendido != null ? i : -1)).filter((i) => i >= 0);
    const zonas = el("g", {}, svg);
    if (conPronostico.length) {
      const a = conPronostico[0];
      const b = conPronostico[conPronostico.length - 1];
      el("rect", { class: "zona", x: x(a) - 6, y: m.arriba - 18, width: x(b) - x(a) + 12, height: alto - m.arriba - m.abajo + 18, rx: 8 }, zonas);
      const t = el("text", { class: "zona-texto", x: x(a) + 2, y: m.arriba - 5 }, zonas);
      t.textContent = "Pronósticos ya medidos";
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
      const tx = el("text", { x: m.izquierda - 10, y: y(t) + 4, "text-anchor": "end" }, eje);
      tx.textContent = formato(t);
    });
    const cadaCuanto = ancho < 560 ? 12 : 6;
    puntos.forEach((p, i) => {
      const mes = +p.mes.slice(5);
      if ((mes - 1) % cadaCuanto !== 0 && i !== n - 1) return;
      if (i === n - 1 && (mes - 1) % cadaCuanto !== 0 && n > 1 && x(n - 1) - x(i - ((mes - 1) % cadaCuanto)) < 44) return;
      const tx = el("text", { x: x(i), y: alto - 8, "text-anchor": "middle" }, eje);
      tx.textContent = mes === 1 ? p.mes.slice(0, 4) : mesCorto(p.mes);
    });
    const tituloEje = el("text", { x: m.izquierda - 10, y: m.arriba - 14, "text-anchor": "end" }, eje);
    tituloEje.textContent = "t";

    // Series: método actual debajo, lo vendido y el sistema encima
    const lineas = el("g", {}, svg);
    el("path", { class: "linea actual", d: trazo(puntos, x, y, "actual") }, lineas);
    el("path", { class: "linea vendido trazo", d: trazo(puntos, x, y, "vendido"), pathLength: 1 }, lineas);
    el("path", { class: "linea sistema trazo", d: trazo(puntos, x, y, "sistema"), pathLength: 1 }, lineas);

    // El pronóstico: rango esperado, proyección desde el último mes vendido y su valor rotulado
    const final = el("g", { class: "final" }, svg);
    const ultimo = puntos[n - 1];
    if (futuros.length && ultimo.sistema != null) {
      const xf = x(n - 1);
      if (serie.rango) {
        const [bajo, alto_] = serie.rango;
        el("rect", { class: "banda", x: xf - 9, y: y(alto_), width: 18, height: Math.max(2, y(bajo) - y(alto_)), rx: 6 }, final);
        el("line", { class: "bigote", x1: xf, x2: xf, y1: y(alto_), y2: y(bajo) }, final);
      }
      if (ultimoVendido >= 0) {
        const pv = puntos[ultimoVendido];
        el("path", { class: "proyeccion", d: `M${x(ultimoVendido)},${y(pv.vendido)}L${xf},${y(ultimo.sistema)}` }, final);
      }
      if (ultimo.actual != null) el("circle", { class: "punto actual", cx: xf, cy: y(ultimo.actual), r: 4.5 }, final);
      el("circle", { class: "punto sistema", cx: xf, cy: y(ultimo.sistema), r: 6 }, final);
      const r1 = el("text", { class: "rotulo", x: xf + 12, y: y(ultimo.sistema) + 4 }, final);
      r1.textContent = `${formato(ultimo.sistema)} t`;
      const r2 = el("text", { class: "rotulo-sub", x: xf + 12, y: y(ultimo.sistema) + 19 }, final);
      r2.textContent = mesCorto(ultimo.mes);
    } else if (ultimoVendido >= 0) {
      const pv = puntos[ultimoVendido];
      el("circle", { class: "punto vendido", cx: x(ultimoVendido), cy: y(pv.vendido), r: 4.5 }, final);
    }

    // Cursor y área sensible: más grande que las marcas, toda la altura del gráfico
    const cursor = el("g", { opacity: 0 }, svg);
    el("line", { class: "cursor", y1: m.arriba - 4, y2: alto - m.abajo }, cursor);
    const marcasCursor = ["vendido", "actual", "sistema"].map((c) =>
      el("circle", { class: `punto ${c}`, r: 4.5 }, cursor),
    );
    el("rect", { x: 0, y: 0, width: ancho, height: alto, fill: "transparent" }, svg);

    function mostrar(i) {
      const p = puntos[i];
      cursor.setAttribute("opacity", 1);
      cursor.firstChild.setAttribute("x1", x(i));
      cursor.firstChild.setAttribute("x2", x(i));
      ["vendido", "actual", "sistema"].forEach((c, k) => {
        const c_ = marcasCursor[k];
        c_.style.display = p[c] == null ? "none" : "";
        if (p[c] != null) { c_.setAttribute("cx", x(i)); c_.setAttribute("cy", y(p[c])); }
      });
      const e = (v) => {
        const err = error(v, p.vendido);
        return err == null ? "" : `<span class="error">${err > 0 ? "+" : ""}${formato(err, 1)} %</span>`;
      };
      let html = `<div class="mes">${mesLargo(p.mes)}${i > ultimoVendido ? " · pronóstico" : ""}</div>`;
      if (p.vendido != null) html += fila("vendido", "Vendido", `${formato(p.vendido)} t`);
      if (p.sistema != null) html += fila("sistema", "Sistema", `${formato(p.sistema)} t`, e(p.sistema));
      if (p.actual != null) html += fila("actual", "Método actual", `${formato(p.actual)} t`, e(p.actual));
      if (i === n - 1 && i > ultimoVendido && serie.rango)
        html += `<div class="fila"><span></span><span>Rango esperado</span><span class="valor">${formato(serie.rango[0])} a ${formato(serie.rango[1])}</span></div>`;
      const escala = contVentas.clientWidth / ancho;
      const yRef = [p.sistema, p.vendido, p.actual].find((v) => v != null);
      globoVentas.mostrar(html, x(i) * escala, y(yRef) * escala);
    }
    function ocultar() { cursor.setAttribute("opacity", 0); globoVentas.ocultar(); }

    svg.addEventListener("pointermove", (ev) => {
      const caja = svg.getBoundingClientRect();
      const px = ((ev.clientX - caja.left) / caja.width) * ancho;
      const i = Math.round(((px - m.izquierda) / (ancho - m.izquierda - m.derecha)) * (n - 1));
      mostrar(Math.max(0, Math.min(n - 1, i)));
    });
    svg.addEventListener("pointerleave", ocultar);
    contVentas._teclado = { total: () => n, mostrar, ocultar };

    contVentas.querySelector("svg")?.remove();
    contVentas.prepend(svg);
    contVentas.setAttribute("aria-label",
      `Ventas mensuales ${nombreSerie(serie)} en toneladas, de ${mesLargo(puntos[0].mes)} a ${mesLargo(puntos[n - 1].mes)}. ` +
      (futuros.length && ultimo.sistema != null ? `Pronóstico de ${mesLargo(ultimo.mes)}: ${formato(ultimo.sistema)} toneladas.` : ""));

    if (primeraVez && !sinMovimiento.matches) {
      contVentas.classList.add("dibujar");
      setTimeout(() => contVentas.classList.remove("dibujar"), 1400);
    } else if (!primeraVez) {
      // Cambio de segmento: un fundido corto, con un poco de desenfoque para que se lea como
      // una sola transformación y no como dos gráficas superpuestas
      svg.animate(
        sinMovimiento.matches
          ? [{ opacity: 0 }, { opacity: 1 }]
          : [{ opacity: 0, filter: "blur(3px)", transform: "translateY(4px)" }, { opacity: 1, filter: "blur(0)", transform: "none" }],
        { duration: 240, easing: "cubic-bezier(0.23, 1, 0.32, 1)" },
      );
    }
  }

  teclado(contVentas, () => contVentas._teclado.total(), (i) => contVentas._teclado.mostrar(i), () => contVentas._teclado.ocultar());

  // ---------- Error de cada mes medido ----------

  function dibujarError() {
    if (!contError) return;
    const serie = datos.series.find((s) => s.clave === actual);
    const meses = serie.puntos.filter((p) => p.vendido != null && p.sistema != null && p.actual != null);
    const resumen = document.getElementById("resumen-error");
    const wape = datos.error[actual];
    if (resumen) {
      resumen.innerHTML = wape
        ? `<span class="chip chip-serie"><i style="background:var(--serie-sistema)"></i>Sistema ${formato(wape.sistema, 2)} %</span>` +
          `<span class="chip chip-serie"><i style="background:var(--serie-actual)"></i>Método actual ${formato(wape.actual, 2)} %</span>`
        : "";
    }
    contError.querySelector("svg")?.remove();
    if (!meses.length) return;

    const ancho = Math.max(320, contError.clientWidth);
    const alto = 180;
    const m = { arriba: 12, derecha: 8, abajo: 26, izquierda: 52 };
    const errores = meses.map((p) => ({ mes: p.mes, s: Math.abs(error(p.sistema, p.vendido)), a: Math.abs(error(p.actual, p.vendido)), p }));
    const ticks = marcas(0, Math.max(...errores.flatMap((e) => [e.s, e.a])) * 1.05, 4);
    const tope = ticks[ticks.length - 1];
    const banda = (ancho - m.izquierda - m.derecha) / errores.length;
    const barra = Math.max(2, Math.min(14, (banda - 6) / 2 - 1));
    const y = (v) => m.arriba + (1 - v / tope) * (alto - m.arriba - m.abajo);

    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, "aria-hidden": "true" });
    const resaltado = el("rect", { class: "resaltado", y: m.arriba - 4, height: alto - m.arriba - m.abajo + 4, width: banda, rx: 6, opacity: 0 }, svg);
    const rejilla = el("g", { class: "rejilla" }, svg);
    const eje = el("g", { class: "eje" }, svg);
    ticks.forEach((t) => {
      el("line", { x1: m.izquierda, x2: ancho - m.derecha, y1: y(t), y2: y(t) }, rejilla);
      const tx = el("text", { x: m.izquierda - 10, y: y(t) + 4, "text-anchor": "end" }, eje);
      tx.textContent = `${formato(t, t < 10 && t % 1 ? 1 : 0)} %`;
    });
    // Barras con el extremo de dato redondeado y la base recta, 2 px de separación entre pares
    const barraRedonda = (x0, v, clase) => {
      const top = y(v);
      const base = y(0);
      const r = Math.min(3, (base - top) / 2, barra / 2);
      el("path", {
        class: clase,
        d: `M${x0},${base}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x0 + barra - r}Q${x0 + barra},${top} ${x0 + barra},${top + r}V${base}Z`,
      }, svg);
    };
    errores.forEach((e, i) => {
      const centro = m.izquierda + banda * (i + 0.5);
      barraRedonda(centro - barra - 1, e.s, "barra-sistema");
      barraRedonda(centro + 1, e.a, "barra-actual");
      const mes = +e.mes.slice(5);
      if (errores.length <= 12 || (mes - 1) % 3 === 0) {
        const tx = el("text", { x: centro, y: alto - 8, "text-anchor": "middle" }, eje);
        tx.textContent = mes === 1 ? e.mes.slice(0, 4) : mesCorto(e.mes).slice(0, 3);
      }
    });
    el("line", { class: "base", x1: m.izquierda, x2: ancho - m.derecha, y1: y(0), y2: y(0) }, svg);
    el("rect", { x: 0, y: 0, width: ancho, height: alto, fill: "transparent" }, svg);

    function mostrar(i) {
      const e = errores[i];
      resaltado.setAttribute("x", m.izquierda + banda * i);
      resaltado.setAttribute("opacity", 1);
      const mejor = e.s <= e.a ? "Acertó más el sistema" : "Acertó más el método actual";
      const html = `<div class="mes">${mesLargo(e.mes)}</div>` +
        fila("sistema", "Error del sistema", `${formato(e.s, 1)} %`) +
        fila("actual", "Error del método actual", `${formato(e.a, 1)} %`) +
        `<div class="fila"><span></span><span class="error">${mejor}</span><span></span></div>`;
      const escala = contError.clientWidth / ancho;
      globoError.mostrar(html, (m.izquierda + banda * (i + 0.5)) * escala, y(Math.max(e.s, e.a)) * escala);
    }
    function ocultar() { resaltado.setAttribute("opacity", 0); globoError.ocultar(); }
    svg.addEventListener("pointermove", (ev) => {
      const caja = svg.getBoundingClientRect();
      const px = ((ev.clientX - caja.left) / caja.width) * ancho;
      mostrar(Math.max(0, Math.min(errores.length - 1, Math.floor((px - m.izquierda) / banda))));
    });
    svg.addEventListener("pointerleave", ocultar);
    contError._teclado = { total: () => errores.length, mostrar, ocultar };
    contError.prepend(svg);
    contError.setAttribute("aria-label",
      `Error de cada mes medido, del sistema y del método actual, ${nombreSerie(serie)}.` +
      (wape ? ` En promedio: ${formato(wape.sistema, 2)} % el sistema y ${formato(wape.actual, 2)} % el método actual.` : ""));
  }

  if (contError) {
    teclado(contError, () => contError._teclado?.total() ?? 0, (i) => contError._teclado.mostrar(i), () => contError._teclado?.ocultar());
  }

  // ---------- Selector de segmento ----------

  const selector = document.getElementById("selector-segmento");
  const indicador = selector?.querySelector(".selector-indicador");
  function moverIndicador(instantaneo) {
    const boton = selector.querySelector('[aria-pressed="true"]');
    if (!boton || !indicador) return;
    if (instantaneo) indicador.style.transition = "none";
    indicador.style.width = `${boton.offsetWidth}px`;
    indicador.style.transform = `translateX(${boton.offsetLeft}px)`;
    if (instantaneo) requestAnimationFrame(() => { indicador.style.transition = ""; });
  }
  selector?.addEventListener("click", (ev) => {
    const boton = ev.target.closest("button[data-segmento]");
    if (!boton || boton.dataset.segmento === actual) return;
    selector.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b === boton));
    actual = boton.dataset.segmento;
    moverIndicador(false);
    dibujarVentas();
    dibujarError();
  });

  function todo() {
    dibujarVentas();
    dibujarError();
    if (selector) moverIndicador(true);
    primeraVez = false;
  }
  todo();
  let espera;
  let anchoPrevio = contVentas.clientWidth;
  new ResizeObserver(() => {
    if (contVentas.clientWidth === anchoPrevio) return;
    anchoPrevio = contVentas.clientWidth;
    clearTimeout(espera);
    espera = setTimeout(() => { dibujarVentas(); dibujarError(); if (selector) moverIndicador(true); }, 120);
  }).observe(contVentas);
})();
