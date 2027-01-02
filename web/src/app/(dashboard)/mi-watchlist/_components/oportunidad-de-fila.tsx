"use client";

import Link from "next/link";
import { Button, buttonVariants } from "@/components/ui/button";
import type { Pursuit } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
import type { LicitacionDeFila } from "./fila-licitacion";

/** Mide igual en todas las filas: si no, los importes de la lista no quedan en columna. */
const HUECO = "lg:ml-1 lg:w-34";

/** El final de una fila: ir a su oportunidad o, si se puede, abrirla. */
export function OportunidadDeFila({
  licitacion,
  pursuit,
  sePuedeAbrir,
  abriendo,
  onAbrir,
}: {
  licitacion: LicitacionDeFila;
  pursuit: Pursuit["id"] | undefined;
  sePuedeAbrir: boolean;
  abriendo: boolean;
  onAbrir: (licitacion: LicitacionDeFila) => void;
}) {
  const titulo = licitacion.titulo ?? licitacion.id_externo;
  if (pursuit !== undefined)
    return (
      <Link
        href={`/oportunidades/${pursuit}`}
        aria-label={`En juego: ${titulo}`}
        className={buttonVariants({ variant: "tinted", size: "sm", className: HUECO })}
      >
        En juego
      </Link>
    );
  if (!sePuedeAbrir) return <span aria-hidden="true" className={cn(HUECO, "max-lg:hidden")} />;
  return (
    <Button
      variant="quiet"
      size="sm"
      // Se enciende con su fila: ocho iguales hacían una columna.
      className={cn(
        HUECO,
        "group-focus-within/fila:border-primary-line group-focus-within/fila:text-primary group-hover/fila:border-primary-line group-hover/fila:text-primary",
      )}
      aria-label={`Abrir oportunidad: ${titulo}`}
      disabled={abriendo}
      onClick={() => onAbrir(licitacion)}
    >
      Abrir oportunidad
    </Button>
  );
}
