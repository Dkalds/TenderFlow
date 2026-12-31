/**
 * Cómo se lee el veredicto de un requisito contrastado con la capacidad declarada.
 *
 * Todo viene resuelto de la API: el veredicto, el motivo, la cita del pliego y el
 * dato de la organización que se usó (`services/go_no_go.py`). Aquí no se compara
 * nada; solo hay una regla propia, y es defensiva: **un `cumple` sin cita no se
 * presenta como cumplido**. El backend garantiza que no lo emite; si un día
 * llegara, se degrada a «desconocido» diciendo por qué.
 *
 * La excepción es la misma que admite el backend: un requisito con
 * `fuente: "placsp"` o `"pscp"` sale de la publicación oficial, no del pliego, y su
 * respaldo es esa publicación. No lleva cita y no se degrada.
 */
import type { ChecklistItem, ChecklistVeredicto } from "@/hooks/use-pursuit-checklist";

const SIN_CITA =
  "Llegó marcado como cumplido pero sin ninguna cita del pliego que lo respalde, " +
  "así que no se presenta como cumplido.";

/** Donde se completa la capacidad: su panel en la pestaña «Organización» de `/equipo`. */
export const COMPLETAR_CAPACIDAD = "/equipo?tab=organizacion#capacidad";

/** La plataforma de la publicación oficial de la que sale, o `null` si sale del pliego. */
export function plataformaDe(fuente: ChecklistItem["fuente"]): string | null {
  return fuente === "placsp" || fuente === "pscp" ? fuente.toUpperCase() : null;
}

/** El veredicto que se puede defender con lo que trae el propio ítem. */
export function veredictoDeItem(item: ChecklistItem): ChecklistVeredicto {
  const sinRespaldo = plataformaDe(item.fuente) == null && (item.evidencia ?? []).length === 0;
  if (item.veredicto === "cumple" && sinRespaldo) return "desconocido";
  return item.veredicto;
}

/** Por qué ese veredicto: el motivo de la API o, si se degradó, que le falta la cita. */
export function motivoDeItem(item: ChecklistItem): string {
  return veredictoDeItem(item) !== item.veredicto ? SIN_CITA : item.motivo;
}

/**
 * Sin dato de la organización, o con uno a medias, no se puede contrastar: lo que
 * falta está de nuestro lado de la mesa, y el sitio de rellenarlo es el perfil de
 * capacidad.
 */
export function faltaDatoPropio(item: ChecklistItem): boolean {
  return veredictoDeItem(item) === "desconocido" && (!item.dato_organizacion || item.falta_declarar);
}
