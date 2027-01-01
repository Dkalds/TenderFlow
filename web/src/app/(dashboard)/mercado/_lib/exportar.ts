/** La descarga de Mercado: lo que enseña la vista, tal como lo manda la API (ADR-014). */
import { csvBlob, descargarBlob } from "@/lib/export";
import type { Ambito, Mercado } from "./cifras";

export type VistaMercado = "panorama" | "tecnologias" | "territorio";
type Celda = string | number | null | undefined;

const COMUNES = ["licitaciones_anterior", "licitaciones", "presupuesto_tipico_eur"];

/** Con letras: Excel lee «3-4» como el 3 de abril. */
const rango = (desde: number, hasta?: number | null) => (hasta == null ? `${desde} o más` : `${desde} a ${hasta}`);

function panorama({ meses }: Mercado, ambito: Ambito): Celda[][] {
  const { tramos, ofertas, organos_principales: organos = [], comunidades = [] } = ambito;
  return [
    ["seccion", "concepto", "licitaciones", "importe_eur", "contratos", "baja_mediana_pct"],
    ...ambito.por_mes.map((n, i) => ["Mes", meses[i], n]),
    ...tramos.map((t) => ["Presupuesto", rango(t.desde ?? 0, t.hasta), t.licitaciones, t.importe]),
    ...ofertas.map((o, i) => {
      const fin = ofertas[i + 1]?.desde;
      const cuantas = fin === o.desde + 1 ? o.desde : rango(o.desde, fin && fin - 1);
      return ["Ofertas", cuantas, null, null, o.contratos, o.baja_mediana];
    }),
    ...organos.map((o) => ["Órgano", o.organo, o.licitaciones]),
    ...comunidades.filter((c) => !c.incompleta).map((c) => ["Comunidad", c.ccaa, c.actual]),
  ];
}

const tecnologias = ({ ambitos }: Mercado): Celda[][] => [
  [
    "grupo",
    "codigo",
    "nombre",
    ...COMUNES,
    "presupuesto_p25_eur",
    "presupuesto_p75_eur",
    "contratos",
    "una_oferta_pct",
    "baja_mediana_pct",
    "en_plazo",
  ],
  ...ambitos.map((a) => [
    a.grupo,
    a.codigo,
    a.nombre,
    a.anterior,
    a.actual,
    a.presupuesto_tipico,
    a.presupuesto_p25,
    a.presupuesto_p75,
    a.contratos,
    a.una_oferta_pct,
    a.baja_mediana,
    a.en_plazo,
  ]),
];

const territorio = (ambito: Ambito): Celda[][] => [
  ["comunidad", ...COMUNES, "contratos", "una_oferta_pct", "en_plazo", "en_su_plataforma", "datos_incompletos"],
  ...(ambito.comunidades ?? []).map((c) => [
    c.ccaa,
    c.anterior,
    c.actual,
    c.presupuesto_tipico,
    c.contratos,
    c.una_oferta_pct,
    c.en_plazo,
    c.otras_plataformas,
    c.incompleta ? "sí" : "no",
  ]),
];

/** Las filas del CSV, con la cabecera. */
export function filasDelMercado(mercado: Mercado, ambito: Ambito, vista: VistaMercado): Celda[][] {
  if (vista === "panorama") return panorama(mercado, ambito);
  return vista === "tecnologias" ? tecnologias(mercado) : territorio(ambito);
}

export function exportarMercado(mercado: Mercado, ambito: Ambito, vista: VistaMercado): void {
  const de = vista === "tecnologias" || ambito.grupo === "todo" ? "" : `-${ambito.codigo.toLowerCase()}`;
  const nombre = `mercado-${vista}${de}-${mercado.hasta}.csv`;
  descargarBlob(nombre, csvBlob(filasDelMercado(mercado, ambito, vista)), "mercado");
}
