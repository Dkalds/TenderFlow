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

/** La que trae el dato de todas las columnas. */
export const COMPLETA = licitacion({
  id_externo: "z",
  tipo_contrato: "2",
  tecnologia: "SAP",
  ml_tech_principal: "ERP",
  grupo_cpv: "722",
  importe: 100_000,
  importe_con_iva: 121_000,
  valor_estimado: 1_500_000,
  baja_esperada_pct: 12.5,
  ccaa: "Cataluña",
  provincia: "Barcelona",
  organo_contratacion: "Agència de Salut, S.A.",
  ministerio: "Ministerio de Hacienda",
  sector: "sanidad",
  procedimiento: "1",
  tramitacion: "2",
  sistema_contratacion: "sda",
  n_lotes: 3,
  peso_precio_pct: 60,
  garantia_definitiva_pct: 5,
  certificaciones: ["ENS", "ISO 27001", "ISO 9001"],
  pliegos: "leidos",
  fecha_publicacion: "2026-12-20",
  fecha_actualizacion_fuente: "2026-12-28T09:00:00+01:00",
  primera_extraccion: "2026-12-21T05:00:00+00:00",
  fecha_limite: "2027-01-12",
  duracion_meses: 24,
  fecha_inicio: "2027-03-01",
  fecha_fin: "2029-02-28",
  admite_prorroga: true,
  score: 80,
  band: "Caliente",
});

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
