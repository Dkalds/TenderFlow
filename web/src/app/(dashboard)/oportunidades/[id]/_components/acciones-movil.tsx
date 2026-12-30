"use client";

import type * as React from "react";
import Link from "next/link";
import { Ellipsis } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/**
 * Las cuatro acciones de la cabecera bajo `lg`, en un menú: en fila ocupaban dos
 * líneas antes de llegar a la fase. Llega con `next/dynamic` porque trae Radix.
 */
export function AccionesMovil({
  disparador,
  onPresentar,
  onDescargar,
  onPreguntar,
  hrefLicitacion,
}: {
  /** Quien recupera el foco al cerrar la presentación. */
  disparador: React.Ref<HTMLButtonElement>;
  onPresentar: () => void;
  onDescargar: () => void;
  onPreguntar: () => void;
  hrefLicitacion: string;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        ref={disparador}
        aria-label="Más acciones"
        className={buttonVariants({
          variant: "outline",
          size: "icon-sm",
          className: "diana-tactil",
        })}
      >
        <Ellipsis aria-hidden="true" />
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem onSelect={onPresentar}>Presentar al comité</DropdownMenuItem>
        <DropdownMenuItem onSelect={onDescargar}>Descargar PDF</DropdownMenuItem>
        <DropdownMenuItem onSelect={onPreguntar}>Preguntar a la IA</DropdownMenuItem>
        <DropdownMenuItem asChild>
          <Link href={hrefLicitacion}>Ver la licitación</Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
