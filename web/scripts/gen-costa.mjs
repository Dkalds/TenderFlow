// El mar de Resumen: la costa es hoy y cada curva, un día más.
//
//   node scripts/gen-costa.mjs
//
// Lee `scripts/datos/costa.json` (la línea de costa dibujada, en unidades de su
// `viewBox`) y escribe dos cosas:
//   - `public/costa/{ancha,alta}.svg`: el fondo, que no depende del dato. Va como
//     imagen para que no pese en el bundle ni en el HTML.
//   - `src/generated/costa-curvas.ts`: la curva de cada día,
//     que es donde la pantalla coloca los cierres.
//
// `ancha` se lee de izquierda a derecha y `alta`, la del teléfono, de arriba
// abajo: es el mismo cálculo con los ejes cambiados.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const ruta = (p) => fileURLToPath(new URL(p, import.meta.url));

const DIAS = 30;
/** Todo lo que cierra pasado el horizonte va en una sola curva, sin medida. */
const LEJOS = { ancha: 40, alta: 36.4 };
/** Curvas que llevan su nombre y dónde se abren para que quepa. */
const MARCADAS = [7, 15, 30];
const HUECO = { ancha: { en: [114, 120, 120], medio: 58 }, alta: { en: [360, 360, 360], medio: 26 } };

const FORMA = {
  ancha: {
    v: 1,
    sigma: [8, 34],
    onda: [
      [0.5, 1.5, 0.3, 1],
      [-0.7, 2.6, 1.9, 0.55],
      [0.9, -3.9, 4, 0.3],
    ],
    alzado: 13,
    tierra: [1.1, 2.6, 4.6],
    espuma: [
      [0.42, 0.5],
      [0.95, 0.26],
      [1.6, 0.13],
    ],
    halo: 17,
  },
  alta: {
    v: 0,
    sigma: [4, 16],
    onda: [
      [1.7, 0.4, 0.2, 1],
      [3.1, -0.6, 2.2, 0.5],
    ],
    alzado: 5,
    tierra: [1.3, 3, 5.2],
    espuma: [
      [0.55, 0.5],
      [1.15, 0.26],
      [1.9, 0.13],
    ],
    halo: 14,
  },
};

// Fondo: del verde de la orilla al casi negro del horizonte.
const BORDES = [1, 2, 3.2, 4.6, 7, 9, 11, 13, 15, 18, 21.5, 25.5, 30, 35, 41];
const TONOS = [0.48, 0.42, 0.36, 0.31, 0.25, 0.205, 0.17, 0.135, 0.1, 0.065, 0.03, -0.15, -0.35, -0.6, -0.8, -1];
const PINO = [12, 44, 37];
const VIVO = [82, 203, 151];
const HONDO = [6, 25, 21];
const tono = (k) =>
  `rgb(${PINO.map((c, i) => Math.round(c + ((k >= 0 ? VIVO : HONDO)[i] - c) * Math.abs(k))).join(" ")})`;

const PASO = 2.5;
const MARGEN = 90;
const acotar = (x) => Math.min(1, Math.max(0, x));

/** Desenfoque gaussiano separable sobre una rejilla plana de `nx` columnas. */
function desenfocar(malla, nx, ny, sigma) {
  const r = Math.ceil(sigma * 4);
  const nucleo = Array.from({ length: 2 * r + 1 }, (_, i) => Math.exp(-((i - r) ** 2) / (2 * sigma * sigma)));
  const suma = nucleo.reduce((a, b) => a + b, 0);
  const pasar = (entrada, n, m, idx) => {
    const salida = new Float64Array(entrada.length);
    for (let j = 0; j < m; j++)
      for (let i = 0; i < n; i++) {
        let s = 0;
        for (let k = -r; k <= r; k++) s += nucleo[k + r] * entrada[idx(Math.min(n - 1, Math.max(0, i + k)), j)];
        salida[idx(i, j)] = s / suma;
      }
    return salida;
  };
  return pasar(
    pasar(malla, nx, ny, (i, j) => j * nx + i),
    ny,
    nx,
    (i, j) => i * nx + j,
  );
}

function simplificar(p, tolerancia) {
  if (p.length < 3) return p;
  const [x1, y1] = p[0];
  const [x2, y2] = p.at(-1);
  const largo = Math.hypot(x2 - x1, y2 - y1);
  let peor = 0;
  let indice = 0;
  for (let i = 1; i < p.length - 1; i++) {
    const [x, y] = p[i];
    const d = largo ? Math.abs((y2 - y1) * x - (x2 - x1) * y + x2 * y1 - y2 * x1) / largo : Math.hypot(x - x1, y - y1);
    if (d > peor) [peor, indice] = [d, i];
  }
  if (peor <= tolerancia) return [p[0], p.at(-1)];
  return [...simplificar(p.slice(0, indice + 1), tolerancia).slice(0, -1), ...simplificar(p.slice(indice), tolerancia)];
}

