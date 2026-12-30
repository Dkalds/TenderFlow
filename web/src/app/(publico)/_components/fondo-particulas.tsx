"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Pause, Play } from "lucide-react";
import type { Red } from "./red-particulas";

/**
 * El fondo en movimiento del marco de la puerta: la red de `red-particulas.ts`
 * en un canvas detrás de la marca y la frase. El formulario está en la otra
 * mitad, así que nada se mueve detrás de un campo.
 *
 * - **Se puede parar** (WCAG 2.2.2): un botón la detiene y la reanuda. Parada
 *   queda el último fotograma, no un fondo vacío.
 * - Con `prefers-reduced-motion` se pinta un solo fotograma y no hay botón: no
 *   hay nada que pausar.
 *
 * Se coloca contra la caja de `MarcoPuerta`, que abre el contexto de
 * apilamiento (`relative isolate`).
 */

const MOVIMIENTO_REDUCIDO = "(prefers-reduced-motion: reduce)";

function suscribirMovimientoReducido(avisar: () => void) {
  const consulta = window.matchMedia(MOVIMIENTO_REDUCIDO);
  consulta.addEventListener("change", avisar);
  return () => consulta.removeEventListener("change", avisar);
}

const leerMovimientoReducido = () => window.matchMedia(MOVIMIENTO_REDUCIDO).matches;

export function FondoParticulas() {
  const lienzo = useRef<HTMLCanvasElement>(null);
  const [red, setRed] = useState<Red | null>(null);
  const [pausado, setPausado] = useState(false);
  // En el servidor se da por reducido: el botón de pausa solo aparece cuando
  // ya se sabe que hay algo moviéndose que pausar.
  const reducido = useSyncExternalStore(suscribirMovimientoReducido, leerMovimientoReducido, () => true);
  const enMarcha = !pausado && !reducido;

  useEffect(() => {
    const elemento = lienzo.current;
    const ctx = elemento?.getContext("2d");
    if (!elemento || !ctx) return;
    let montado = true;
    let creada: Red | undefined;
    // Aparte, para no pesar en el First Load de la puerta. Es adorno: si el
    // trozo no llega, queda el marco pino liso y sin botón.
    import("./red-particulas").then(
      ({ crearRed }) => {
        if (!montado) return;
        // El primer SVG del marco es el del logo.
        creada = crearRed(elemento, ctx, elemento.parentElement?.querySelector("svg") ?? null);
        setRed(creada);
      },
      () => {},
    );
    return () => {
      montado = false;
      creada?.destruir();
      setRed(null);
    };
  }, []);

  // Aparte del efecto que crea la red: pausar y reanudar no la reinician.
  useEffect(() => {
    red?.mover(enMarcha);
  }, [red, enMarcha]);

  const Icono = pausado ? Play : Pause;
  return (
    <>
      {/* La máscara rebaja la red hacia arriba, donde está la frase; en la banda del móvil, entera. */}
      <canvas
        ref={lienzo}
        aria-hidden="true"
        className="text-primary pointer-events-none absolute inset-0 -z-10 h-full w-full max-lg:opacity-40 lg:mask-t-from-45% lg:mask-t-to-115%"
      />
      {red && !reducido && (
        <button
          type="button"
          onClick={() => setPausado((valor) => !valor)}
          aria-label={pausado ? "Reanudar fondo" : "Pausar fondo"}
          className="tf-pressable text-rail-muted hover:bg-rail-hover hover:text-rail-foreground focus-visible:ring-ring absolute top-4 right-4 inline-flex size-11 items-center justify-center rounded-md focus-visible:ring-2 focus-visible:outline-none lg:top-8 lg:right-8"
        >
          <Icono className="size-4" aria-hidden="true" />
        </button>
      )}
    </>
  );
}
