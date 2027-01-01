/** Datos de los tests de «en plazo». Solo datos: sin mocks. */
import { aFila, diaNumero, type Fila, type LicitacionEnPlazo } from "../filtros";
import type { RotuloValor } from "../orden";

/** Un jueves. */
export const HOY = diaNumero("2026-12-31")!;

export function licitacion(datos: Partial<LicitacionEnPlazo> & { id_externo: string }): LicitacionEnPlazo {
  return {
    titulo: `Licitación ${datos.id_externo}`,
    estado: "PUB",
    n_lotes: 0,
    origen: "placsp",
    pliegos: "publicados",
    ...datos,
  };
}

export const fila = (id: string, datos: Partial<LicitacionEnPlazo> = {}): Fila =>
  aFila(licitacion({ id_externo: id, ...datos }));

export const FILAS: readonly Fila[] = [
  fila("a", {
    tecnologia: "SAP,ORACLE",
    ccaa: "Cataluña",
    organo_contratacion: "Ayuntamiento de Madrid",
    importe: 100_000,
    fecha_limite: "2027-01-05T13:00:00Z",
    score: 80,
    band: "Caliente",
  }),
  fila("b", {
    tecnologia: "SAP",
    ccaa: "Comunidad de Madrid",
    importe: 250_000,
    fecha_limite: "2027-01-12",
    score: 60,
  }),
  fila("c", { tecnologia: "MICROSOFT", ccaa: "Cataluña", importe: null, fecha_limite: "2027-03-02", score: null }),
  fila("d", { tecnologia: null, ccaa: null, importe: 5_000, fecha_limite: "2026-12-31T22:30:00Z", score: 40 }),
];

const CATALANAS = new Set(["Barcelona", "Girona"]);
const en = (id: string, ccaa: string, provincia: string | null, suyas: ReadonlySet<string>) =>
  aFila(licitacion({ id_externo: id, ccaa, provincia }), suyas);
/** De tres comunidades, y una que no dice su provincia. */
export const LUGARES: readonly Fila[] = [
  en("b", "Cataluña", "Barcelona", CATALANAS),
  en("g", "Cataluña", "Girona", CATALANAS),
  en("x", "Cataluña", null, CATALANAS),
  en("m", "Madrid", "Madrid", new Set(["Madrid"])),
  en("v", "Aragón", "Huesca", new Set(["Huesca"])),
];

const NOMBRES: Record<string, string> = { ORACLE: "Oracle", MICROSOFT: "Microsoft Dynamics / Azure", "2": "Servicios" };
export const rotulo: RotuloValor = (_, valor) => NOMBRES[valor] ?? valor;
export const ids = (filas: readonly Fila[]) => filas.map((f) => f.id).join("");
