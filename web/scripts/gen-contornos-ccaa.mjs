// Contornos de las comunidades para el mapa, en coordenadas de un `viewBox`.
//
//   node scripts/gen-contornos-ccaa.mjs
//
// Lee `scripts/datos/spain-ccaa.json` (GeoJSON) y escribe
// `src/components/charts/contornos-ccaa.ts`. Se hace una vez y no en el
// navegador: el GeoJSON pesa 164 KB y tres cuartas partes son islotes de menos
// de un píxel. Ya proyectado, el mapa se pinta en servidor y sin peticiones.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const ruta = (p) => fileURLToPath(new URL(p, import.meta.url));

const ANCHO = 1000;
const ESCALA = 95; // unidades del viewBox por grado de latitud
const TOLERANCIA = 0.5; // simplificación de Douglas-Peucker, en unidades
const AREA_MINIMA = 6; // un islote menor no se ve ni a pantalla completa

// Nombre del fichero -> nombre que usa la aplicación.
const NOMBRES = {
  Andalucia: "Andalucía",
  Aragon: "Aragón",
  Asturias: "Asturias",
  Baleares: "Islas Baleares",
  Canarias: "Canarias",
  Cantabria: "Cantabria",
  "Castilla-La Mancha": "Castilla-La Mancha",
  "Castilla-Leon": "Castilla y León",
  Cataluña: "Cataluña",
  Extremadura: "Extremadura",
  Galicia: "Galicia",
  "La Rioja": "La Rioja",
  Madrid: "Madrid",
  Murcia: "Murcia",
  Navarra: "Navarra",
  "Pais Vasco": "País Vasco",
  Valencia: "Comunidad Valenciana",
};

const rad = (g) => (g * Math.PI) / 180;
const peninsula = ([lon, lat]) => [(lon + 9.4) * Math.cos(rad(40)) * ESCALA, (43.9 - lat) * ESCALA];
// Canarias, a la misma escala y en su recuadro, bajo Baleares.
const canarias = ([lon, lat]) => [578 + (lon + 18.2) * Math.cos(rad(28.5)) * ESCALA, 610 + (29.5 - lat) * ESCALA];

const area = (p) =>
  p.reduce((s, [x, y], i) => {
    const [x2, y2] = p[(i + 1) % p.length];
    return s + (x * y2 - x2 * y) / 2;
  }, 0);

function centroide(p) {
  let cx = 0;
  let cy = 0;
  for (let i = 0; i < p.length; i++) {
    const [x, y] = p[i];
    const [x2, y2] = p[(i + 1) % p.length];
    const k = x * y2 - x2 * y;
    cx += (x + x2) * k;
    cy += (y + y2) * k;
  }
  const a = area(p) * 6;
  return [cx / a, cy / a];
}

// Dónde va la cifra: a la altura del centroide y en medio del tramo más ancho.
// El centroide a secas cae junto al borde en una comunidad curva (Valencia).
function sitioCifra(p) {
  const [, y] = centroide(p);
  const cortes = p
    .flatMap(([x1, y1], i) => {
      const [x2, y2] = p[(i + 1) % p.length];
      return y1 > y !== y2 > y ? [x1 + ((y - y1) / (y2 - y1)) * (x2 - x1)] : [];
    })
    .sort((a, b) => a - b);
  let mejor = [0, 0];
  for (let i = 0; i + 1 < cortes.length; i += 2) {
    if (cortes[i + 1] - cortes[i] > mejor[1] - mejor[0]) mejor = [cortes[i], cortes[i + 1]];
  }
  return [(mejor[0] + mejor[1]) / 2, y];
}

function simplificar(p) {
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
  if (peor <= TOLERANCIA) return [p[0], p.at(-1)];
  return [...simplificar(p.slice(0, indice + 1)).slice(0, -1), ...simplificar(p.slice(indice))];
}

const n = (x) => String(Math.round(x * 10) / 10);
const trazo = (p) => `M${p.map(([x, y]) => `${n(x)} ${n(y)}`).join("L")}Z`;

const geo = JSON.parse(readFileSync(ruta("datos/spain-ccaa.json"), "utf8"));
const contornos = [];
for (const { properties, geometry } of geo.features) {
  // Ceuta y Melilla llegan sin contorno útil (tres puntos y dos): el mapa las
  // pinta como un punto en su sitio.
  if (properties.name === "Ceuta" || properties.name === "Melilla") continue;
  const nombre = NOMBRES[properties.name];
  if (!nombre) throw new Error(`Comunidad sin nombre canónico: ${properties.name}`);
  const proyectar = nombre === "Canarias" ? canarias : peninsula;
  const anillos = (geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates)
    .flat()
    .map((anillo) => anillo.map(proyectar))
    .sort((a, b) => Math.abs(area(b)) - Math.abs(area(a)));
  const visibles = anillos.filter((a, i) => i === 0 || Math.abs(area(a)) >= AREA_MINIMA);
  const [x, y] = sitioCifra(anillos[0]);
  contornos.push({
    nombre,
    d: visibles.map((a) => trazo(simplificar(a))).join(""),
    x: Math.round(x),
    y: Math.round(y),
  });
}
contornos.sort((a, b) => a.nombre.localeCompare(b.nombre, "es"));

const ciudades = [
  ["Ceuta", [-5.32, 35.89]],
  ["Melilla", [-2.95, 35.29]],
].map(([nombre, lonLat]) => {
  const [x, y] = peninsula(lonLat);
  return { nombre, x: Math.round(x), y: Math.round(y) };
});

writeFileSync(
  ruta("../src/components/charts/contornos-ccaa.ts"),
  `// Generado por scripts/gen-contornos-ccaa.mjs. No editar a mano.

export const VIEWBOX_ESPANA = "0 0 ${ANCHO} 840";

/** \`x\`/\`y\`: el centro de la pieza mayor, donde va su cifra. */
export const CONTORNOS_CCAA: readonly { nombre: string; d: string; x: number; y: number }[] = ${JSON.stringify(contornos, null, 2)};

/** Las dos ciudades autónomas, que a esta escala son un punto. */
export const CIUDADES_AUTONOMAS: readonly { nombre: string; x: number; y: number }[] = ${JSON.stringify(ciudades, null, 2)};
`,
);
