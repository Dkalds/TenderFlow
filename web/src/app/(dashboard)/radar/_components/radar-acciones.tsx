"use client";

import { PanelRight, Undo2, X } from "lucide-react";
import Link from "next/link";
import type * as React from "react";
import { SeguirBoton } from "@/components/seguir-boton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { useRolActivo } from "@/hooks/use-organization";
import type { RadarTender } from "@/hooks/use-radar";
import type { ModoInspector } from "../_hooks/use-media-query";
import type { yaDescartada } from "./radar-descarte-motivo";

/**
 * El botón con texto. En móvil ocupa el resto de la línea: es la acción que se
 * busca, y el borde derecho es donde cae el pulgar. En la ficha de tableta
 * (`md`–`lg`) esa línea mide ~600 px: vuelve a su ancho de contenido, agrupado a
 * la derecha con las demás, y conserva los 36 px de alto táctil. En la tabla, el
 * tamaño de la consola.
 *
 * Tinte al 5 % (10 % en hover) y no al 14/24: el botón vive dentro de la fila
 * activa, que ya lleva `bg-primary-selected`, y los dos tintes se suman — el
 * texto quedaba en 4,32:1 (axe, /radar). Con el 6 % eran 4,84 en reposo y 4,58
 * en hover sobre esa fila; al 5 %, algo más.
 */
const PRINCIPAL =
  "tf-pressable border-primary-line bg-primary-hover text-tf-meta text-primary hover:bg-primary-selected lg:text-tf-micro inline-flex h-9 flex-1 items-center justify-center rounded-md border px-2.5 font-semibold whitespace-pre max-sm:px-2 md:flex-none md:px-5 lg:h-6.5 lg:px-2.5";

/**
 * Acciones de una fila: descartar, seguir y una con texto, que depende de dónde
 * esté el inspector.
 *
 * Anclado (desde `xl`), esa es «Ver ficha»: crear la oportunidad ya es el botón
 * sólido del inspector, y repetirla en la fila dejaba dos con el mismo efecto y
 * ninguno para leer. Por debajo es la de la oportunidad —abrirla, o verla si el
 * equipo ya la tiene— y entre `md` y `xl`, donde el inspector es un panel, un
 * icono más lo abre.
 *
 * Tienen columna propia y no se superponen a Importe ni a Plazo: al cambiar de
 * fila nada se mueve. En móvil están siempre visibles: revelarlas al
 * seleccionar es un gesto de hover, y en táctil convertiría descartar en dos
 * toques (uno para que aparezca el botón, otro para pulsarlo). Solo a partir de
 * `lg` vuelven a depender de la fila activa.
 *
 * Al cambiar de fila el bloque aparece sin entrada: J/K es la acción más
 * repetida del Radar, y un fundido en cada pulsación incumple
 * docs/frontend-motion.md («¿Se ve 100+ veces/día? → no animar»).
 */
