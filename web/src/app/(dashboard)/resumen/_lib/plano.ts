import { COSTA_ALTA, COSTA_ANCHA } from "@/generated/costa-curvas";
import { formatCompactCurrency, formatDia } from "@/lib/utils";
import { chocan, colocar, type Caja, type MarcaColocada, type MarcaPorColocar } from "./carta";
import { diaTras, type Cierre, type DiaDeCierres } from "./cierres";
import { cajaDeLineas, partirRotulo, tramoEnPalabras } from "./rotulos";

/** El tamaño del mapa en pantalla y lo que ya lo tapa. */
export interface Medidas {
  ancho: number;
  alto: number;
  /** El fondo es el tumbado, el de las pantallas anchas. */
  ancha: boolean;
  /** Lo que tapa el mapa, en sus mismas coordenadas. */
  ocupado: Caja[];
}

/** Los días seguidos con más cierres. */
export interface Tramo {
  desde: string;
  hasta: string;
  count: number;
  /** Los mismos extremos en días desde hoy. */
  de: number;
  a: number;
}

const TRAMO = "tramo";
/** «Hoy, 31 de diciembre», pegado a la orilla, en las medidas de cada dibujo. */
const ROTULO_HOY = { ancha: { x: 319, y: 383, giro: -5 }, alta: { x: 80, y: 236, giro: 5 } };

const centrada = (x: number, y: number, medioAncho: number, medioAlto: number): Caja => ({
  x0: x - medioAncho,
  y0: y - medioAlto,
  x1: x + medioAncho,
  y1: y + medioAlto,
});

/**
 * Lo escrito y lo dibujado sobre la costa, todo en su sitio. Primero los rótulos
 * fijos, que se callan si no caben; después las marcas con nombre, el tramo con
 * más cierres y, en lo que queda libre, los puntos.
 */
export function planificar({
  medidas: { ancho, alto, ancha, ocupado },
  hoy,
  marcas,
  dias,
  tramo,
  conImporte,
  contar,
}: {
  medidas: Medidas;
  hoy: string;
  marcas: readonly Cierre[];
  /** Los días con cierres, con nombre o sin él. */
  dias: readonly DiaDeCierres[];
  tramo: Tramo | null;
  /** Con pocas licitaciones, el importe cabe debajo del nombre. */
  conImporte: boolean;
  /** La marca hasta la que se cuentan los días que quedan. */
  contar?: string;
}) {
  const carta = ancha ? COSTA_ANCHA : COSTA_ALTA;
  const [ex, ey] = [ancho / carta.ancho, alto / carta.alto];
  const cajas = [...ocupado];
  const reservar = (caja: Caja) => {
    if (caja.x0 < 0 || caja.x1 > ancho || chocan(caja, cajas)) return false;
    cajas.push(caja);
    return true;
  };

  const fijo = ROTULO_HOY[ancha ? "ancha" : "alta"];
  const textoHoy = `Hoy, ${formatDia(hoy, { day: "numeric", month: ancha ? "long" : "short" })}`;
  // En un portátil el botón de la portada le pisa el sitio por unos píxeles: se
  // corre hacia donde sube la orilla, lo que da su tramo recto.
  const rotuloHoy = [0, 8, 16, 24]
    .map((corrido) => ({
      texto: textoHoy,
      x: fijo.x * ex + corrido,
      y: fijo.y * ey - corrido * 0.4,
      giro: fijo.giro,
    }))
    .find(({ x, y }) => reservar(centrada(x, y, textoHoy.length * 3.8, 13)));

  const rotulosDia = carta.rotulos
    .map(({ dia, x, y, giro }) => ({
      dia,
      x: x * ex,
      y: y * ey,
      giro,
      fecha: ancha ? formatDia(diaTras(hoy, dia), { day: "numeric", month: "short" }) : null,
    }))
    .filter((r) => reservar(ancha ? centrada(r.x, r.y, 12, 50) : centrada(r.x, r.y, 26, 9)));

  const nombradas = marcas.map((cierre) => ({
    cierre,
    // El órgano más repetido, en una línea; entero va en la ficha y en el nombre accesible.
    nombre: cierre.sinNombre ? [] : partirRotulo(cierre.corto.replace(/^Ayuntamiento\b/, "Ayto.")),
    pie: conImporte && cierre.importe != null ? formatCompactCurrency(cierre.importe) : undefined,
  }));
  const porColocar: MarcaPorColocar[] = nombradas
    .filter(({ cierre }) => !cierre.sinNombre)
    .map(({ cierre: { id, dias }, nombre, pie }) => ({
      id,
      dias,
      rotulo: cajaDeLineas(pie ? [...nombre, pie] : nombre),
      esCierre: true,
    }));
  const lineasTramo = tramo ? partirRotulo(`del ${tramoEnPalabras(tramo.desde, tramo.hasta)}`) : [];
  if (tramo) {
    const { ancho: a, alto: h } = cajaDeLineas(lineasTramo);
    porColocar.push({
      id: TRAMO,
      dias: tramo.a,
      rotulo: { ancho: Math.max(a, 100), alto: h + 22 },
      altura: ancha ? 0.82 : 0.86,
    });
  }
  // Las que van sin nombre, al final y entre los puntos de su día: no le quitan el sitio a ningún rótulo.
  for (const { id, dias, sinNombre } of marcas) {
    if (sinNombre) porColocar.push({ id, dias, altura: ancha ? 0.56 : 0.45, esCierre: true });
  }

  const cierres = new Map(dias.map(({ dia, count }) => [dia, count]));
  const { rumbo, ...colocacion } = colocar({
    carta,
    ancho,
    alto,
    ocupado: cajas,
    marcas: porColocar,
    cierres,
    contar,
  });
  const sitio = (id: string) => colocacion.marcas.find((m) => m.id === id);
  const sitioTramo = tramo && sitio(TRAMO);
  const contada = marcas.find((m) => m.id === contar);
  return {
    ...colocacion,
    curvas: carta.curvas,
    ex,
    ey,
    cuentaAtras: rumbo && contada ? { rumbo, dias: contada.dias } : null,
    rotuloHoy: rotuloHoy ?? null,
    rotulosDia,
    rotuloTramo: tramo && sitioTramo?.lado ? { ...sitioTramo, lado: sitioTramo.lado, lineas: lineasTramo } : null,
    marcas: nombradas.flatMap((m) => {
      const en: MarcaColocada | undefined = sitio(m.cierre.id);
      return en ? [{ ...m, sitio: en }] : [];
    }),
  };
}

export type Plano = ReturnType<typeof planificar>;
