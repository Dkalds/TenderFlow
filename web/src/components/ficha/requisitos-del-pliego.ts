import { importe, porcentaje, sinVacios, type Criterio, type Requisito } from "@/components/ficha/requisitos-tipos";
import type { Schemas, TenderFactSheet } from "@/lib/api-types";
import { formatFechaExpediente, formatNumber } from "@/lib/utils";

/** Lo extraído del pliego (`GET /ficha-pliego`), llevado a la fila común de Requisitos. */

/** «1 persona», «3 años»: el número con su nombre en singular o plural. */
function contar(n: number, uno: string, varios: string): string {
  return `${formatNumber(n)} ${n === 1 ? uno : varios}`;
}

/** La confianza que declara el modelo no está calibrada: se dice en palabras, y solo si no es alta. */
function confianza(valor: number): Requisito["confianza"] {
  if (valor >= 0.75) return undefined;
  return valor >= 0.45 ? "media" : "baja";
}

type Hecho = Schemas["FactItem"];

function delPliego(hecho: Hecho, titulo: string | null | undefined, datos: Parameters<typeof sinVacios>[0]): Requisito {
  const nombre = titulo || hecho.description || "Dato del pliego";
  return {
    titulo: nombre,
    detalle: hecho.description !== nombre ? hecho.description : null,
    datos: sinVacios(datos),
    citas: hecho.evidence ?? [],
    confianza: confianza(hecho.confidence),
  };
}

const TIPO_CRITERIO: Partial<Record<Schemas["WeightedCriterion"]["criterion_type"], string>> = {
  judgement: "Juicio de valor",
  automatic: "Automático",
};

export function criteriosDelPliego(hechos: TenderFactSheet): Criterio[] {
  return (hechos.award_criteria ?? []).map((c) => ({
    ...delPliego(c, c.name, [
      TIPO_CRITERIO[c.criterion_type],
      c.minimum_threshold_points != null
        ? `Corte mín. ${formatNumber(c.minimum_threshold_points)} puntos`
        : c.minimum_threshold_pct != null && `Corte mín. ${porcentaje(c.minimum_threshold_pct)}`,
    ]),
    pct: c.weight_pct ?? null,
    esPrecio: c.criterion_type === "price",
    hijos: [],
  }));
}

export function lotes(hechos: TenderFactSheet): Requisito[] {
  return (hechos.lots ?? []).map((lote) => {
    const fila = delPliego(lote, lote.name, [
      lote.amount_eur != null && `${importe(lote.amount_eur)} IVA sin confirmar`,
    ]);
    return { ...fila, titulo: sinVacios([lote.lot_number && `Lote ${lote.lot_number}`, fila.titulo]).join(" · ") };
  });
}

const conImporte = (hechos: Schemas["MonetaryFact"][] | undefined, rotulo?: string): Requisito[] =>
  (hechos ?? []).map((h) => delPliego(h, null, [rotulo, h.amount_eur != null && importe(h.amount_eur)]));

export const garantias = (hechos: TenderFactSheet) => conImporte(hechos.guarantees);
export const penalizaciones = (hechos: TenderFactSheet) => conImporte(hechos.penalties);

export function solvencia(hechos: TenderFactSheet): Requisito[] {
  return [
    ...(hechos.technical_solvency ?? []).map((s): Requisito => ({
      ...delPliego(s, null, ["Técnica"]),
      contraste: { familia: "technical_solvency", texto: s.description },
    })),
    ...conImporte(hechos.economic_solvency, "Económica").map((s): Requisito => ({
      ...s,
      contraste: { familia: "economic_solvency", texto: s.titulo },
    })),
  ];
}

export function equipo(hechos: TenderFactSheet): Requisito[] {
  return (hechos.team_requirements ?? []).map((t) => ({
    ...delPliego(t, t.role, [
      t.quantity != null && contar(t.quantity, "persona", "personas"),
      t.minimum_years != null && `${contar(t.minimum_years, "año", "años")} de experiencia`,
    ]),
    contraste: { familia: "team_requirements" as const, texto: t.role || t.description },
  }));
}

const AMBITO_CERTIFICADO: Record<string, string> = { company: "De la empresa", team: "Del equipo" };

export function certificaciones(hechos: TenderFactSheet): Requisito[] {
  return (hechos.certifications ?? []).map((c) => ({
    ...delPliego(c, c.name, [AMBITO_CERTIFICADO[c.scope]]),
    contraste: { familia: "certifications" as const, texto: c.name },
  }));
}

const SOBRE: Record<string, string> = { sobre_a: "Sobre A", sobre_b: "Sobre B", sobre_c: "Sobre C" };

export function documentacion(hechos: TenderFactSheet): Requisito[] {
  return (hechos.required_documents ?? []).map((d) =>
    delPliego(d, d.name, [
      SOBRE[d.scope],
      d.subsanable === true ? "Subsanable" : d.subsanable === false && "No subsanable",
    ]),
  );
}

export function subrogacion(hechos: TenderFactSheet): Requisito[] {
  return (hechos.subrogation ?? []).map((s) =>
    delPliego(s, null, [
      s.obligatoria === true ? "Obligatoria" : s.obligatoria === false && "Sin subrogación",
      s.num_personas != null && contar(s.num_personas, "persona", "personas"),
      s.coste_anual_eur != null && `${importe(s.coste_anual_eur)} al año`,
      s.convenio && `Convenio: ${s.convenio}`,
    ]),
  );
}

export const fechasCriticas = (hechos: TenderFactSheet): Requisito[] =>
  (hechos.critical_deadlines ?? []).map((f) =>
    delPliego(f, f.name, [f.date_value && formatFechaExpediente(f.date_value)]),
  );

export const nivelesDeServicio = (hechos: TenderFactSheet): Requisito[] =>
  (hechos.service_levels ?? []).map((n) => delPliego(n, n.name, [n.target && `Objetivo ${n.target}`]));

export const subcontratacion = (hechos: TenderFactSheet): Requisito[] =>
  (hechos.subcontracting ?? []).map((s) => delPliego(s, null, []));

export const prorrogas = (hechos: TenderFactSheet): Requisito[] =>
  (hechos.extensions ?? []).map((p) => delPliego(p, null, []));