export function RadarAcciones({
  tender,
  isActive,
  inerte,
  modo,
  fuera,
  onDismiss,
  onFollowed,
  onOpenPursuit,
  onOpenFicha,
}: {
  tender: RadarTender;
  isActive: boolean;
  /** Verdadero solo donde el bloque está oculto (`lg:opacity-0`) y no es activo. */
  inerte: boolean;
  modo: ModoInspector;
  /** Ya descartada: en vez de «Descartar», «Restaurar». */
  fuera: ReturnType<typeof yaDescartada>;
  onDismiss: () => void;
  /** Tras alternar «Seguir», con el estado nuevo (el toast con deshacer). */
  onFollowed: (ahoraSigue: boolean) => void;
  onOpenPursuit: () => void;
  onOpenFicha: () => void;
}) {
  const titulo = tender.titulo ?? tender.id_externo;
  const soloLee = useRolActivo() === "viewer";
  // A quien solo lee le queda leerla: ni la descarta ni la abre para el equipo.
  const paraLeer = modo === "anclado" || (soloLee && tender.pursuit_id == null);
  const verFicha = (event: React.MouseEvent) => {
    event.stopPropagation();
    onOpenFicha();
  };
  return (
    <div
      data-slot="radar-acciones"
      // `lg:opacity-0` esconde el bloque pero lo deja en el orden
      // de tabulación: 23 filas inactivas × 3 botones eran 69
      // paradas invisibles, sin foco visible (WCAG 2.4.7). `inert`
      // los saca del foco y del árbol de accesibilidad, y solo
      // donde están ocultos: en la ficha móvil son visibles y
      // siguen siendo alcanzables.
      inert={inerte}
      className={cn(
        // `relative z-10`: por encima del botón en capa que selecciona la fila
        // (ver `radar-fila.tsx`). Sin esto, la capa se comería los clics de
        // «Seguir» y «Descartar», que es el mismo síntoma que tenía el
        // `nested-interactive` de antes por otro motivo.
        "relative z-10 flex flex-1 items-center justify-end gap-2 max-sm:gap-1.5 lg:gap-1.5",
        !isActive && "lg:pointer-events-none lg:opacity-0",
      )}
    >
      {soloLee ? null : !fuera ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`Descartar ${titulo}`}
              onClick={(event) => {
                event.stopPropagation();
                onDismiss();
              }}
              // 36×36 en móvil. Los 26 px de la consola cumplen el
              // mínimo de WCAG 2.5.8 (24×24) pero se fallan con el
              // pulgar, y aquí el error cuesta una señal descartada.
              className="tf-pressable border-border bg-card text-muted-foreground hover:border-destructive/50 hover:text-destructive grid h-9 w-9 flex-none place-items-center rounded-md border lg:h-6.5 lg:w-6.5"
            >
              <X className="h-4 w-4 lg:h-3 lg:w-3" aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>Descartar · X</TooltipContent>
        </Tooltip>
      ) : fuera.restaurar ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`${fuera.boton}: ${titulo}`}
              onClick={(event) => {
                event.stopPropagation();
                fuera.restaurar?.();
              }}
              className="tf-pressable border-border bg-card text-muted-foreground hover:text-foreground grid h-9 w-9 flex-none place-items-center rounded-md border lg:h-6.5 lg:w-6.5"
            >
              <Undo2 className="h-4 w-4 lg:h-3 lg:w-3" aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>{fuera.boton}</TooltipContent>
        </Tooltip>
      ) : null}
      <Tooltip>
        <TooltipTrigger asChild>
          {/* El control único de ADR-031 §C, con la piel de la fila: los
              36→26 px de objetivo y el contraste que mide axe son de aquí. */}
          <SeguirBoton
            targetType="licitacion"
            targetId={tender.id_externo}
            etiqueta={titulo}
            variante="icono"
            icono="estrella"
            clases={{
              base: "tf-pressable grid h-9 w-9 flex-none place-items-center rounded-md border lg:h-6.5 lg:w-6.5",
              activo: "border-primary-line-strong bg-primary-soft text-primary",
              inactivo: "border-border bg-card text-muted-foreground hover:text-foreground",
              icono: "h-4 w-4 lg:h-3 lg:w-3",
            }}
            onAlternar={onFollowed}
          />
        </TooltipTrigger>
        <TooltipContent>Seguir · S</TooltipContent>
      </Tooltip>
      {modo === "sheet" && !paraLeer && (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`Ver ficha de ${titulo}`}
              onClick={verFicha}
              className="tf-pressable border-border bg-card text-muted-foreground hover:text-foreground grid h-9 w-9 flex-none place-items-center rounded-md border lg:h-6.5 lg:w-6.5"
            >
              <PanelRight className="h-4 w-4 lg:h-3 lg:w-3" aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>Ver ficha</TooltipContent>
        </Tooltip>
      )}
      {/* En móvil la ficha ya la abre tocar la fila. */}
      {paraLeer && modo === "tarjeta" ? null : paraLeer ? (
        <button type="button" aria-label={`Ver ficha de ${titulo}`} onClick={verFicha} className={PRINCIPAL}>
          Ver ficha
        </button>
      ) : tender.pursuit_id != null ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <Link
              href={`/oportunidades/${tender.pursuit_id}`}
              aria-label={`Ver oportunidad de ${titulo}`}
              className={PRINCIPAL}
            >
              {/* En la tabla la columna es estrecha: la fase va junto al título y la pista lo dice entero. */}
              Ver<span className="lg:hidden"> oportunidad</span>
            </Link>
          </TooltipTrigger>
          <TooltipContent>Ver oportunidad</TooltipContent>
        </Tooltip>
      ) : (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`Abrir oportunidad para el equipo: ${titulo}`}
              onClick={(event) => {
                event.stopPropagation();
                onOpenPursuit();
              }}
              className={PRINCIPAL}
            >
              {/* «Abrir» a secas se lee como «ver» y crea una oportunidad para todo el
                  equipo: salvo en la columna estrecha de la tabla, lo dice entero. */}
              Abrir<span className="lg:hidden"> oportunidad</span>
            </button>
          </TooltipTrigger>
          <TooltipContent>Abrir oportunidad para el equipo</TooltipContent>
        </Tooltip>
      )}
    </div>
  );
}
