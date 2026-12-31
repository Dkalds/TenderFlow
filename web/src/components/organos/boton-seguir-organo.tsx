"use client";

import { Check } from "lucide-react";

import { ControlSeguir } from "@/components/control-seguir";
import { buttonVariants } from "@/components/ui/button";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useOrganosSeguidos } from "@/hooks/use-organos";
import { useSeguirOrgano } from "@/hooks/use-seguir-organo";
import { cn } from "@/lib/utils";

const CLASES = {
  // El ancho no cambia entre «Seguir» y «Siguiendo»: la columna no se mueve al pulsar.
  base: "diana-tactil w-26 flex-none",
  activo: buttonVariants({ variant: "tinted", size: "sm" }),
  inactivo: cn(buttonVariants({ variant: "outline", size: "sm" }), "text-primary hover:text-primary"),
};

/** En la ficha es la acción de la pantalla: macizo, y en estrecho ocupa la línea. */
const CLASES_PRINCIPAL = {
  base: "w-32 flex-none max-md:h-11 max-md:w-full",
  activo: buttonVariants({ variant: "tinted" }),
  inactivo: buttonVariants(),
};

/**
 * «Seguir» o «Siguiendo», el mismo botón en la lista, en el reparto y en la ficha.
 *
 * `alcance` dice qué se deja de seguir: en una fila que es un órgano, ese; en Seguidos y
 * en la ficha, que son un cliente, el cliente entero. Quien solo puede leer ve el estado.
 */
export function BotonSeguirOrgano({
  organo,
  organoNorm,
  alcance,
  principal = false,
  className,
}: {
  organo: string;
  organoNorm: string;
  alcance: "organo" | "cliente";
  principal?: boolean;
  className?: string;
}) {
  const puedeEscribir = usePuedeEscribir();
  const seguidos = useOrganosSeguidos();
  const { seguir, dejarOrgano, dejarCliente, enVuelo } = useSeguirOrgano();
  const cuenta = seguidos.data?.get(organoNorm);
  const nombre = cuenta && alcance === "cliente" ? cuenta.nombre : organo;

  if (!puedeEscribir) {
    return cuenta ? (
      <span className="text-tf-meta text-muted-foreground inline-flex items-center gap-1.5">
        <Check aria-hidden="true" className="size-3.5" />
        Siguiendo
      </span>
    ) : null;
  }

  return (
    <ControlSeguir
      sigue={cuenta !== undefined}
      cargando={seguidos.isPending}
      // Un id negativo es un alta que otro botón de la pantalla tiene en vuelo.
      enVuelo={enVuelo || (cuenta !== undefined && cuenta.id < 0)}
      icono="mas"
      texto={cuenta ? "Siguiendo" : "Seguir"}
      nombreAccesible={`${cuenta ? "Siguiendo" : "Seguir"} a ${nombre}`}
      clases={principal ? CLASES_PRINCIPAL : CLASES}
      className={className}
      onAlternar={() => {
        if (!cuenta) seguir(organo, organoNorm);
        else if (alcance === "cliente") dejarCliente(cuenta);
        else dejarOrgano(cuenta, organo, organoNorm);
      }}
    />
  );
}
