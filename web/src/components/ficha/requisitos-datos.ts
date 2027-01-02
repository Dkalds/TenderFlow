import * as pliego from "@/components/ficha/requisitos-del-pliego";
import { importe, porcentaje, sinVacios, type Criterio, type Requisito } from "@/components/ficha/requisitos-tipos";
import type { CondicionesAmbito, CriterioOficial, RequisitoSolvenciaOficial } from "@/hooks/use-condiciones-oficiales";
import type { ChecklistFamiliaResultado } from "@/hooks/use-pursuit-checklist";
import type { TenderFactSheet } from "@/lib/api-types";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { formatFechaExpediente, formatNumber } from "@/lib/utils";

/**
 * Lo que piden para presentarse y para cumplir el contrato, venga del anuncio o
 * del pliego, llevado a la misma fila. Funciones puras: ni suman ni completan
 * (ADR-014), solo dicen en castellano lo que la API publicó de cada dato.
 */

/* ── El anuncio ───────────────────────────────────────────────────────── */

function criteriosOficiales({ criterios = [] }: CondicionesAmbito): Criterio[] {
  const pesoPublicado = (c: CriterioOficial) => (c.peso != null ? `Peso publicado: ${formatNumber(c.peso)}` : null);
  return criterios
    .filter((c) => c.padre_orden == null)
    .map((c) => ({
      titulo: c.descripcion ?? "Criterio sin descripción",
      detalle: c.nota,
      pct: c.peso_pct ?? null,
      esPrecio: c.es_precio,
      datos: sinVacios([c.peso_pct == null && pesoPublicado(c)]),
      citas: [],
      // Un subcriterio va con el peso publicado: su escala es la de su criterio.
      hijos: criterios
        .filter((hijo) => hijo.padre_orden === c.orden)
        .map((hijo) => ({ texto: hijo.descripcion ?? "Subcriterio sin descripción", peso: pesoPublicado(hijo) })),
    }));
}

const SOLVENCIA: Record<RequisitoSolvenciaOficial["clase"], { rotulo: string; vacio: string }> = {
  // Los de `_SIN_DESCRIPCION_OFICIAL` (`services/go_no_go.py`): con otro nombre, la fila no encuentra su contraste.
  tecnica: { rotulo: "Técnica", vacio: "Solvencia técnica (publicación oficial)" },
  economica: { rotulo: "Económica", vacio: "Solvencia económica (publicación oficial)" },
  clasificacion: { rotulo: "Clasificación", vacio: "Clasificación exigida" },
};

function solvenciaOficial({ solvencia = [], lote_numero: lote }: CondicionesAmbito): Requisito[] {
  return solvencia.map((s) => {
    const { rotulo, vacio } = SOLVENCIA[s.clase];
    const titulo =
      (s.clase === "clasificacion" ? sinVacios([s.tipo_codigo, s.descripcion]).join(" · ") : s.descripcion) || vacio;
    return {
      titulo,
      datos: sinVacios([rotulo, s.umbral_importe != null && `Umbral ${importe(s.umbral_importe, s.moneda)}`]),
      citas: [],
      contraste:
        s.clase === "clasificacion"
          ? undefined
          : {
              familia: s.clase === "tecnica" ? "technical_solvency" : "economic_solvency",
              // El contraste nombra el lote delante cuando lo hay (`services/go_no_go.py`).
              texto: lote != null ? `Lote ${lote} · ${titulo}` : titulo,
            },
    };
  });
}

/** Los tipos de CODICE que se conocen, como en `services/rag/contraste_oficial.py`; otro se enseña con su código. */
const GARANTIA: Record<string, string> = { "1": "Garantía provisional", "2": "Garantía definitiva" };

function garantiasOficiales({ garantias = [] }: CondicionesAmbito): Requisito[] {
  return garantias.map((g) => {
    const titulo = g.descripcion ?? GARANTIA[g.tipo_codigo ?? ""];
    const datos = sinVacios([
      !titulo && g.tipo_codigo && `Tipo ${g.tipo_codigo}`,
      g.porcentaje != null && porcentaje(g.porcentaje),
      g.importe != null && importe(g.importe, g.moneda),
    ]);
    return { titulo: titulo ?? "Garantía exigida", datos, citas: [] };
  });
}

/** Los lotes que piden exactamente lo mismo, juntos: veinte lotes iguales se leen una vez. */
export function porAmbito<T>(
  ambitos: readonly CondicionesAmbito[],
  leer: (ambito: CondicionesAmbito) => T[],
): { rotulo: string | null; items: T[] }[] {
  const grupos = new Map<string, { ambitos: CondicionesAmbito[]; items: T[] }>();
  for (const ambito of ambitos) {
    const items = leer(ambito);
    if (items.length === 0) continue;
    // El texto del contraste lleva el lote y separaría lo que es igual.
    const clave = JSON.stringify(items, (nombre, valor: unknown) => (nombre === "contraste" ? undefined : valor));
    const grupo = grupos.get(clave);
    if (grupo) grupo.ambitos.push(ambito);
    else grupos.set(clave, { ambitos: [ambito], items });
  }
  return [...grupos.values()].map((grupo) => ({ rotulo: rotuloDeAmbitos(grupo.ambitos), items: grupo.items }));
}

