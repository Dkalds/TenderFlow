/**
 * El contraste del pliego con la capacidad declarada, listo para dibujarlo: cada
 * requisito es un puente entre lo que piden y lo que tienes.
 *
 * Los recuentos y los veredictos son los de la API; aquí solo se ordenan, se
 * nombran y se les da sitio en el río.
 */
import type { Requisito as FilaPedida } from "@/components/ficha/requisitos-tipos";
import { faltaDatoPropio, veredictoDeItem } from "@/components/pursuits/veredicto-requisito";
import type { ChecklistItem, ChecklistVeredicto, GoNoGoChecklist } from "@/hooks/use-pursuit-checklist";
import { pliegoLeido } from "./conclusion-requisitos";
import { cuantos, type Frase } from "./frase-fase";
import { LIENZO } from "./rio-ficha";

export interface Requisito {
  clave: string;
  /** La familia, como la nombra la API. */
  familia: string;
  item: ChecklistItem;
  /** Con un «cumple» sin respaldo ya rebajado a por comprobar. */
  veredicto: ChecklistVeredicto;
  /** Lo que el pliego o el anuncio concretan de él; el contraste solo trae el nombre. */
  pide: FilaPedida | null;
}

export interface FamiliaEncaje {
  clave: string;
  etiqueta: string;
  requisitos: Requisito[];
}

/** La fila que nombra ese requisito. Si dos lo nombran igual y piden cosas distintas, ninguna. */
function filaDe(item: ChecklistItem, filas: readonly FilaPedida[]): FilaPedida | null {
  const suyas = filas.filter(({ contraste: c }) => c?.familia === item.familia && c.texto === item.requisito);
  return new Set(suyas.map(({ datos }) => datos.join())).size === 1 ? suyas[0] : null;
}

/** Las familias con algo que contrastar. La que la ficha dejó vacía no es un requisito. */
export function familiasDe(
  contraste: Pick<GoNoGoChecklist, "familias"> | undefined,
  filas: readonly FilaPedida[] = [],
): FamiliaEncaje[] {
  return (contraste?.familias ?? [])
    .filter((familia) => !familia.sin_hechos)
    .map(({ familia: clave, etiqueta, items }) => ({
      clave,
      etiqueta,
      requisitos: (items ?? []).map((item, i) => ({
        clave: `${clave}-${i}`,
        familia: etiqueta,
        item,
        veredicto: veredictoDeItem(item),
        pide: filaDe(item, filas),
      })),
    }));
}

export const VEREDICTO: Record<ChecklistVeredicto, string> = {
  cumple: "Lo cumples",
  no_cumple: "No lo cumples",
  desconocido: "Por comprobar",
};

/** Lo que concretan de él sin repetir lo que ya dicen su nombre y su familia. */
export function loQuePide({ item, familia, pide }: Requisito): string[] {
  // Los importes con formato llevan espacio duro, y el pliego no.
  const llano = (texto: string) => texto.replace(/\s/g, " ").toLowerCase();
  const dicho = llano(`${familia} ${item.requisito}`);
  return (pide?.datos ?? []).filter((dato) => !dicho.includes(llano(dato)));
}

/** Lo que hay al otro lado del puente, en pocas palabras y sin repetir el requisito. */
export function loTuyo({ item, veredicto }: Requisito): string {
  const dato = item.dato_organizacion;
  if (dato === item.requisito) return "Consta en tu organización";
  if (dato) return dato.startsWith(`${item.requisito}: `) ? dato.slice(item.requisito.length + 2) : dato;
  if (veredicto === "no_cumple") return "No consta en tu organización";
  return faltaDatoPropio(item) ? "Sin declarar" : "Por comprobar";
}

/** Con más puentes, el rótulo de cada uno no cabe y se rotula la familia. */
export const MAX_ROTULADOS = 9;
/** Lo que ocupa como poco una familia rotulada, por pocos puentes que tenga. */
export const HUECO_FAMILIA = 130;

/** El centro de cada puente, por familia. En el mismo orden en que se leen. */
export function sitiosDePuentes(cuantosPorFamilia: readonly number[]): number[][] {
  const total = cuantosPorFamilia.reduce((suma, n) => suma + n, 0);
  const minimo = total > MAX_ROTULADOS ? HUECO_FAMILIA : 0;
  const porPuente = (LIENZO.ancho - minimo * cuantosPorFamilia.length) / total;
  let desde = 0;
  return cuantosPorFamilia.map((n) => {
    const ancho = minimo + porPuente * n;
    const sitios = Array.from({ length: n }, (_, i) => desde + (ancho * (i + 0.5)) / n);
    desde += ancho;
    return sitios;
  });
}

/** Qué se cumple y, debajo, qué lo impide. El pleno solo se afirma si se leyó todo. */
export function fraseDeEncaje(contraste: GoNoGoChecklist | undefined, leyendo: boolean): Frase {
  const frase = (primera: string, segunda: string | null, espera = false): Frase => ({ primera, segunda, espera });
  if (!contraste) return frase("Lo que pide el pliego.", null);
  const { requisitos_extraidos: total, cumple, no_cumple: fallos, desconocido_extraidos: dudas } = contraste;
  const leido = pliegoLeido(contraste.ficha_estado);
  if (total === 0) {
    if (leyendo) return frase("Leyendo el pliego.", "Puedes seguir trabajando.");
    return leido
      ? frase("Nada que comparar.", "El pliego no trae requisitos.")
      : frase("Falta leer el pliego.", "De ahí salen los requisitos.", true);
  }
  const primera = `Cumples ${cumple} de ${total}.`;
  const quedan = `${dudas === 1 ? "queda" : "quedan"} ${cuantos(dudas, "duda", "dudas")}`;
  if (fallos > 0) {
    const fallan = fallos === 1 ? "Uno no se cumple" : `${fallos} no se cumplen`;
    return frase(primera, dudas > 0 ? `${fallan} y ${quedan}.` : `${fallan}.`, true);
  }
  if (dudas > 0) return frase(primera, `${quedan[0].toUpperCase()}${quedan.slice(1)}.`, true);
  if (!leido) return frase(primera, leyendo ? "Leyendo el pliego." : "Falta leer el pliego.", !leyendo);
  const vacias = contraste.familias?.some((familia) => familia.sin_hechos);
  return frase(primera, vacias ? "Nada de lo leído te frena." : "Nada te frena.");
}
