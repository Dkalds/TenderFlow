/** Datos de los tests de Licitaciones. Solo datos: sin mocks. */
import type { Schemas } from "@/lib/api-types";
import { aFila, diaNumero, type Fila, type Licitacion } from "../filtros";
import type { RotuloValor } from "../orden";

/** Un jueves. */
export const HOY = diaNumero("2026-12-31")!;

export function licitacion(datos: Partial<Licitacion> & { id_externo: string }): Licitacion {
  return {
    titulo: `Licitación ${datos.id_externo}`,
    estado: "PUB",
    n_lotes: 0,
    origen: "placsp",
    pliegos: "publicados",
    ...datos,
  };
}

/** Como las da la API cuando ya no están en plazo: por columnas, y cada texto una vez. */
export function fueraDePlazo(items: readonly Licitacion[]): Schemas["FueraDePlazo"] {
  const columna = <T>(lee: (lic: Licitacion) => T | null | undefined) => items.map((lic) => lee(lic) ?? null);
  const textos = (lee: (lic: Licitacion) => string | null | undefined) => {
    const valores = [...new Set(items.flatMap((lic) => lee(lic) ?? []))];
    return { valores, filas: columna(lee).map((texto) => (texto == null ? null : valores.indexOf(texto))) };
  };
  const listas = (lee: (lic: Licitacion) => readonly string[] | null | undefined) => {
    const valores = [...new Set(items.flatMap((lic) => lee(lic) ?? []))];
    return { valores, filas: columna(lee).map((lista) => lista && lista.map((texto) => valores.indexOf(texto))) };
  };
  return {
    id_externo: items.map((lic) => lic.id_externo),
    titulo: items.map((lic) => lic.titulo),
    expediente: columna((lic) => lic.expediente),
    organo_contratacion: textos((lic) => lic.organo_contratacion),
    estado: textos((lic) => lic.estado),
    fecha_publicacion: textos((lic) => lic.fecha_publicacion),
    fecha_limite: textos((lic) => lic.fecha_limite),
    fecha_inicio: textos((lic) => lic.fecha_inicio),
    fecha_fin: textos((lic) => lic.fecha_fin),
    fecha_actualizacion_fuente: textos((lic) => lic.fecha_actualizacion_fuente),
    primera_extraccion: textos((lic) => lic.primera_extraccion),
    fecha_adjudicacion: textos((lic) => lic.fecha_adjudicacion),
    ccaa: textos((lic) => lic.ccaa),
    provincia: textos((lic) => lic.provincia),
    tecnologia: textos((lic) => lic.tecnologia),
    ml_tech_principal: textos((lic) => lic.ml_tech_principal),
    procedimiento: textos((lic) => lic.procedimiento),
    tramitacion: textos((lic) => lic.tramitacion),
    tipo_contrato: textos((lic) => lic.tipo_contrato),
    grupo_cpv: textos((lic) => lic.grupo_cpv),
    sistema_contratacion: textos((lic) => lic.sistema_contratacion),
    ministerio: textos((lic) => lic.ministerio),
    sector: textos((lic) => lic.sector),
    origen: textos((lic) => lic.origen),
    pliegos: textos((lic) => lic.pliegos),
    certificaciones: listas((lic) => lic.certificaciones),
    adjudicatarios: listas((lic) => lic.adjudicatarios),
    importe: columna((lic) => lic.importe),
    importe_con_iva: columna((lic) => lic.importe_con_iva),
    valor_estimado: columna((lic) => lic.valor_estimado),
    peso_precio_pct: columna((lic) => lic.peso_precio_pct),
    garantia_definitiva_pct: columna((lic) => lic.garantia_definitiva_pct),
    duracion_meses: columna((lic) => lic.duracion_meses),
    n_lotes: columna((lic) => lic.n_lotes),
    importe_adjudicado: columna((lic) => lic.importe_adjudicado),
    baja_real_pct: columna((lic) => lic.baja_real_pct),
    n_ofertas: columna((lic) => lic.n_ofertas),
    admite_prorroga: columna((lic) => lic.admite_prorroga),
    fondos_ue: columna((lic) => lic.fondos_ue),
    pyme: columna((lic) => lic.pyme),
    grupos_cpv: {},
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
  baja_desde_pct: 2,
  baja_hasta_pct: 18,
  ccaa: "Cataluña",
  provincia: "Barcelona",
  organo_contratacion: "Agència de Salut, S.A.",
  ministerio: "Ministerio de Hacienda",
  sector: "sanidad",
  procedimiento: "1",
  tramitacion: "2",
  sistema_contratacion: "sda",
  negocio_enlazado: { contratos: 2, importe: 340_000 },
  negocio_del_organo: { contratos: 95, importe: 66_640_000 },
  n_lotes: 3,
  ofertas_esperadas: 2,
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
  fondos_ue: true,
  convocatoria_anterior: "desierto",
  score: 80,
  band: "Caliente",
  adjudicatarios: ["Uno, S.L.", "Dos, S.A."],
  importe_adjudicado: 80_000,
  baja_real_pct: 20,
  n_ofertas: 4,
  pyme: true,
  fecha_adjudicacion: "2026-11-15",
});

export const fila = (id: string, datos: Partial<Licitacion> = {}): Fila =>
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
