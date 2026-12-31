/**
 * La geometría del río de «En juego»: cinco fases, el dique del Go/No-Go entre
 * la decisión y la oferta, y el mar de lo ganado.
 *
 * Lo único que dice datos es el **ancho** del agua: el importe de cada fase a
 * una misma escala, y lo ganado con ella hasta su tope. El meandro y las ondas de la orilla son dibujo, y por eso
 * son fijos y pequeños: dos fases con el mismo importe miden lo mismo.
 *
 * Todo sale en cadenas para `<path d>` y en coordenadas del lienzo, sin tocar el
 * DOM: así se prueba sin navegador.
 */

/** El lienzo de escritorio; el SVG se estira, así que lo de encima se coloca en %. */
export const LIENZO = { ancho: 1348, alto: 404 } as const;
/** El tramo de cada fase en móvil: 112 px de ancho y el alto de su bloque. */
export const TRAMO_MOVIL = { ancho: 112, alto: 100 } as const;

/** Un hilo de agua aunque la fase esté vacía: el cauce no se corta. */
const HILO = 2.6;
/**
 * Medio ancho máximo por tramo (las cinco fases y lo ganado). Los dos primeros
 * pasan por debajo del titular: más anchos, el agua taparía la frase.
 */
const TOPES = [46, 60, 78, 78, 78, 78] as const;
/** Dónde cambia de ancho entre un tramo y el siguiente. El tercero es el dique: ahí el salto es seco. */
const CAMBIOS = [
  [188, 300],
  [448, 612],
  [702, 709],
  [890, 1000],
  [1110, 1230],
] as const;
/** Dónde está el dique, en el lienzo. */
export const DIQUE_X = 706;
/** El tramo de «Decisión», que se tiñe cuando algo espera. */
export const TRAMO_DECISION = { x: 466, ancho: 238 } as const;

/** De 0 a 1 entre `desde` y `hasta`, con entrada y salida suaves. */
export function suave(desde: number, hasta: number, x: number): number {
  const t = Math.min(1, Math.max(0, (x - desde) / (hasta - desde)));
  return t * t * (3 - 2 * t);
}

/**
 * Medio ancho de cada tramo: la mayor escala en la que las cinco fases respetan
 * su tope. Lo ganado no la fija, solo se recorta: es todo lo de siempre, y con
 * unos millones detrás dejaría las cinco en el mismo hilo.
 */
export function anchosDelRio(importes: readonly number[], topes: readonly number[] = TOPES): number[] {
  const deFases = importes.slice(0, -1).map((importe, i) => (importe > 0 ? topes[i] / importe : Infinity));
  const escala = Math.min(...deFases);
  return importes.map((importe, i) => (importe > 0 ? Math.min(topes[i], Math.max(HILO, importe * escala)) : HILO));
}

/** El centro del cauce en `x`. */
export function eje(x: number): number {
  return 226 + 9 * Math.sin(x / 190 + 0.6);
}

function medioAncho(anchos: readonly number[], x: number): number {
  return CAMBIOS.reduce(
    (medio, [desde, hasta], i) => medio + (anchos[i + 1] - anchos[i]) * suave(desde, hasta, x),
    anchos[0],
  );
}

export const punto = (x: number, y: number) => `${x.toFixed(1)} ${y.toFixed(1)}`;
export const cerrar = (ida: string[], vuelta: string[]) => `M${ida.join("L")}L${vuelta.reverse().join("L")}Z`;

/** Una capa de agua: `hondo` px más adentro que la orilla. Donde no llega, se cierra sola. */
export function cauce(anchos: readonly number[], hondo = 0): string {
  const arriba: string[] = [];
  const abajo: string[] = [];
  for (let x = -12; x <= LIENZO.ancho + 12; x += 6) {
    const medio = Math.max(0, medioAncho(anchos, x) - hondo);
    arriba.push(punto(x, eje(x) - medio * (1 + 0.1 * Math.sin(x / 39) + 0.06 * Math.sin(x / 17 + 1))));
    abajo.push(punto(x, eje(x) + medio * (1 + 0.09 * Math.sin(x / 33 + 2) + 0.07 * Math.sin(x / 15))));
  }
  return cerrar(arriba, abajo);
}

