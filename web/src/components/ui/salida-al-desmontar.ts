/**
 * La salida animada de un overlay que se desmonta abierto.
 *
 * Radix solo anima el cierre si el `Root` sigue montado con `open={false}`, y muchas hojas
 * y diálogos se abren con `{abierta && <Hoja />}`: al cerrar, React se los lleva de golpe.
 * Va como `ref` del velo y del contenido. Cuando React retira el nodo, lo devuelve al
 * documento sin vida (`inert`) y cerrado, y lo quita al acabar su animación. El foco, el
 * scroll y el estado ya se han soltado: solo queda la imagen.
 */
export function salidaAlDesmontar(nodo: HTMLElement | null) {
  if (!nodo) return;
  return () => {
    if (nodo.dataset.state !== "open") return;
    // El scroll se pierde al salir del documento, y se vería saltar arriba.
    const conScroll = [nodo, ...nodo.querySelectorAll("*")]
      .filter((e) => e.scrollTop > 0)
      .map((e) => [e, e.scrollTop] as const);
    // Tras el commit: aquí React todavía no ha quitado el nodo.
    queueMicrotask(() => {
      // Sigue en pantalla: era un cambio de `ref`, no un desmontaje.
      if (nodo.isConnected || !nodo.getAnimations) return;
      // Radix lo ha vuelto a montar (al girar el móvil cambia `modal`): ya está entrando otro.
      if (nodo.id && document.getElementById(nodo.id)) return;
      const raiz = nodo.getRootNode() as HTMLElement;
      raiz.toggleAttribute("inert", true);
      // `globals.css` apaga lo que se anima dentro: al volver al documento empezaría otra vez.
      nodo.dataset.saliendo = "";
      nodo.dataset.state = "closed";
      document.body.append(raiz);
      for (const [e, arriba] of conScroll) e.scrollTop = arriba;
      void Promise.allSettled(nodo.getAnimations().map((a) => a.finished)).then(() => raiz.remove());
    });
  };
}
