/**
 * Las respuestas de Dirección › Detalle: cada capa contesta su pregunta en una
 * frase, abierta o cerrada. Las cifras, los mínimos y qué es concluyente vienen
 * del backend (ADR-014); aquí solo se elige cómo se dice cada caso.
 */
import type { Schemas } from "@/lib/api-types";
import { formatNumber } from "@/lib/utils";
import type { Corte } from "./formato";
import { diaYMes, dinero } from "./cumbre";
import { frasePerdidas, motivoCorto, nombreFila, type FilaCorte } from "./hoja";

type Cuadro = Schemas["CuadroDireccion"];

/** `todos`, `ganados`, `perdidos`, `sin_coste` o el código de un motivo de pérdida. */
export type FiltroCierres = string;
export type Cierre = NonNullable<Cuadro["retrospectiva"]>[number];

/** Cómo se llama cada corte en su botón. */
export const NOMBRE_CORTE: Record<Corte["clave"], string> = {
  tecnologia: "Tecnología",
  tramo_importe: "Importe",
  procedimiento: "Procedimiento",
  organo: "Cliente",
};

export function frasePrevisto(cuadro: Cuadro): string {
  const { cumbre } = cuadro;
  if (!cumbre || cumbre.fin_historico_eur == null) return "Aún faltan cierres para contrastarlo.";
  const previsto = dinero(cumbre.fin_previsto_eur);
  const historico = dinero(cumbre.fin_historico_eur);
  if (previsto === historico) return `Sí. Con tu histórico, el año también acaba en ${previsto}.`;
  return `Con tu histórico, el año acaba en ${historico}, no en ${previsto}.`;
}

/** Lo que tira y lo que frena, solo si su margen de error queda entero a un lado de la media. */
export function fraseDonde(corte: Corte | undefined): string {
  if (!corte?.filas?.length) return "Aún faltan cierres para compararlo.";
  const nombre = (posicion: FilaCorte["posicion"]) => {
    const fila = corte.filas?.find((f) => f.posicion === posicion && f.clave !== "sin clasificar");
    return fila ? nombreFila(corte, fila) : null;
  };
  const tira = nombre("por_encima");
  const frena = nombre("por_debajo");
  if (tira && frena) return `${tira} tira de ti y ${frena} te frena.`;
  if (tira) return `${tira} tira de ti.`;
  if (frena) return `${frena} te frena.`;
  return "Aún no hay diferencias claras.";
}

const POR_QUE_TE_RETIRAS: Record<string, (n: string) => string> = {
  sin_capacidad: (n) => `En ${n} faltaba equipo.`,
  sin_rentabilidad: (n) => `En ${n} no salían las cuentas.`,
  sin_socio: (n) => `En ${n} faltaba un socio.`,
  rival_instalado: (n) => `En ${n} había un favorito.`,
  solvencia: (n) => `En ${n} faltaba solvencia.`,
  plazo: (n) => `En ${n} no daba tiempo.`,
  no_encaja: (n) => `${n} no encajaban.`,
};

/** Las retiradas primero, si un motivo manda: son las que decide el equipo, y lo demás ya se dice en Resultado. */
export function frasePorQueNoSalen(cuadro: Cuadro): string {
  const [retirada] = [...(cuadro.retiradas_por_motivo ?? [])].sort((a, b) => b.n - a.n);
  const porque = retirada && POR_QUE_TE_RETIRAS[retirada.motivo];
  if (porque && retirada.pct >= 0.4) {
    return `Te retiraste de ${formatNumber(cuadro.retiradas)}. ${porque(formatNumber(retirada.n))}`;
  }
  const perdidas = frasePerdidas(cuadro.perdidas_por_motivo ?? []);
  if (perdidas) return `${perdidas}.`;
  const perdiste = cuadro.perdidas === 1 ? "una" : formatNumber(cuadro.perdidas);
  const teRetiraste = cuadro.retiradas === 1 ? "una" : formatNumber(cuadro.retiradas);
  if (cuadro.perdidas > 0 && cuadro.retiradas > 0) {
    return `Has perdido ${perdiste} y te has retirado de ${teRetiraste}.`;
  }
  if (cuadro.perdidas > 0) return `Has perdido ${perdiste}.`;
  if (cuadro.retiradas > 0) return `Te has retirado de ${teRetiraste}.`;
  return "No has perdido ninguna ni te has retirado.";
}

