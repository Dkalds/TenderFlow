/*
 * Las clases de una cabecera que va sobre el marco (`marco` en `SpaceShell`).
 * Aparte de `space-shell-esqueleto.tsx` y de `console/pestanas.ts`: los cargan
 * casi todas las pantallas y un módulo entra entero en el bundle.
 */
import { cn } from "@/lib/utils";

/**
 * El marco (`--rail`) usado dentro de una pantalla. Lleva los tokens del tema
 * oscuro en los dos temas, así que los botones y textos de dentro no necesitan
 * variantes; el foco va en `sol`, como en el rail.
 */
export const MARCO = "dark bg-rail text-foreground [--ring:var(--sol)]";
/** La cabecera sobre el marco: título, pestañas y acciones en una fila (dos en móvil). */
export const CABECERA_MARCO = "flex flex-wrap items-center gap-x-4 gap-y-2 px-4 pt-3 pb-2 md:min-h-14 md:px-6 md:pt-2";
export const PESTANAS_MARCO = "bg-rail-hover flex gap-0.5 rounded-xl p-1 max-md:order-last max-md:w-full";

/** `claseVista` cuando la cabecera va sobre el marco: un grupo cerrado, con la activa en claro. */
export function claseVistaMarco(on: boolean): string {
  return cn(
    "text-tf-body inline-flex h-10 flex-none cursor-pointer items-center justify-center gap-1.5 rounded-md px-3 whitespace-nowrap transition-colors max-md:flex-auto max-md:px-2 md:h-8",
    on
      ? "bg-rail-foreground text-rail font-semibold"
      : "text-rail-foreground hover:bg-rail-hover font-medium [&>span]:text-rail-muted",
  );
}