const n = (x) => String(Math.round(x * 10) / 10);
const par = ([x, y]) => `${n(x)} ${n(y)}`;
const recto = (p, tolerancia = 0.25) => `M${simplificar(p, tolerancia).map(par).join("L")}`;
/** Cuadráticas por los puntos medios: la misma curva, sin esquinas. */
function suave(curva, tolerancia = 0.3) {
  const p = simplificar(curva, tolerancia);
  if (p.length < 4) return recto(curva, tolerancia);
  let d = `M${par(p[0])}`;
  for (let i = 1; i < p.length - 1; i++) {
    const fin = i === p.length - 2 ? p.at(-1) : [(p[i][0] + p[i + 1][0]) / 2, (p[i][1] + p[i + 1][1]) / 2];
    d += `Q${par(p[i])} ${par(fin)}`;
  }
  return d;
}

function carta(nombre, { ancho, alto, porDia, costa }) {
  const forma = FORMA[nombre];
  const v = forma.v; // el eje a lo largo de la costa; el otro es el que se adentra en el mar
  const u = 1 - v;
  const nx = Math.floor((ancho + 2 * MARGEN) / PASO) + 1;
  const ny = Math.floor((alto + 2 * MARGEN) / PASO) + 1;
  const coord = (i) => -MARGEN + i * PASO;

  // Orilla a cada altura: con qué valor de `u` empieza el mar.
  const orilla = (en) => {
    let u0 = -Infinity;
    for (let i = 0; i + 1 < costa.length; i++) {
      const [a, b] = [costa[i], costa[i + 1]];
      if (a[v] > en !== b[v] > en) u0 = Math.max(u0, a[u] + ((en - a[v]) / (b[v] - a[v])) * (b[u] - a[u]));
    }
    return u0 === -Infinity ? (en < costa[0][v] === costa[0][v] < costa.at(-1)[v] ? costa[0][u] : costa.at(-1)[u]) : u0;
  };
  const orillas = Array.from({ length: v ? ny : nx }, (_, i) => orilla(coord(i)));

  const distancia = new Float64Array(nx * ny);
  for (let j = 0; j < ny; j++)
    for (let i = 0; i < nx; i++) {
      const x = coord(i);
      const y = coord(j);
      let d2 = Infinity;
      for (let k = 0; k + 1 < costa.length; k++) {
        const [ax, ay] = costa[k];
        const dx = costa[k + 1][0] - ax;
        const dy = costa[k + 1][1] - ay;
        const t = acotar(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1));
        d2 = Math.min(d2, (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2);
      }
      const enTierra = v ? x < orillas[j] : y < orillas[i];
      distancia[j * nx + i] = enTierra ? -Math.sqrt(d2) : Math.sqrt(d2);
    }

  // Cerca de la orilla cada día copia la costa; lejos, se suaviza y ondula. La
  // distancia media se conserva: el día sigue midiendo lo mismo.
  const [s1, s2] = forma.sigma.map((s) => desenfocar(distancia, nx, ny, s / PASO));
  const dia = distancia.map((d, k) => {
    const x = coord(k % nx);
    const y = coord(Math.floor(k / nx));
    const w = acotar(d / (9 * porDia));
    const w1 = acotar(d / (1.2 * porDia));
    const onda = forma.onda.reduce((s, [a, b, f, c]) => s + Math.sin((x * a) / 100 + (y * b) / 100 + f) * c, 0);
    const liso = (1 - w1) * d + w1 * ((1 - w) * s1[k] + w * s2[k]);
    return (liso + onda * acotar(d / (24 * porDia)) * forma.alzado) / porDia;
  });

  /** La curva del día `t`: a cada altura, el cruce más mar adentro. */
  function linea(t) {
    const [nu, nv] = v ? [nx, ny] : [ny, nx];
    const celda = (iu, iv) => dia[v ? iv * nx + iu : iu * nx + iv];
    const puntos = [];
    for (let iv = 0; iv < nv; iv++) {
      for (let iu = nu - 2; iu >= 0; iu--) {
        const a = celda(iu, iv);
        const b = celda(iu + 1, iv);
        if (a <= t && b > t) {
          const pu = coord(iu) + ((t - a) / (b - a)) * PASO;
          puntos.push(v ? [pu, coord(iv)] : [coord(iv), pu]);
          break;
        }
      }
    }
    return puntos;
  }

  const fin = v ? alto : ancho;
  const lejos = (v ? ancho : alto) + MARGEN;
  const enOrden = costa[0][v] < costa.at(-1)[v] ? costa : costa.toReversed();
  /** Todo lo que queda de una curva hacia el horizonte. */
  const mar = (curva) => {
    const cierre = [
      [lejos, curva.at(-1)[v]],
      [lejos, curva[0][v]],
    ].map(([pu, pv]) => (v ? [pu, pv] : [pv, pu]));
    return `${recto(curva)}L${cierre.map(par).join("L")}Z`;
  };

  // Las curvas con nombre se abren donde va el rótulo.
  const rotulos = MARCADAS.map((t, i) => {
    const curva = linea(t);
    const en = HUECO[nombre].en[i];
    const centro = curva.reduce((m, p) => (Math.abs(p[v] - en) < Math.abs(m[v] - en) ? p : m));
    const cerca = (p) => Math.hypot(p[0] - centro[0], p[1] - centro[1]) < HUECO[nombre].medio;
    const desde = curva.findIndex(cerca);
    const hasta = curva.findLastIndex(cerca);
    const [a, b] = [curva[desde], curva[hasta]];
    const giro = (((Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI + 270) % 180) - 90;
    return {
      dia: t,
      x: Number(n(centro[0])),
      y: Number(n(centro[1])),
      giro: Number(n(giro)),
      d: suave(curva.slice(0, desde + 1)) + suave(curva.slice(hasta)),
    };
  });

  const trazo = 'fill="none" vector-effect="non-scaling-stroke"';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${ancho} ${alto}" preserveAspectRatio="none">
<!-- Generado por scripts/gen-costa.mjs. No editar a mano. -->
<path fill="rgb(12 44 37)" d="M0 0H${ancho}V${alto}H0Z"/>
<path stroke="#e1eae4" stroke-opacity=".07" ${trazo} d="${forma.tierra.map((t) => suave(linea(-t))).join("")}"/>
<clipPath id="agua"><path d="${mar(enOrden)}"/></clipPath>
<path fill="${tono(TONOS[0])}" d="${mar(enOrden)}"/>
${BORDES.map((t, i) => `<path fill="${tono(TONOS[i + 1])}" d="${mar(linea(t))}"/>`).join("\n")}
<path stroke="#e1eae4" stroke-opacity=".13" ${trazo} d="${Array.from({ length: DIAS }, (_, i) => i + 1)
    .filter((t) => !MARCADAS.includes(t))
    .map((t) => suave(linea(t)))
    .join("")}"/>
<linearGradient id="sube" gradientUnits="userSpaceOnUse" x1="0" y1="${v ? 36 : 0}" x2="0" y2="${v ? 84 : 1}"><stop offset="0" stop-color="#e1eae4" stop-opacity=".12"/><stop offset="1" stop-color="#e1eae4" stop-opacity=".62"/></linearGradient>
<path stroke="url(#sube)" stroke-width="1.25" ${trazo} d="${rotulos.map((r) => r.d).join("")}"/>
<path stroke="#fbd037" stroke-opacity=".22" stroke-width="${forma.halo}" stroke-linejoin="round" clip-path="url(#agua)" ${trazo} d="${recto(enOrden)}"/>
${forma.espuma.map(([t, o]) => `<path stroke="#fbd037" stroke-opacity="${o}" stroke-width="1.25" ${trazo} d="${suave(linea(t), 0.25)}"/>`).join("\n")}
<path stroke="#fbd037" stroke-width="2.5" stroke-linejoin="round" ${trazo} d="${recto(enOrden)}"/>
</svg>
`;
  mkdirSync(ruta("../public/costa"), { recursive: true });
  writeFileSync(ruta(`../public/costa/${nombre}.svg`), svg);

  const visible = (curva) => curva.filter((p) => p[v] >= -PASO && p[v] <= fin + PASO);
  const plana = (curva) => simplificar(visible(curva), 0.6).flatMap((p) => p.map(Math.round));
  return {
    ancho,
    alto,
    curvas: [enOrden, ...Array.from({ length: DIAS }, (_, i) => linea(i + 1))].map(plana),
    lejos: plana(linea(LEJOS[nombre])),
    rotulos: rotulos.map(({ d: _, ...r }) => r),
  };
}

const datos = JSON.parse(readFileSync(ruta("datos/costa.json"), "utf8"));
const cartas = Object.fromEntries(Object.entries(datos).map(([nombre, d]) => [nombre, carta(nombre, d)]));

writeFileSync(
  ruta("../src/generated/costa-curvas.ts"),
  `// Generado por scripts/gen-costa.mjs. No editar a mano.

export interface Curvas {
  readonly ancho: number;
  readonly alto: number;
  /** La curva de cada día, de hoy (0) a ${DIAS}: \`x, y, x, y…\` en unidades del dibujo. */
  readonly curvas: readonly (readonly number[])[];
  /** Donde va lo que cierra pasado el horizonte. */
  readonly lejos: readonly number[];
  /** Las curvas con nombre y el hueco que el fondo les deja. */
  readonly rotulos: readonly { readonly dia: number; readonly x: number; readonly y: number; readonly giro: number }[];
}

${Object.entries(cartas)
  .map(([nombre, c]) => `export const COSTA_${nombre.toUpperCase()}: Curvas = ${JSON.stringify(c)};`)
  .join("\n\n")}
`,
);
