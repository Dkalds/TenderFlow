/** Lo abierto en Equipo va en el fragmento. Sin entrada en el historial: «atrás» sale de la pestaña. */
export function ponerAncla(ancla: string): void {
  const { pathname, search } = window.location;
  window.history.replaceState(null, "", `${pathname}${search}${ancla && `#${ancla}`}`);
}
