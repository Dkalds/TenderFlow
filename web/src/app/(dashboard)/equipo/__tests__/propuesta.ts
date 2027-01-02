import type { Schemas } from "@/lib/api-types";

type Propuesta = Schemas["PropuestaDePerfil"];

/** Lo que responde `GET /me/profile/propuesta` de una empresa con contratos de SAP y de Oracle. */
export const propuesta = (cambios: Partial<Propuesta> = {}): Propuesta => ({
  empresa: "ACME SERVICIOS SL",
  nif: "B12345674", // pragma: allowlist secret
  contratos: 3,
  importe_adjudicado: 3e6,
  organismos: 2,
  desde: 2024,
  tecnologias: [
    { tecnologia: "SAP", contratos: 2 },
    { tecnologia: "ORACLE", contratos: 1 },
  ],
  palabras: [],
  cpvs: [{ codigo: "72260000", nombre: "Servicios de software", contratos: 3, marcada: true }],
  comunidades: [
    { ccaa: "Madrid", contratos: 2, marcada: true },
    { ccaa: "Aragón", contratos: 1, marcada: false },
  ],
  importe_min: 40_000,
  importe_max: 750_000,
  es_pyme: true,
  referencias: [
    { organo: "SESCAM", importe_eur: 2e6, anio: 2026, tecnologia: "SAP", expediente_id: "A" },
    { organo: "AEAT", importe_eur: null, anio: 2025, tecnologia: "Oracle", expediente_id: "B" },
  ],
  certificaciones: [],
  domicilio: null,
  ...cambios,
});

/** Lo que añade a la propuesta estar en el registro del CCN. */
export const DEL_CCN = {
  certificaciones: [
    {
      nombre: "ENS, categoría media",
      tipo: "certificacion_tecnica",
      ambito: "company",
      vigente_hasta: "2028-12-17",
    },
  ],
  domicilio: "CALLE SOL, 1, GRANADA",
} satisfies Partial<Propuesta>;
