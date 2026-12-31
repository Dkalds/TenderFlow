/**
 * Las seis fases de una oportunidad con lo que se sabe de cada una: cuándo pasó
 * por ella, cómo se resolvió o qué fecha la espera.
 */
import { diaYMes } from "@/components/pursuits/pursuit-piezas";
import { plazoVisual, statusLabel } from "@/components/pursuits/pursuit-presenters";
import { esTerminal, faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import { FASES, faseDe, type FaseKey } from "../../_lib/fases";
import { LIENZO } from "./rio-ficha";

export interface FaseFicha {
  key: FaseKey;
  titulo: string;
  detalle: string | null;
  hecha: boolean;
  actual: boolean;
}

/** «8 ene», sin partirse entre líneas. */
export function diaCorto(iso: string): string {
  const { dia, mes } = diaYMes(iso);
  return `${dia}\u00a0${mes}`;
}
const corta = (iso: string | null | undefined) => (iso ? diaCorto(iso) : null);

/** Cuándo se movió a `fase`, según el historial. */
function entradaEn(pursuit: Pursuit, fase: string): string | null {
  const evento = pursuit.events?.find(({ payload }) => {
    const cambios = payload?.changes as { status?: { to?: unknown } } | undefined;
    return cambios?.status?.to === fase;
  });
  return evento?.created_at ?? null;
}

/** Solo un hito publicado es una fecha; la estimación va siempre como intervalo. */
function adjudicacionDe({ expected_award: prevista }: Pursuit): string | null {
  if (!prevista) return null;
  return prevista.metodo === "hito" ? corta(prevista.fecha) : `Entre ${corta(prevista.p25)} y ${corta(prevista.p75)}`;
}

export function fasesDe(pursuit: Pursuit, kit?: { listos: number; total: number }): FaseFicha[] {
  const actual = FASES.findIndex(({ key }) => key === faseDe(pursuit.status));
  const cerrada = esTerminal(pursuit.status);
  const plazo = plazoVisual(pursuit.tender_deadline);
  const decision = { pending: null, go: "Go", no_go: "No-Go" }[pursuit.decision];

  const detalle: Record<FaseKey, string | null> = {
    identified: corta(pursuit.identified_at),
    qualifying: corta(entradaEn(pursuit, "qualifying")),
    go_no_go: decision
      ? [decision, corta(pursuit.decision_at)].filter(Boolean).join(", ")
      : corta(entradaEn(pursuit, "go_no_go")),
    preparing:
      pursuit.status === "preparing" && kit?.total
        ? `${kit.listos} de ${kit.total} listos`
        : corta(entradaEn(pursuit, "preparing")),
    submitted: pursuit.submitted_at
      ? corta(pursuit.submitted_at)
      : plazo && faltaPresentar(pursuit.status)
        ? `${plazo.banda === "pasado" ? "Acabó" : "Hasta"} el ${corta(pursuit.tender_deadline)}`
        : null,
    cerrada: cerrada ? corta(pursuit.closed_at) : adjudicacionDe(pursuit),
  };

  return FASES.map(({ key, titulo }, i) => ({
    key,
    titulo: key !== "cerrada" ? titulo : cerrada ? statusLabel(pursuit.status) : "Resultado",
    detalle: detalle[key],
    hecha: i < actual && pasoPor(pursuit, key),
    actual: i === actual,
  }));
}

/** Una retirada se queda donde estaba: las fases que no pisó no están hechas. */
function pasoPor(pursuit: Pursuit, fase: FaseKey): boolean {
  if (pursuit.status !== "withdrawn" || fase === "identified") return true;
  if (fase === "submitted") return pursuit.submitted_at != null;
  return entradaEn(pursuit, fase) != null || (fase !== "preparing" && pursuit.decision !== "pending");
}

/** Dónde cruza el dique del Go/No-Go: al acabar la fase de decidir. */
export const DIQUE_FICHA = 706;
/** Hasta dónde llega el agua en cada fase; ganada o perdida, el río acaba en el mar. */
const FRENTE = { identified: 200, qualifying: 430, go_no_go: DIQUE_FICHA, preparing: 905, submitted: 1140 };
/** Más allá del borde del lienzo: el río entero lleva agua. */
export const SIN_FRENTE = LIENZO.ancho + 24;

/** Hasta dónde llega el agua: en una retirada, hasta la última fase que pisó. */
export function frenteDe(pursuit: Pursuit): number {
  const { status } = pursuit;
  if (status === "won" || status === "lost") return SIN_FRENTE;
  if (status !== "withdrawn") return FRENTE[status];
  const ultima = FASES.findLast(({ key }) => key !== "cerrada" && pasoPor(pursuit, key))?.key;
  return ultima && ultima !== "cerrada" ? FRENTE[ultima] : FRENTE.identified;
}

/** Dónde flota la boya: siempre sobre el rótulo de su fase; en una retirada, ya en seco. */
export function boyaDe(status: Pursuit["status"]): number {
  if (esTerminal(status)) return 1262;
  if (status === "go_no_go") return 632;
  return 133 + 230 * FASES.findIndex(({ key }) => key === status);
}
