/** Lo que comparten los dos mapas de burbujas (compradores y competidores). */

export type Cuadrante = "arribaIzquierda" | "arribaDerecha" | "abajoIzquierda" | "abajoDerecha";

/**
 * Los lados de un cuadrante que tocan las medianas; los otros dos van al borde.
 *
 * En `ReferenceArea` el lado que falta se va al borde del **lienzo**, no del
 * valor: sin `x2` llega al borde derecho, y sin `y1` al borde de arriba, porque
 * el eje Y crece hacia arriba y los píxeles hacia abajo. Por eso un cuadrante
 * de arriba lleva `y2` (su suelo) y uno de abajo lleva `y1` (su techo).
 */
export function ladosDe(cuadrante: Cuadrante, medianaX: number, medianaY: number) {
  return {
    ...(cuadrante.endsWith("Derecha") ? { x1: medianaX } : { x2: medianaX }),
    ...(cuadrante.startsWith("arriba") ? { y2: medianaY } : { y1: medianaY }),
  };
}

/**
 * Dominio de un eje logarítmico: un tercio de década a cada lado, para que el
 * punto mayor y el menor no queden cortados por el borde ni encima del rótulo
 * de su cuadrante.
 */
export const HOLGURA_LOG: [(min: number) => number, (max: number) => number] = [(min) => min / 2, (max) => max * 2];

interface PuntoConEtiqueta {
  etiqueta: string;
  seleccionado: boolean;
}

// Lo que ocupa la nube de puntos en el lienzo más estrecho donde se dibuja: en
// pantallas anchas puede callar algún nombre que habría cabido.
const ANCHO = 430;
const ALTO = 240;
const ANCHO_LETRA = 6.5;
const ALTO_LINEA = 15;
const SEPARACION = 12;

/**
 * Pone cada nombre al lado de su punto donde no tape ni otro nombre ni otra
 * burbuja: a la derecha si cabe, si no a la izquierda, y si tampoco, se calla
 * (sigue en el tooltip). Primero va el punto seleccionado, que solo se calla si
 * taparía otro nombre; luego manda el orden de `puntos`.
 *
 * `dominio` es lo que miden los ejes, en las unidades de `posicion`. Sin él se
 * supone que los puntos llenan el plano, y dos nombres muy juntos en un eje con
 * mucho aire se dan por separados.
 */
export function sinChoques<T extends PuntoConEtiqueta>(
  puntos: readonly T[],
  posicion: (punto: T) => { x: number; y: number },
  dominio?: { x: [number, number]; y: [number, number] },
): (T & { aLaIzquierda: boolean })[] {
  const sitios = puntos.map(posicion);
  const escala = (valores: number[], largo: number) => {
    const min = Math.min(...valores);
    const rango = Math.max(...valores) - min || 1;
    return (v: number) => ((v - min) / rango) * largo;
  };
  const px = escala(dominio?.x ?? sitios.map((s) => s.x), ANCHO);
  const py = escala(dominio?.y ?? sitios.map((s) => s.y), ALTO);
  const puestas: { desde: number; hasta: number; y: number }[] = [];
  const lado = new Map<number, "derecha" | "izquierda">();
  const turno = puntos.map((_, i) => i).sort((a, b) => Number(puntos[b].seleccionado) - Number(puntos[a].seleccionado));
  for (const i of turno) {
    if (!puntos[i].etiqueta) continue;
    const x = px(sitios[i].x);
    const y = py(sitios[i].y);
    const largo = puntos[i].etiqueta.length * ANCHO_LETRA;
    const huecos = [
      { lado: "derecha" as const, desde: x + SEPARACION, hasta: x + SEPARACION + largo, y },
      { lado: "izquierda" as const, desde: x - SEPARACION - largo, hasta: x - SEPARACION, y },
    ].filter(
      (h) =>
        h.desde >= 0 &&
        h.hasta <= ANCHO &&
        !puestas.some((p) => Math.abs(p.y - y) < ALTO_LINEA && h.desde < p.hasta && p.desde < h.hasta),
    );
    const tapaBurbuja = (h: { desde: number; hasta: number }) =>
      sitios.some((s, j) => {
        const otro = px(s.x);
        return j !== i && Math.abs(py(s.y) - y) < ALTO_LINEA && otro > h.desde && otro < h.hasta;
      });
    const hueco = huecos.find((h) => !tapaBurbuja(h)) ?? (puntos[i].seleccionado ? huecos[0] : undefined);
    if (!hueco) continue;
    puestas.push(hueco);
    lado.set(i, hueco.lado);
  }
  return puntos.map((punto, i) => ({
    ...punto,
    etiqueta: lado.has(i) ? punto.etiqueta : "",
    aLaIzquierda: lado.get(i) === "izquierda",
  }));
}
