/** Lo que `PuntuacionesActa` lee de la respuesta de la API antes de pintarla. */
import type { Pursuit } from "@/hooks/use-pursuits";
import type { EvidenceRef, Schemas } from "@/lib/api-types";
import type { MotivoPerdida } from "@/lib/motivos-perdida";
import { formatNumber } from "@/lib/utils";

export type Fila = Schemas["FilaPuntuacion"];

/**
 * El motivo de pérdida que proponen los puntos del acta, o `null`.
 *
 * Sale del lote que contiene la fila propia (confirmada o propuesta). El lote de
 * la oportunidad no se compara aquí: la API ya acota `lotes` al suyo cuando el
 * acta lo nombra, y el número de la oportunidad llega crudo mientras el del acta
 * llega normalizado. Si la fila propia está en varios lotes y sus motivos no
 * coinciden, ninguno: proponer el de un lote sería proponer el de otro contrato.
 */
export function motivoSugeridoDe(pursuit: Pursuit): MotivoPerdida | null {
  const lotes = pursuit.adjudicacion?.puntuaciones?.lotes ?? [];
  const motivos = new Set(
    lotes.flatMap((lote) => (lote.fila_propia != null && lote.motivo_sugerido ? [lote.motivo_sugerido] : [])),
  );
  return motivos.size === 1 ? [...motivos][0] : null;
}

/** «−18,5», «+2», «0»: el menos tipográfico, no el guion. */
function conSigno(valor: number): string {
  const cifra = formatNumber(Math.abs(valor));
  if (valor < 0) return `−${cifra}`;
  if (valor > 0) return `+${cifra}`;
  return cifra;
}

/** «Precio −18,5 de 65», o «Total −20,5» (criterio `null`). */
export function textoDiferencia(diferencia: Schemas["DiferenciaCriterio"]): string {
  const nombre = diferencia.criterio ?? "Total";
  const sobre = diferencia.maximo != null ? ` de ${formatNumber(diferencia.maximo)}` : "";
  return `${nombre} ${conSigno(diferencia.diferencia)}${sobre}`;
}

/**
 * Las columnas de criterio, en el orden en que el acta los da. Cada fila trae
 * los suyos, y una excluida puede no traer ninguno: la cabecera es la unión.
 */
export function columnasDe(filas: Fila[]): { nombre: string; maximo: number | null }[] {
  const columnas = new Map<string, number | null>();
  for (const fila of filas) {
    for (const criterio of fila.criterios) {
      if (columnas.get(criterio.nombre) == null) columnas.set(criterio.nombre, criterio.maximo);
    }
  }
  return [...columnas].map(([nombre, maximo]) => ({ nombre, maximo }));
}

/** Las páginas de las que salen las filas, sin repetir y en el orden en que salen. */
export function paginasDe(filas: Fila[]): EvidenceRef[] {
  const paginas = new Map<string, EvidenceRef>();
  for (const { documento_id, pagina } of filas) {
    if (documento_id == null || pagina == null) continue;
    paginas.set(`${documento_id}-${pagina}`, { documento_id, page_number: pagina, quote: "", ocr: false });
  }
  return [...paginas.values()];
}
