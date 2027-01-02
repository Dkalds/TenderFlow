/** Las vistas fijas: las preguntas con las que se entra a la lista cada mañana. */
import type { Plazo } from "@/lib/plazo-licitaciones";
import type { Columna } from "./catalogo";
import { leerEstado, type ColumnasRecordadas, type Estado } from "./estado";
import { conCorte, conTramo, type Fila, type Filtros, type Magnitud, type Tramo } from "./filtros";
import { escribirFiltros } from "./filtros-url";
import { mismoOrden } from "./orden";

interface VistaTramo {
  nombre: string;
  m: Magnitud;
  tramo: Tramo;
}
/** La que además se mira de otra manera: con su orden y sus columnas. */
interface VistaMarcos {
  nombre: string;
  mirada: Pick<Estado, "orden" | "columnas">;
}
export type VistaFija = VistaTramo | VistaMarcos;

const GRANDES: VistaFija = { nombre: "De 1 M € o más", m: "importe", tramo: [1e6, null] };

/** Un buen Score, de más a menos exigente: se ofrece el primero que cumple alguna. */
const SCORES = [75, 60, 50];

const deMarcos = (cifras: readonly Columna[]): readonly Columna[] => ["sistema", ...cifras, "cierre", "score"];
const CON_ENLACE: readonly Columna[] = ["basados", "basados_organo"];
const SIN_ENLACE: readonly Columna[] = ["basados_organo"];
/** Las columnas que pone «Marcos y SDA», y las que se quedan en una tableta, por prioridad. */
export const DE_MARCOS: { columnas: readonly (readonly Columna[])[]; enTableta: readonly Columna[] } = {
  columnas: [deMarcos(CON_ENLACE), deMarcos(SIN_ENLACE)],
  enTableta: ["cierre", "score", "basados_organo"],
};

/** En qué marcos y SDA se puede entrar, los que más generan arriba. Sin ninguno, no se ofrece. */
function vistaMarcos(todas: readonly Fila[]): VistaMarcos[] {
  const marcos = todas.filter(({ lic }) => lic.sistema_contratacion === "marco" || lic.sistema_contratacion === "sda");
  if (!marcos.length) return [];
  // Casi ninguna fuente enlaza el contrato con su marco: sin ninguno enlazado, la columna iría vacía entera.
  const cifras = marcos.some(({ lic }) => lic.negocio_enlazado) ? CON_ENLACE : SIN_ENLACE;
  return [
    {
      nombre: "Marcos y SDA",
      mirada: { orden: cifras.map((por) => ({ por, desc: true })), columnas: deMarcos(cifras) },
    },
  ];
}

/**
 * Las que se ofrecen con lo que se enseña. No «Calientes»: con 75 puntos, una que la
 * empresa no puede ganar no lo es (`banda_concurrible`).
 */
export function vistasDe(todas: readonly Fila[], hoy: number, plazo: Plazo = "abiertas"): readonly VistaFija[] {
  if (plazo === "cerradas") {
    return [
      { nombre: "Adjudicadas en 30 días", m: "adjudicacion", tramo: [hoy - 30, null] },
      GRANDES,
      { nombre: "Con una sola oferta", m: "ofertas", tramo: [1, 1] },
    ];
  }
  if (plazo === "todas") return [{ nombre: "Publicadas en 7 días", m: "publicacion", tramo: [hoy - 7, null] }, GRANDES];
  const score = SCORES.find((minimo) => todas.some((fila) => (fila.medidas.score ?? 0) >= minimo));
  return [
    { nombre: "Cierran en 7 días", m: "cierre", tramo: [null, hoy + 7] },
    GRANDES,
    ...(score ? [{ nombre: `Score de ${score} o más`, m: "score", tramo: [score, null] } as const] : []),
    ...vistaMarcos(todas),
  ];
}

const mismosFiltros = (a: Filtros, b: Filtros): boolean =>
  JSON.stringify(escribirFiltros(a)) === JSON.stringify(escribirFiltros(b));

/** Los filtros sin lo de la vista y con ello. */
function conYSin(vista: VistaFija, filtros: Filtros): readonly [Filtros, Filtros] {
  if ("mirada" in vista) {
    return [
      conCorte(filtros, "sistema", { si: [], no: [] }),
      conCorte(filtros, "sistema", { si: ["marco", "sda"], no: [] }),
    ];
  }
  // Se parte de cero en lo suyo: con el importe va «incluir las que no lo publican», y «De 1 M € o más» no las quiere.
  const sinLoSuyo = conTramo(filtros, vista.m, [null, null]);
  return [sinLoSuyo, conTramo(sinLoSuyo, vista.m, vista.tramo)];
}

/**
 * Si la vista está puesta con estos filtros y cuáles deja pulsarla. Se suma a los que
 * hubiera y pulsada otra vez quita solo los suyos.
 */
export function vistaSobre(vista: VistaFija, filtros: Filtros): { puesta: boolean; con: Filtros; deja: Filtros } {
  const [sin, con] = conYSin(vista, filtros);
  const puesta = mismosFiltros(filtros, con);
  return { puesta, con, deja: puesta ? sin : con };
}

/**
 * Lo que cambia pulsarla. Al quitarla, el orden que puso vuelve al de entrada, y las columnas, a las
 * recordadas o a las de entrada: lo que hubiera antes se pierde, y «Deshacer» lo recupera. Si se han
 * tocado, se quedan.
 */
export function alPulsarVista(vista: VistaFija, estado: Estado, recordadas: ColumnasRecordadas = {}): Partial<Estado> {
  const { puesta, deja: filtros } = vistaSobre(vista, estado.filtros);
  if (!("mirada" in vista)) return { filtros };
  const { orden, columnas } = vista.mirada;
  if (!puesta) return { filtros, orden, columnas };
  const deEntrada = leerEstado((param) => (param === "plazo" ? estado.plazo : null), recordadas);
  return {
    filtros,
    orden: mismoOrden(estado.orden, orden) ? deEntrada.orden : estado.orden,
    columnas: estado.columnas.join() === columnas.join() ? deEntrada.columnas : estado.columnas,
  };
}
