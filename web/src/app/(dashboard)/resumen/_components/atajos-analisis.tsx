"use client";

import { Fragment } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { findConsoleSpace } from "@/lib/console-spaces";
import { findPage } from "@/lib/navigation";
import { useScopedHref } from "@/lib/filters";
import { SPACE_VIEWS } from "@/lib/space-views";

/**
 * Atajos al análisis en profundidad. Los gráficos detallados viven en sus
 * vistas; el Resumen sólo enlaza a ellas para no duplicarlos, y los atajos
 * arrastran el ámbito activo para no perder el contexto al saltar.
 *
 * Eran cuatro tarjetas de 104 px con icono, título y descripción — el mismo
 * peso visual que las tarjetas de «Mercado abierto», que sí traen un dato que
 * caduca. Vuelven a ser lo que son: enlaces, sin icono de página delante (el
 * enlace ya dice su destino, y tres de los cuatro pintaban el mismo glifo del
 * espacio que los absorbe). La descripción pasa a un tooltip, que a diferencia
 * del `title` nativo también se abre con el teclado. El hover solo cambia el
 * color: se ven a diario y nada se desplaza.
 *
 * **Sitio.** Fueron una banda propia al pie de la pantalla, con su rótulo, y
 * cerraban el Resumen con un bloque más del mismo peso que los demás. Ahora
 * van en la cabecera de la zona de mercado (`resumen-view.tsx`): son la salida
 * natural de lo que esa zona resume, y donde está la zona está el ámbito que
 * arrastran.
 *
 * **Destinos.** Apuntaban a las rutas heredadas (`/tendencias`, `/organos`…),
 * que llegan a su vista por un 301. Ahora enlazan directo a `/<espacio>?vista=…`
 * y salen de `SPACE_VIEWS`. Con una query propia en el destino,
 * `useWithFilters` descartaría el ámbito: se fusiona con `useScopedHref`.
 */
const VISTAS = [
  { espacio: "mercado", clave: "tiempo" },
  { espacio: "mercado", clave: "tecnologias" },
  { espacio: "organos", clave: "todos" },
] as const;

const ATAJOS = VISTAS.flatMap(({ espacio, clave }) => {
  const vista = SPACE_VIEWS[espacio]?.find((candidata) => candidata.key === clave);
  if (!vista) return [];
  // Nombre y descripción salen de la ficha de la ruta que la vista absorbió
  // (`lib/navigation.ts`): «Tendencias» se entiende fuera de Mercado, «Tiempo»
  // —el nombre de la pestaña— no. Sin ruta absorbida, son los del espacio.
  const pagina = findPage(vista.from ?? espacio);
  const label = pagina?.label ?? vista.label;
  return [
    {
      clave,
      label,
      nombre: vista.from ? `Ir a ${label}, en ${findConsoleSpace(espacio)?.label}` : `Ir a ${label}`,
      href: `/${espacio}?vista=${clave}`,
      descripcion: pagina?.description,
    },
  ];
});

export function AtajosAnalisis({ className }: { className?: string }) {
  const scopedHref = useScopedHref();

  return (
    <nav
      aria-label="Análisis completo, con tu ámbito aplicado"
      className={cn("flex flex-wrap items-center gap-x-1 gap-y-1", className)}
    >
      <span className="text-tf-meta text-muted-foreground mr-1">Análisis completo:</span>
      {/* Los tres enlaces van juntos: en un teléfono bajan de línea en bloque,
          en vez de dejar el último solo en una tercera. */}
      <span className="flex flex-wrap items-center gap-x-1">
        {ATAJOS.map((atajo) => {
          const enlace = (
            <Link
              href={scopedHref(atajo.href)}
              aria-label={atajo.nombre}
              className="group text-tf-meta hover:bg-primary-hover hover:text-primary active:bg-primary-selected inline-flex h-8 items-center gap-1 rounded-md px-1.5 font-medium transition-colors active:duration-0 md:h-7"
            >
              {atajo.label}
              <ArrowRight
                className="text-muted-foreground group-hover:text-primary h-3 w-3 flex-none transition-colors"
                aria-hidden="true"
              />
            </Link>
          );
          if (!atajo.descripcion) return <Fragment key={atajo.clave}>{enlace}</Fragment>;
          return (
            <Tooltip key={atajo.clave}>
              <TooltipTrigger asChild>{enlace}</TooltipTrigger>
              <TooltipContent className="max-w-xs">{atajo.descripcion}</TooltipContent>
            </Tooltip>
          );
        })}
      </span>
    </nav>
  );
}
