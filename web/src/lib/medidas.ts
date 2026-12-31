/**
 * Medidas que salen de un dato (un alto, una posición, una custom property),
 * puestas por CSSOM y no con el atributo `style`.
 *
 * En producción `style-src` va sin `'unsafe-inline'`: un `style` que llegue en el
 * HTML del servidor no se aplica, y React no lo repone al hidratar. Por aquí no hay
 * atributo que perder, y la medida queda puesta antes de que el navegador pinte.
 *
 *     <li ref={medidas({ height: "40%", "--cima": "300px" })} />
 *
 * Las propiedades van con su nombre en CSS y no cambian de un render a otro: una
 * que deje de pasarse se queda como estaba.
 */
export function medidas(valores: Readonly<Record<string, string>>) {
  return (nodo: HTMLElement | SVGElement | null): void => {
    for (const [propiedad, valor] of Object.entries(valores)) nodo?.style.setProperty(propiedad, valor);
  };
}
