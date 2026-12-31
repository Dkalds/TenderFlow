/**
 * Las dos caras de Licitaciones (`/detalle`): lo que está en plazo, que es la de
 * entrada, y el histórico entero, que se pide paginado al servidor.
 *
 * Módulo suelto y sin React porque lo leen tres sitios que tienen que coincidir: el
 * prefetch en servidor, la pantalla y el marco, que solo pinta la barra de ámbito en
 * el histórico.
 */
import { estaCerrada } from "@/lib/estados";
import { diaISO } from "@/lib/utils";

const PARAMETRO_HISTORICO = "historico";

const yaPaso = (dia: string | null | undefined): boolean =>
  dia != null && /^\d{4}-\d{2}-\d{2}$/.test(dia) && dia < diaISO();

/**
 * ¿La URL pide el histórico? Lo dice ella (`historico=1`) o se deduce: un estado
 * cerrado o un cierre que ya pasó no existen entre lo que está en plazo, y la
 * pantalla saldría vacía.
 */
export function pideHistorico(leer: (param: string) => string | null | undefined): boolean {
  return (
    leer(PARAMETRO_HISTORICO) === "1" ||
    (leer("estado") ?? "").split(",").some(estaCerrada) ||
    yaPaso(leer("cierre_hasta"))
  );
}

/** Los mismos filtros sobre todo lo publicado, cerradas incluidas. */
export const hrefHistorico = (comunes: Readonly<Record<string, string>>): string =>
  `/detalle?${new URLSearchParams({ ...comunes, [PARAMETRO_HISTORICO]: "1" })}`;

/** Los mismos filtros sobre lo que está en plazo: sin lo que solo existe en el histórico. */
export function hrefEnPlazo(comunes: Readonly<Record<string, string>>): string {
  const { estado, cierre_hasta: hasta, ...resto } = comunes;
  const estados = (estado ?? "").split(",").filter((codigo) => codigo && !estaCerrada(codigo));
  const query = new URLSearchParams({
    ...resto,
    ...(estados.length && { estado: estados.join(",") }),
    ...(hasta && !yaPaso(hasta) && { cierre_hasta: hasta }),
  }).toString();
  return query ? `/detalle?${query}` : "/detalle";
}
