"use client";

/**
 * El botón «Seguir» por fuera: aspecto y comportamiento, sin saber qué se sigue ni a
 * qué endpoint va. Lo usan `SeguirBoton` (expedientes, empresas, CPV) y
 * `BotonSeguirOrgano`, para que en las dos sea el mismo control (ADR-031 §C).
 *
 * - **Deshabilitado mientras vuela**, para que un doble clic no encole un alta y una
 *   baja cuya carrera decide el orden de llegada.
 * - **El estado se dice con texto o con `aria-pressed`, no sólo con color.**
 * - **No propaga el clic.** Vive dentro de filas que abren algo al pulsarlas; seguir no
 *   puede abrir además la ficha.
 */

import * as React from "react";
import { Bell, BellRing, Check, Eye, EyeOff, Loader2, Plus, Star } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export type IconoSeguir = "campana" | "estrella" | "ojo" | "mas";

/**
 * Atributos de `<button>` que el control acepta de fuera. Existen para que
 * pueda ir dentro de un `TooltipTrigger asChild` (Radix le pasa sus manejadores
 * y su `ref` por props); lo que define el control —tipo, clic, nombre, estado—
 * no se puede pisar.
 */
export type BotonNativo = Omit<
  React.ButtonHTMLAttributes<HTMLButtonElement>,
  "type" | "children" | "className" | "aria-label" | "aria-pressed" | "disabled"
>;

/** Aspecto del control, el mismo en todos los que lo envuelven. */
export interface AspectoSeguir {
  /** `icono` para las tablas, donde no cabe el texto. */
  variante?: "texto" | "icono";
  /**
   * Piel propia de la pantalla. Si se pasa, **sustituye** las clases por
   * defecto (no las mezcla): cada pantalla ya tenía sus tamaños de objetivo y
   * su contraste medidos por axe, y una mezcla parcial los rompería sin avisar.
   */
  clases?: { base: string; activo: string; inactivo: string; icono?: string };
  className?: string;
}

interface ControlSeguirProps extends BotonNativo, AspectoSeguir {
  ref?: React.Ref<HTMLButtonElement>;
  sigue: boolean;
  /** Todavía no se sabe si se sigue: no se puede pulsar. */
  cargando: boolean;
  enVuelo: boolean;
  icono: IconoSeguir;
  texto: string;
  nombreAccesible: string | undefined;
  onAlternar: () => void;
}

function Icono({
  icono,
  sigue,
  enVuelo,
  className,
}: {
  icono: IconoSeguir;
  sigue: boolean;
  enVuelo: boolean;
  className?: string;
}) {
  if (enVuelo) {
    return <Loader2 className={cn("h-3.5 w-3.5 animate-spin", className)} aria-hidden="true" />;
  }
  if (icono === "estrella") {
    return <Star className={cn("h-3.5 w-3.5", sigue && "fill-current", className)} aria-hidden="true" />;
  }
  const [Activo, Reposo] = { ojo: [EyeOff, Eye], campana: [BellRing, Bell], mas: [Check, Plus] }[icono];
  const Componente = sigue ? Activo : Reposo;
  return <Componente className={cn("h-3.5 w-3.5", className)} aria-hidden="true" />;
}

export function ControlSeguir({
  sigue,
  cargando,
  enVuelo,
  icono,
  texto,
  nombreAccesible,
  variante = "texto",
  clases,
  className,
  onAlternar,
  onClick,
  ref,
  ...nativo
}: ControlSeguirProps) {
  const piel = clases
    ? cn(clases.base, sigue ? clases.activo : clases.inactivo)
    : variante === "texto"
      ? buttonVariants({ variant: sigue ? "tinted" : "quiet", size: "sm" })
      : // Sin caja, como los demás iconos de una fila: encendido lo dicen el relleno y el color.
        buttonVariants({
          variant: "ghost",
          size: "icon-sm",
          className: sigue ? "text-primary hover:text-primary" : "text-muted-foreground",
        });

  return (
    <button
      {...nativo}
      ref={ref}
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        // El de fuera primero: es el `TooltipTrigger`, que cierra el tooltip.
        onClick?.(event);
        if (!enVuelo) onAlternar();
      }}
      // `aria-pressed` y no sólo el texto: es un alternador, y un lector de
      // pantalla tiene que poder decir en qué estado está sin leer la etiqueta.
      aria-pressed={sigue}
      // Sin `title`: el repo lo prohíbe porque el tooltip nativo no existe ni
      // con teclado ni en táctil. El `aria-label` de arriba sí llega a todo el
      // mundo, y en la variante de texto la etiqueta ya está a la vista.
      aria-label={nombreAccesible}
      disabled={cargando || enVuelo}
      data-slot="seguir-boton"
      className={cn(piel, className)}
    >
      <Icono icono={icono} sigue={sigue} enVuelo={enVuelo} className={clases?.icono} />
      {variante === "texto" ? texto : null}
    </button>
  );
}