function rotuloDeAmbitos(ambitos: CondicionesAmbito[]): string | null {
  const lotes = ambitos.flatMap((a) => (a.lote_numero != null ? [a.lote_numero] : []));
  const [primero] = ambitos;
  // Lo que pide el expediente entero es de todos, aunque un lote lo repita.
  if (lotes.length < ambitos.length || !primero) return null;
  if (ambitos.length > 1) return `Lotes ${new Intl.ListFormat("es").format(lotes)}`;
  return sinVacios([`Lote ${lotes[0]}`, primero.lote_titulo]).join(" · ");
}

/* ── Los lotes ────────────────────────────────────────────────────────── */

type LoteVisible = {
  numero?: string | null;
  titulo?: string | null;
  importe?: number | null;
  importe_tipo?: string | null;
  fecha_limite?: string | null;
};

const IVA: Record<string, string> = { sin_iva: "sin IVA", con_iva: "con IVA" };

function filaDeLote(lote: LoteVisible): Requisito {
  return {
    titulo: sinVacios([lote.numero && `Lote ${lote.numero}`, lote.titulo ?? "Sin título publicado"]).join(" · "),
    datos: sinVacios([
      lote.importe != null && `${importe(lote.importe)} ${IVA[lote.importe_tipo ?? ""] ?? "IVA sin confirmar"}`,
      lote.fecha_limite && `Límite ${formatFechaExpediente(lote.fecha_limite)}`,
    ]),
    citas: [],
  };
}

/**
 * Los lotes del expediente o, sin ellos, los de su anuncio en otra plataforma;
 * y los del pliego. `leidos`: la fuente ya dice que no hay división, y entonces
 * un único «lote» del pliego es el contrato entero.
 */
export function lotesDe(
  propios: readonly LoteVisible[],
  ambitos: readonly CondicionesAmbito[],
  hechos: TenderFactSheet | null,
  leidos: boolean,
): { publicados: Requisito[]; delPliego: Requisito[] } {
  // shortcut: un aviso con lotes que no publica condiciones no trae ámbitos, y
  // aquí se lee como un solo contrato; subirlo si la API da los lotes del aviso.
  const delAnuncio: LoteVisible[] = ambitos.flatMap((a) =>
    a.lote_numero != null ? [{ numero: a.lote_numero, titulo: a.lote_titulo }] : [],
  );
  const publicados = (propios.length > 0 ? propios : delAnuncio).map(filaDeLote);
  const delPliego = hechos ? pliego.lotes(hechos) : [];
  const esElContrato = publicados.length === 0 && leidos && delPliego.length === 1;
  return { publicados, delPliego: esElContrato ? [] : delPliego };
}

/**
 * A cuántos de sus `n` lotes puede ir una empresa, o `null` si no hay tope: el anuncio
 * no lo dice, o publica el total de lotes, que no limita nada.
 */
export function limiteDeLotes(
  { max_lotes_oferta: oferta, max_lotes_adjudicacion: adjudicacion }: LimitesPublicados,
  n: number,
): string | null {
  const aOfertar = oferta != null && oferta < n ? oferta : null;
  const aGanar = adjudicacion != null && adjudicacion < (aOfertar ?? n) ? adjudicacion : null;
  if (aOfertar == null) return aGanar == null ? null : `Puedes ganar ${aGanar} de los ${n} lotes como mucho.`;
  return `Puedes presentarte a ${aOfertar} de los ${n} lotes${aGanar == null ? "" : ` y ganar ${aGanar} como mucho`}.`;
}

type LimitesPublicados = Pick<LicitacionDetail, "max_lotes_oferta" | "max_lotes_adjudicacion">;

/* ── Los apartados ────────────────────────────────────────────────────── */

export type ClaveGrupo = "presentarte" | "contrato";

interface Fuentes<T> {
  titulo: string;
  /** Los que publica el anuncio salen siempre, aunque sea para decir qué falta. */
  delAnuncio?: (ambito: CondicionesAmbito) => T[];
  delPliego: (hechos: TenderFactSheet) => T[];
}

export interface Apartado extends Fuentes<Requisito> {
  grupo: ClaveGrupo;
  /** Donde caben dos columnas. Fija, para que desplegar una lista no mueva las demás de sitio. */
  columna: 1 | 2;
}