/** Una curva de nivel del terreno, a `lejos` px de la orilla. */
export function curvaDeNivel(anchos: readonly number[], lejos: number): string {
  const arriba: string[] = [];
  const abajo: string[] = [];
  for (let x = -12; x <= LIENZO.ancho + 12; x += 14) {
    const medio = medioAncho(anchos, x) + lejos;
    arriba.push(punto(x, eje(x) - medio));
    abajo.push(punto(x, eje(x) + medio));
  }
  return cerrar(arriba, abajo);
}

/** El mar de lo ganado, a la derecha; `hondo` lo aparta de la costa. */
export function mar(hondo = 0): string {
  const costa: string[] = [];
  for (let y = -48; y <= LIENZO.alto + 8; y += 10) {
    costa.push(
      punto(
        1374 -
          112 * suave(-8, 227, y) -
          108 * suave(237, 362, y) +
          7 * Math.sin((y + 108) / 29) +
          4 * Math.sin((y + 108) / 12 + 1) +
          hondo,
        y,
      ),
    );
  }
  return `M${costa.join("L")}L1372 ${LIENZO.alto + 8}L1372 -48Z`;
}

/** El dique abarca el agua de los dos lados y sobresale. */
export function dique(anchos: readonly number[]): { y: number; alto: number } {
  const medio = Math.max(20, Math.max(anchos[2], anchos[3]) * 1.1 + 12);
  return { y: eje(DIQUE_X) - medio, alto: medio * 2 };
}

/** A partir de este medio ancho el nombre de la boya cabe dentro del agua, a su lado. */
const TRAMO_ANCHO = 34;
/** Con menos de esto entre dos boyas, sus rótulos de dos líneas se pisan. */
const HUECO_ROTULO = 34;
/** Lo que ocupa a lo ancho un rótulo bajo el río: sus 120 px, vistos en la pantalla más estrecha que lo dibuja. */
const ANCHO_ROTULO = 136;
/** Lo más abajo que empieza un rótulo de dos líneas sin pisar la franja de las fases. */
const SUELO_ROTULO = 308;
/** Más boyas que estas en un tramo son una fila de puntos: el recuento lo da la fase. */
export const TOPE_BOYAS = 8;

export interface SitioBoya {
  x: number;
  y: number;
  /** El rótulo va a la derecha, dentro del agua; si no, por debajo del río. */
  dentro: boolean;
  /** Dónde empieza el rótulo de debajo del río: a la izquierda del dique acaba en la boya y a la derecha sale de ella. */
  desde: number;
  /** Cuánto baja el rótulo desde la boya para quedar en tierra, bajo la orilla. */
  bajoOrilla: number;
  /** Su rótulo cabe sin pisar el de la vecina de tramo. */
  holgada: boolean;
}

/** Dónde flota cada una de las `cuantas` boyas de una fase (0 a 4). */
export function sitiosDeBoyas(anchos: readonly number[], fase: number, cuantas: number): SitioBoya[] {
  const inicio = 24 + 230 * fase;
  const medio = anchos[fase];
  const dentro = medio > TRAMO_ANCHO;
  const hueco = Math.min(52, (2 * (medio - 14)) / cuantas);
  return Array.from({ length: cuantas }, (_, i) => {
    if (!dentro) {
      const x = inicio + (cuantas > 1 ? 34 + (150 * i) / (cuantas - 1) : 109);
      const desde = x < ANCHO_ROTULO || x > DIQUE_X ? x - 12 : x + 12 - ANCHO_ROTULO;
      // La orilla ondula y el rótulo es ancho: cuenta el punto más bajo de los que cubre.
      const orilla = Math.max(
        ...[0, 0.5, 1].map((t) => desde + ANCHO_ROTULO * t).map((d) => eje(d) + medioAncho(anchos, d) * 1.16),
      );
      const bajoOrilla = Math.max(13, Math.min(orilla + 5, SUELO_ROTULO) - eje(x));
      return { x, y: eje(x), dentro, desde, bajoOrilla, holgada: cuantas <= 2 };
    }
    const holgada = cuantas === 1 || hueco >= HUECO_ROTULO;
    const x = inicio + (i % 2 && !holgada ? 112 : 74);
    return { x, y: eje(x) + (i - (cuantas - 1) / 2) * hueco, dentro, desde: x, bajoOrilla: 0, holgada };
  });
}