export function fraseRadar(cuadro: Cuadro): string {
  const bandas = cuadro.radar_quality?.bandas ?? [];
  if (cuadro.radar_ordena_bien != null) {
    return cuadro.radar_ordena_bien ? "Sí. Lo que pone arriba se gana más." : "No. Algo que pone abajo se gana más.";
  }
  return bandas.filter((banda) => banda.suficiente).length >= 2
    ? "Aún no se sabe: la diferencia puede ser azar."
    : "Aún no se sabe: faltan cierres.";
}

export function fraseCoste(cuadro: Cuadro): string {
  const { parte_sin_ganar: parte, total_eur: total } = cuadro.gasto_preventa ?? {};
  if (parte == null) return total ? "Aún hay pocos costes apuntados para saberlo." : "Aún no hay costes apuntados.";
  const deDiez = Math.round(parte * 10);
  if (deDiez === 0) return "Casi todo se va en ofertas que ganas.";
  if (deDiez === 10) return "Casi todo se va en ofertas que no salen.";
  return `${deDiez} de cada 10 euros se ${deDiez === 1 ? "va" : "van"} en ofertas que no salen.`;
}

const cuantos = (n: number, uno: string, varios: string) => `${formatNumber(n)} ${n === 1 ? uno : varios}`;

export function fraseCierres(cuadro: Cuadro, filtro: FiltroCierres): string {
  const ganados = cuantos(cuadro.ganadas, "ganado", "ganados");
  const perdidos = cuantos(cuadro.perdidas, "perdido", "perdidos");
  if (filtro === "ganados") return `${ganados}.`;
  if (filtro === "perdidos") return `${perdidos}.`;
  if (filtro === "sin_coste") {
    return `${cuantos(cuadro.gasto_preventa?.sin_coste ?? 0, "cierre", "cierres")} sin coste apuntado.`;
  }
  // Con pocas pérdidas no hay reparto por motivo, y las que no lo tienen se cuentan igual.
  if (filtro === "sin_codificar")
    return `${cuantos(cuadro.perdidas_sin_motivo, "perdido", "perdidos")} sin motivo apuntado.`;
  if (filtro !== "todos") {
    const n = cuadro.perdidas_por_motivo?.find((motivo) => motivo.motivo === filtro)?.n ?? 0;
    return `${cuantos(n, "perdido", "perdidos")} por ${motivoCorto(filtro).toLowerCase()}.`;
  }
  if (cuadro.cierres === 0) return "Todavía no se ha cerrado ninguna.";
  return `${cuantos(cuadro.cierres, "cierre", "cierres")}: ${ganados} y ${perdidos}.`;
}

export function pasaFiltro(cierre: Cierre, filtro: FiltroCierres): boolean {
  switch (filtro) {
    case "todos":
      return true;
    case "ganados":
      return cierre.ganada;
    case "perdidos":
      return !cierre.ganada;
    case "sin_coste":
      return cierre.preventa_eur == null;
    default:
      return !cierre.ganada && (cierre.motivo ?? "sin_codificar") === filtro;
  }
}

export function comoAcabo(cierre: Cierre): string {
  if (cierre.ganada) return "Ganada";
  return `Perdida, ${cierre.motivo ? motivoCorto(cierre.motivo).toLowerCase() : "falta el motivo"}`;
}

/** «8 oct», con el año si no es el de ahora. */
export function fechaDeCierre(iso: string | null | undefined, anioActual: number | undefined): string {
  if (!iso) return "Sin fecha";
  const anio = iso.slice(0, 4);
  return `${diaYMes(iso.slice(0, 10))}${Number(anio) === anioActual ? "" : ` ${anio}`}`;
}