/** Aparte del resto: se pintan con su peso, no como una lista de requisitos. */
export const CRITERIOS = {
  titulo: "Criterios de adjudicación",
  delAnuncio: criteriosOficiales,
  delPliego: pliego.criteriosDelPliego,
} satisfies Fuentes<Criterio>;

export const APARTADOS: Apartado[] = [
  {
    // Una sola: la clasificación empresarial acredita la técnica y la económica.
    titulo: "Solvencia",
    grupo: "presentarte",
    columna: 1,
    delAnuncio: solvenciaOficial,
    delPliego: pliego.solvencia,
  },
  {
    titulo: "Garantías",
    grupo: "presentarte",
    columna: 1,
    delAnuncio: garantiasOficiales,
    delPliego: pliego.garantias,
  },
  { titulo: "Certificaciones", grupo: "presentarte", columna: 2, delPliego: pliego.certificaciones },
  { titulo: "Equipo requerido", grupo: "presentarte", columna: 2, delPliego: pliego.equipo },
  { titulo: "Documentación a presentar", grupo: "presentarte", columna: 2, delPliego: pliego.documentacion },
  { titulo: "Fechas críticas", grupo: "presentarte", columna: 2, delPliego: pliego.fechasCriticas },
  { titulo: "Niveles de servicio (ANS/SLA)", grupo: "contrato", columna: 1, delPliego: pliego.nivelesDeServicio },
  { titulo: "Penalizaciones", grupo: "contrato", columna: 1, delPliego: pliego.penalizaciones },
  { titulo: "Subcontratación", grupo: "contrato", columna: 2, delPliego: pliego.subcontratacion },
  { titulo: "Subrogación de personal (art. 130)", grupo: "contrato", columna: 2, delPliego: pliego.subrogacion },
  { titulo: "Prórrogas", grupo: "contrato", columna: 2, delPliego: pliego.prorrogas },
];

/** De mayor a menor peso; si a alguno le falta el suyo, en el orden en que se publicaron. */
export function porPeso(criterios: Criterio[]): Criterio[] {
  if (criterios.some((c) => c.pct == null)) return criterios;
  return criterios.toSorted((a, b) => (b.pct ?? 0) - (a.pct ?? 0));
}

/* ── El contraste con tu capacidad ────────────────────────────────────── */

type ItemContrastado = NonNullable<ChecklistFamiliaResultado["items"]>[number];

/**
 * El veredicto de un requisito, buscado por el texto con el que lo nombra la
 * API. Dos requisitos con el mismo nombre y distinto veredicto o motivo no se
 * reparten a ojo: ninguno lo lleva.
 */
export function contrasteDe(
  requisito: Requisito,
  familias: readonly ChecklistFamiliaResultado[],
): ItemContrastado | null {
  const { contraste } = requisito;
  if (!contraste) return null;
  const iguales = (familias.find((f) => f.familia === contraste.familia)?.items ?? []).filter(
    (item) => item.requisito === contraste.texto,
  );
  const [primero] = iguales;
  if (!primero) return null;
  return iguales.every((i) => i.veredicto === primero.veredicto && i.motivo === primero.motivo) ? primero : null;
}

type Leido = { ambitos: readonly CondicionesAmbito[] | null; hechos: TenderFactSheet | null };

/** Lo que piden, tal como lo dicen el anuncio y el pliego, de todo lo que se contrasta. */
export function filasContrastables({ ambitos, hechos }: Leido): Requisito[] {
  return APARTADOS.flatMap((a) => [
    ...(ambitos ?? []).flatMap((ambito) => a.delAnuncio?.(ambito) ?? []),
    ...(hechos ? a.delPliego(hechos) : []),
  ]).filter((fila) => fila.contraste);
}

/**
 * Los apartados sin lo que ya se contrasta en otro sitio de la pantalla. Uno que
 * se queda sin nada desaparece: diría que falta lo que está más arriba.
 */
export function sinLoContrastado(
  apartados: readonly Apartado[],
  familias: readonly ChecklistFamiliaResultado[],
  { ambitos, hechos }: Leido,
): Apartado[] {
  const resto = (filas: Requisito[]) => filas.filter((fila) => !contrasteDe(fila, familias));
  const cuantas = (a: Apartado) =>
    (ambitos ?? []).flatMap((ambito) => a.delAnuncio?.(ambito) ?? []).length +
    (hechos ? a.delPliego(hechos).length : 0);
  return apartados.flatMap((a) => {
    const { delAnuncio } = a;
    const suyo: Apartado = {
      ...a,
      delAnuncio: delAnuncio && ((ambito) => resto(delAnuncio(ambito))),
      delPliego: (leidos) => resto(a.delPliego(leidos)),
    };
    return cuantas(a) > 0 && cuantas(suyo) === 0 ? [] : [suyo];
  });
}