/** De los rótulos que querrían estar a la vista, por orden de importancia, los que caben sin pisarse entre fases. */
export function rotulosQueCaben(sitios: readonly SitioBoya[]): Set<SitioBoya> {
  const caben = new Set<SitioBoya>();
  for (const sitio of sitios) {
    const choca = [...caben].some((otro) => !otro.dentro && Math.abs(otro.desde - sitio.desde) < ANCHO_ROTULO + 8);
    if (sitio.dentro || !choca) caben.add(sitio);
  }
  return caben;
}

/* ── En móvil el río baja ─────────────────────────────────────────── */

const TOPES_MOVIL = [46, 46, 46, 46, 46, 46] as const;
/** La segunda capa del río, que es la que continúa en el mar. */
export const HONDO_MAR = 12;

export function anchosDelRioMovil(importes: readonly number[]): number[] {
  return anchosDelRio(importes, TOPES_MOVIL);
}

/** Los dos bordes del tramo de una fase, de arriba abajo; el dique corta entre la tercera y la cuarta. */
function bordesDeTramo(anchos: readonly number[], fase: number, hondo: number): [string[], string[]] {
  const suyo = anchos[fase];
  const entra = fase === 0 || fase === 3 ? suyo : (anchos[fase - 1] + suyo) / 2;
  const sale = fase === 2 ? suyo : (suyo + anchos[fase + 1]) / 2;
  const izquierda: string[] = [];
  const derecha: string[] = [];
  for (let y = 0; y <= TRAMO_MOVIL.alto; y += 2.5) {
    const agua = y < 50 ? entra + (suyo - entra) * suave(0, 46, y) : suyo + (sale - suyo) * suave(54, 100, y);
    // La capa más honda no sigue en el mar: acaba en punta antes de llegar.
    const punta = fase === 4 && hondo > HONDO_MAR ? 1 - suave(30, 96, y) : 1;
    const medio = Math.max(0, agua - hondo) * punta;
    // Las ondas se apagan en los dos extremos para casar con el tramo de al lado.
    const onda = Math.sin(y / 9 + fase) * Math.sin((Math.PI * y) / TRAMO_MOVIL.alto);
    izquierda.push(punto(56 - medio * (1 - 0.08 * onda), y));
    derecha.push(punto(56 + medio * (1 + 0.09 * onda), y));
  }
  return [izquierda, derecha];
}

export function tramoMovil(anchos: readonly number[], fase: number, hondo = 0): string {
  return cerrar(...bordesDeTramo(anchos, fase, hondo));
}

/** Las dos orillas del tramo, sin las tapas de arriba y abajo: el agua sigue. */
export function orillasMovil(anchos: readonly number[], fase: number): string {
  return bordesDeTramo(anchos, fase, 0)
    .map((borde) => `M${borde.join("L")}`)
    .join("");
}

/** El mar en móvil, en px y sin estirar: la boca va bajo el río y la costa sigue hasta el borde. */
export function marMovil(anchos: readonly number[], hondo = 0): string {
  const boca = Math.max(0, (anchos[4] + anchos[5]) / 2 - hondo);
  const izquierda = 56 - boca;
  const derecha = 56 + boca;
  const costa: string[] = [];
  for (let x = 210; x <= 2400; x += 30) costa.push(punto(x, 52 + hondo + 6 * Math.sin((x - 210) / 60)));
  return (
    `M${punto(izquierda, -2)}L${punto(izquierda, 14 + hondo)}` +
    `C${punto(izquierda - 6, 34 + hondo)} 20 ${40 + hondo} -6 ${46 + hondo}` +
    `L-6 200L2400 200L${costa.reverse().join("L")}` +
    `C140 ${40 + hondo} ${punto(derecha + 10, 48 + hondo)} ${punto(derecha, 14 + hondo)}L${punto(derecha, -2)}Z`
  );
}
