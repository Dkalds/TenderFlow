/** De la ficha de una pregunta a una alerta: lo que cabe en la regla y lo que no. */

import { chipsDeFicha, type Campo, type Ficha } from "./ficha";

export interface AlertaDeFicha {
  href: string;
  /** Lo que la alerta no hará, para decirlo antes de pulsar. */
  aviso: string | null;
}

/** El formulario de una regla guarda un solo valor por dimensión. */
const unico = (...valores: readonly string[]) => (valores.length === 1 ? valores[0] : undefined);
const numero = (n: number | null | undefined) => (n == null ? undefined : String(n));

/**
 * Con el `?prefill=` de «Nueva regla», como `alertaDeBusqueda`: la vista previa de cuánto
 * avisaría se ve antes de guardar nada. `null` si ningún filtro cabe en una regla.
 */
export function alertaDeFicha(f: Ficha, nombreProcedimiento: (codigo: string) => string): AlertaDeFicha | null {
  const criterios: Partial<Record<Campo, Record<string, string | undefined>>> = {
    tecnologias: { tecnologia: unico(...(f.tecnologias ?? [])) },
    texto: { q: unico(...(f.texto ?? [])) },
    cpv: { cpv: unico(...(f.cpv ?? [])) },
    organos: { organo: unico(...(f.organos ?? [])) },
    // Comunidad y provincia son alternativas: dos lugares no caben, aunque sean uno de cada.
    ccaa: unico(...(f.ccaa ?? []), ...(f.provincia ?? [])) ? { ccaa: f.ccaa?.[0], provincia: f.provincia?.[0] } : {},
    procedimiento: { procedimiento: unico(...(f.procedimiento ?? [])) },
    presupuesto_min: { importe_min: numero(f.presupuesto_min), importe_max: numero(f.presupuesto_max) },
    // Cero días de margen es, para la regla, que admita ofertas.
    situacion: { plazo_min_dias: f.situacion === "admite_ofertas" ? "0" : undefined },
    cierra_desde: { cierre_desde: f.cierra_desde ?? undefined, cierre_hasta: f.cierra_hasta ?? undefined },
  };
  const prefill: Record<string, string> = {};
  const fuera: string[] = [];
  for (const { texto, campos } of chipsDeFicha(f, nombreProcedimiento)) {
    // Una alerta solo mira lo que se publique desde que existe.
    if (campos[0] === "publicada_desde") continue;
    const escritos = Object.entries(criterios[campos[0]] ?? {}).filter((c): c is [string, string] => Boolean(c[1]));
    if (escritos.length > 0) Object.assign(prefill, Object.fromEntries(escritos));
    else fuera.push(`«${texto}»`);
  }
  if (Object.keys(prefill).length === 0) return null;
  const avisos = [
    fuera.length > 0 && `Una alerta avisa de licitaciones nuevas y no guarda ${fuera.join(", ")}.`,
    prefill.organo && "Del organismo avisa por su nombre, no de los que dependen de él.",
    prefill.cpv && "Del CPV mira solo el principal de cada contrato.",
  ].filter(Boolean);
  return {
    href: `/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(prefill))}`,
    aviso: avisos.join(" ") || null,
  };
}
