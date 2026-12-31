const base = window.matchMedia;

/**
 * Deja la ventana con ese ancho en px para `useMediaQuery`: responde a
 * `(min-width: Nrem)` y a nada más. Dura hasta la siguiente llamada, así que va en
 * un `beforeEach`; sin llamarla, los tests ven la disposición estrecha.
 */
export function conPantalla(ancho: number): void {
  window.matchMedia = (consulta) => {
    const minimo = /^\(min-width: ([\d.]+)rem\)$/.exec(consulta);
    return { ...base(consulta), matches: minimo != null && Number(minimo[1]) * 16 <= ancho };
  };
}
