"use client";

import { EllipsisVertical } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/** Editar y dejar de seguir, recogidos: en cada ficha pesaban más que sus cifras. */
export function CuentaMenu({
  nombre,
  onEditar,
  onDejar,
  pendiente,
}: {
  nombre: string;
  onEditar: () => void;
  onDejar: () => void;
  pendiente: boolean;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={`Acciones de ${nombre}`}
        className={buttonVariants({
          variant: "ghost",
          size: "icon-sm",
          className: "diana-tactil text-muted-foreground -mt-1 -mr-2 flex-none",
        })}
      >
        <EllipsisVertical aria-hidden="true" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={onEditar}>Editar</DropdownMenuItem>
        <DropdownMenuItem onSelect={onDejar} disabled={pendiente}>
          Dejar de seguir
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
