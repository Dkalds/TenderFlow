/** Un mercado de prueba: las cifras de la propuesta de diseño, recortadas. */
import type { Ambito, Comunidad, Mercado } from "../_lib/cifras";

const CORTES = [null, 15_000, 60_000, 140_000, 500_000, 1_000_000, 5_000_000, null];

export const comunidad = (ccaa: string, actual: number, resto: Partial<Comunidad> = {}): Comunidad => ({
  ccaa,
  anterior: actual,
  actual,
  contratos: 2 * actual,
  en_plazo: 0,
  otras_plataformas: 0,
  incompleta: false,
  ...resto,
});

/** Un ámbito con doce meses iguales de `anterior` y doce de `actual`. */
export function ambito(codigo: string, anterior: number, actual: number, resto: Partial<Ambito> = {}): Ambito {
  const licitaciones = [5, 33, 31, 34, 8, 17, 8];
  return {
    codigo,
    nombre: codigo,
    grupo: "fabricante",
    anterior,
    actual,
    por_mes: [...Array<number>(12).fill(anterior / 12), ...Array<number>(12).fill(actual / 12)],
    sin_importe: 0,
    sin_comunidad: 0,
    presupuesto_p25: 55_444,
    presupuesto_tipico: 132_000,
    presupuesto_p75: 439_661,
    tramos: licitaciones.map((n, i) => ({
      desde: CORTES[i],
      hasta: CORTES[i + 1],
      licitaciones: n,
      importe: n * 100_000,
    })),
    contratos: 282,
    una_oferta_pct: 45,
    ofertas: [
      { desde: 1, contratos: 127, baja_mediana: 1.7 },
      { desde: 2, contratos: 56, baja_mediana: 8 },
      { desde: 3, contratos: 75, baja_mediana: 10.1 },
      { desde: 5, contratos: 24, baja_mediana: null },
    ],
    baja_mediana: 6.9,
    organos: 73,
    organos_principales: [{ organo: "Mutua Universal Mugenat", licitaciones: 19 }],
    comunidades: [],
    en_plazo: 7,
    cierran_pronto: 4,
    recientes: [],
    recientes_fuera: 0,
    ...resto,
  };
}

export const CENTRAL = "Dirección General de Racionalización-Junta de Contratación Centralizada";

export const TODA = ambito("TODO", 6862, 6678, {
  nombre: "Toda la tecnología",
  grupo: "todo",
  sin_importe: 34,
  sin_comunidad: 258,
  presupuesto_tipico: 68_005,
  una_oferta_pct: 52.8,
  ofertas: [
    { desde: 1, contratos: 6126, baja_mediana: 0.002 },
    { desde: 2, contratos: 1680, baja_mediana: 11.5 },
    { desde: 3, contratos: 1915, baja_mediana: 16 },
    { desde: 5, contratos: 1885, baja_mediana: 22.4 },
  ],
  contratos: 11_606,
  organos: 1831,
  organos_principales: [
    { organo: CENTRAL, licitaciones: 746 },
    { organo: "Universitat de Barcelona", licitaciones: 49 },
  ],
  comunidades: [
    comunidad("Madrid", 1844, {
      anterior: 2126,
      en_plazo: 60,
      presupuesto_tipico: 118_682,
      una_oferta_pct: 51,
      organo_principal: { organo: CENTRAL, licitaciones: 730 },
      especialidad: { codigo: "DESARROLLO", nombre: "Desarrollo de software", pct: 17, pct_media: 13 },
    }),
    comunidad("Cataluña", 1465, { presupuesto_tipico: 49_973, una_oferta_pct: 57, en_plazo: 46 }),
    comunidad("País Vasco", 31, { otras_plataformas: 220, incompleta: true }),
    comunidad("Ceuta", 0),
  ],
  en_plazo: 264,
  cierran_pronto: 126,
});

export const SAP = ambito("SAP", 192, 137, {
  comunidades: [
    comunidad("Cataluña", 45),
    comunidad("Madrid", 35, { en_plazo: 3 }),
    comunidad("País Vasco", 2, { incompleta: true }),
  ],
});

/** Tan pocas que no hay cifras que dar, solo las licitaciones. */
export const IBM = ambito("IBM", 6, 10, {
  presupuesto_p25: null,
  presupuesto_tipico: null,
  presupuesto_p75: null,
  una_oferta_pct: null,
  baja_mediana: null,
  contratos: 4,
  organos: 9,
  organos_principales: [],
  en_plazo: 0,
  cierran_pronto: 0,
  recientes: [
    {
      id_externo: "PL-1",
      titulo: "Mantenimiento de IBM Power",
      fecha_publicacion: "2026-11-10",
      importe: 48_000,
      fuera_del_total: false,
    },
    {
      id_externo: "PL-2",
      titulo: "Licencias de IBM",
      fecha_publicacion: "2026-10-02",
      importe: null,
      fuera_del_total: true,
    },
  ],
  recientes_fuera: 1,
});

const proyecto = (codigo: string, nombre: string, anterior: number, actual: number, resto: Partial<Ambito> = {}) =>
  ambito(codigo, anterior, actual, { nombre, grupo: "proyecto", ...resto });

export const MERCADO: Mercado = {
  desde: "2026-01-01",
  hasta: "2026-12-31",
  meses: Array.from({ length: 24 }, (_, i) => `${i < 12 ? 2025 : 2026}-${String((i % 12) + 1).padStart(2, "0")}`),
  con_fabricante: 910,
  cierre_pronto: "2027-01-16",
  ambitos: [
    TODA,
    proyecto("CLOUD_INFRA", "Infraestructura, cloud y redes", 1791, 1816, { una_oferta_pct: 55 }),
    ambito("MICROSOFT", 396, 450, { nombre: "Microsoft Dynamics / Azure", contratos: 711, una_oferta_pct: 25 }),
    ambito("ORACLE", 229, 227, { nombre: "Oracle", contratos: 412, una_oferta_pct: 75, organos_principales: [] }),
    proyecto("ERP", "ERP (genérico)", 134, 158, { una_oferta_pct: 70 }),
    SAP,
    IBM,
    ambito("48000000", 878, 898, { nombre: "Paquetes de software", grupo: "cpv" }),
    ambito("72000000", 760, 612, { nombre: "Servicios TI: consultoría y desarrollo", grupo: "cpv" }),
  ],
};
