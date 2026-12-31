import { Skeleton } from "@/components/ui/skeleton";
import { SPACE_VIEWS } from "@/lib/space-views";
import { cn } from "@/lib/utils";

/** La primera fila de la cabecera de un espacio y el relleno de su cuerpo: las mismas cotas en el shell y en su esqueleto. */
export const CABECERA_ESPACIO =
  "flex flex-wrap items-center gap-x-4 gap-y-2 px-4 pt-3 md:px-6 md:pt-4 [@media(max-height:42rem)]:pt-2";
export const CUERPO_ESPACIO = "px-4 pt-4 pb-8 md:px-6 md:pt-5";
/** Con los tokens del tema oscuro en los dos temas, como la banda de pino de la portada. */
export const CABECERA_DE_PINO = "dark bg-rail text-foreground [--ring:var(--sol)]";

/**
 * Esqueleto de ruta de un espacio: la cabecera de `SpaceShell` y su cuerpo, con
 * las mismas cotas.
 *
 * Lo pinta el `loading.tsx` de la ruta mientras llega su RSC, y el relevo con
 * la página tiene que ser invisible: la cabecera mide lo mismo, el cuerpo lleva
 * el mismo relleno y, con pestañas o con `bleed`, el mismo borde duro. Hay una
 * pestaña por vista de `SPACE_VIEWS`, la tabla de la que sale el conmutador:
 * el esqueleto no promete ni una pestaña de más ni una de menos. Si la pantalla
 * pasa las suyas al shell (`pestanas`), aquí va cuántas son.
 *
 * Sin `"use client"` a propósito: lo usan `loading.tsx` de servidor, que así no
 * cargan JavaScript para pintarlo, y de cliente.
 */
export function SpaceShellEsqueleto({
  spaceKey,
  pestanas = SPACE_VIEWS[spaceKey]?.length ?? 0,
  bleed,
  pino = false,
  children,
}: {
  spaceKey: string;
  pestanas?: number;
  bleed?: boolean;
  /** La cabecera de pino de `SpaceShell`. */
  pino?: boolean;
  children: React.ReactNode;
}) {
  const conPestanas = pestanas > 1;
  return (
    <div data-slot="space-shell-esqueleto" className="flex h-full min-h-0 flex-col">
      <div className={cn("flex-none", (bleed || conPestanas) && "border-divider border-b", pino && CABECERA_DE_PINO)}>
        <div className={cn(CABECERA_ESPACIO, conPestanas ? "pb-2" : "pb-3")}>
          {/* El alto lo ponen las líneas de texto que va a haber (título y, desde
              `md`, descripción), con la barra gris centrada en cada una. */}
          <div className="min-w-0 flex-1 basis-48">
            <div className="font-display text-tf-title md:text-tf-display [@media(max-height:42rem)]:text-tf-title flex h-[1lh] items-center">
              <Skeleton className="h-[0.8em] w-40 rounded-sm" />
            </div>
            <div className="text-tf-body hidden h-[1lh] items-center md:flex [@media(max-height:42rem)]:hidden">
              <Skeleton className="h-3 w-72 rounded-sm" />
            </div>
          </div>
        </div>
        {conPestanas && (
          <div className="flex h-9 items-center gap-1 overflow-hidden px-1 md:px-3">
            {Array.from({ length: pestanas }, (_, i) => (
              <span key={i} data-slot="pestana-esqueleto" className="flex-none px-3">
                <Skeleton className="h-3 w-16 rounded-sm" />
              </span>
            ))}
          </div>
        )}
      </div>
      <div className={cn("min-h-0 flex-1 overflow-hidden", !bleed && CUERPO_ESPACIO)}>{children}</div>
    </div>
  );
}

/**
 * Lo que pinta una vista de espacio mientras llega su chunk: el `loading` de
 * `next/dynamic` en las páginas de Mercado y Oportunidades. El `loading.tsx` de
 * ruta pinta el mismo, así que la vista aparece donde estaba su esqueleto.
 */
export function VistaEsqueleto() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-24 w-full rounded-xl" />
      <Skeleton className="h-[320px] w-full rounded-xl" />
    </div>
  );
}
