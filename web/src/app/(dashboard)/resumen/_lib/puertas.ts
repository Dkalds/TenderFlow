import { faltaPerfil } from "@/components/aviso-sin-perfil";
import { esTerminal, type PipelineAgenda, type PursuitMetrics } from "@/hooks/use-pursuits";
import type { ScoringSignals } from "@/hooks/use-radar";
import type { ScoredOpportunity } from "@/lib/api-types";
import { formatCompactCurrency, formatNumber } from "@/lib/utils";
import { ponderadoDe } from "../../oportunidades/_lib/en-juego";

export interface Puerta {
  destino: string;
  href: string;
  /** Sin cifra, el texto lo dice entero: un cero en grande pesa como una urgencia. */
  numero: string | null;
  texto: string;
}

const palabra = (n: number, uno: string, varios: string) => (n === 1 ? uno : varios);

/** Una API anterior a los contadores manda solo los `kpis`. */
export const accionesDeHoy = ({ contadores, kpis }: PipelineAgenda) => contadores?.accion_vencida ?? kpis.acciones_hoy;

/** Lo primero que no está a cero, en el orden en que se atiende: lo parado a la espera de una decisión va delante. */
export function puertaAgenda(agenda: PipelineAgenda): Puerta {
  const { contadores, kpis } = agenda;
  // Los `kpis` de una API anterior cuentan de más lo ya vencido.
  const goNoGo = contadores?.go_no_go ?? kpis.go_no_go_pendientes;
  const acciones = accionesDeHoy(agenda);
  const plazos = contadores?.plazo_semana ?? kpis.vence_semana;
  const sinPaso = contadores?.sin_paso ?? kpis.sin_proxima_accion;
  const porCerrar = contadores?.plazo_pasado ?? 0;
  const pendientes = [
    { filtro: "go_no_go", n: goNoGo, texto: palabra(goNoGo, "decisión Go/No-Go", "decisiones Go/No-Go") },
    {
      filtro: "accion_vencida",
      n: acciones,
      texto: palabra(acciones, "acción de hoy o vencida", "acciones de hoy o vencidas"),
    },
    {
      filtro: "plazo_semana",
      n: plazos,
      texto: `${palabra(plazos, "oferta", "ofertas")} por presentar en 7 días`,
    },
    {
      filtro: "sin_paso",
      n: sinPaso,
      texto: `${palabra(sinPaso, "oportunidad", "oportunidades")} sin próxima acción`,
    },
    {
      filtro: "plazo_pasado",
      n: porCerrar,
      texto: `${palabra(porCerrar, "oportunidad", "oportunidades")} por cerrar`,
    },
  ].filter(({ n }) => n > 0);
  const [primero, segundo] = pendientes;
  // No «Nada pendiente»: los avisos por triar no están en ningún contador.
  if (!primero) return { destino: "Agenda", href: "/mi-pipeline", numero: null, texto: "Nada urgente" };
  return {
    destino: "Agenda",
    href: `/mi-pipeline?filtro=${primero.filtro}`,
    numero: formatNumber(primero.n),
    texto: segundo ? `${primero.texto} y ${formatNumber(segundo.n)} ${segundo.texto}` : primero.texto,
  };
}

/**
 * Lo que el Radar puntúa como caliente y aún no sigues, como cuenta su bandeja.
 * Llega recortado a las mejores: si todas lo son, puede haber más.
 */
export function puertaRadar(
  { items, total, signals }: { items: readonly ScoredOpportunity[]; total: number; signals?: ScoringSignals | null },
  seguidas: ReadonlySet<string>,
): Puerta {
  const calientes = items.filter((item) => item.band === "Caliente");
  const hayMas = calientes.length === items.length && total > items.length;
  const n = calientes.filter((item) => !seguidas.has(item.id_externo)).length;
  const sinNinguna = faltaPerfil(signals) ? "Falta tu perfil para saber cuáles encajan" : "Nada caliente por revisar";
  return {
    destino: "Radar",
    href: "/radar",
    numero: n > 0 ? `${formatNumber(n)}${hayMas ? "+" : ""}` : null,
    texto: n > 0 ? palabra(n, "caliente por revisar", "calientes por revisar") : sinNinguna,
  };
}

export function puertaOportunidades(metricas: PursuitMetrics): Puerta {
  const abiertas = (metricas.oportunidades_por_estado ?? [])
    .filter(({ estado }) => !esTerminal(estado))
    .reduce((suma, { n }) => suma + n, 0);
  const { importe, fuera } = ponderadoDe(metricas);
  return {
    destino: "Oportunidades",
    href: "/oportunidades",
    numero: abiertas > 0 ? formatNumber(abiertas) : null,
    texto:
      abiertas === 0
        ? "Ninguna abierta"
        : // Si ninguna declara importe la API suma cero, y «0 €» sería falso.
          !importe
          ? palabra(abiertas, "oportunidad abierta", "oportunidades abiertas")
          : `${palabra(abiertas, "oportunidad", "oportunidades")}, ${formatCompactCurrency(importe)} ponderados${fuera ? `, ${fuera}` : ""}`,
  };
}

export function puertaLicitaciones(enPlazo: number, nuevas: number | undefined, hoy: string): Puerta {
  return {
    destino: "Licitaciones",
    href: `/detalle?solo_abiertas=true&cierre_desde=${hoy}`,
    numero: enPlazo > 0 ? formatNumber(enPlazo) : null,
    texto:
      enPlazo === 0
        ? "Ninguna en plazo"
        : nuevas
          ? `en plazo, ${formatNumber(nuevas)} ${palabra(nuevas, "nueva", "nuevas")} desde tu última visita`
          : palabra(enPlazo, "licitación en plazo", "licitaciones en plazo"),
  };
}
