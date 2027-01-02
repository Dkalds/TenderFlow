"use client";

/**
 * Lo que se hace con un expediente encontrado, igual en las dos listas del
 * Investigador: seguirlo, llevarlo al equipo o preguntarle al asistente por él.
 */

import { useId } from "react";
import Link from "next/link";
import { SeguirBoton } from "@/components/seguir-boton";
import { Button, buttonVariants } from "@/components/ui/button";
import { useAbrirOportunidad } from "@/hooks/use-abrir-oportunidad";
import { useRolActivo } from "@/hooks/use-organization";
import { useLicitacionesConPursuit } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";

const MOTIVO_SIN_HUECO = "El asistente lee como mucho tres expedientes a la vez";

const TALLA = "h-11 px-3 md:h-9";

/** «Seguir» con la piel de las demás acciones de la tarjeta. */
const CLASES_SEGUIR = {
  base: cn(buttonVariants({ variant: "outline", size: "sm" }), TALLA),
  activo: "text-primary",
  inactivo: "",
};

/** Lo que se hace con lo encontrado: llevarlo al equipo, o ir a la oportunidad que ya tiene. */
function OportunidadAccion({ licitacionId }: { licitacionId: string }) {
  // Una sola consulta para toda la lista: la clave es la misma en cada tarjeta.
  const { data: conOportunidad } = useLicitacionesConPursuit();
  const { abrir, abriendo } = useAbrirOportunidad(licitacionId);
  const soloLee = useRolActivo() === "viewer";
  const existente = conOportunidad?.get(licitacionId);

  if (existente != null) {
    return (
      <Button asChild variant="outline" size="sm" className={TALLA}>
        <Link href={`/oportunidades/${existente}`}>Ver oportunidad</Link>
      </Button>
    );
  }
  if (soloLee) return null;
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className={TALLA}
      onClick={() => void abrir()}
      disabled={abriendo}
      aria-busy={abriendo}
    >
      {abriendo ? "Abriendo…" : "Abrir oportunidad"}
    </Button>
  );
}

export function AccionesExpediente({
  idExterno,
  marcado,
  sinHueco,
  onAlternar,
}: {
  idExterno: string;
  /** Marcado para preguntarle al asistente por él. */
  marcado: boolean;
  /** Ya hay tres marcados y este no es uno de ellos. */
  sinHueco: boolean;
  onAlternar: () => void;
}) {
  const idMotivo = useId();
  return (
    <>
      {/* El mismo control de la ficha y del Radar (ADR-031 §C). */}
      <SeguirBoton targetType="licitacion" targetId={idExterno} nombreAccesible="visible" clases={CLASES_SEGUIR} />
      <OportunidadAccion licitacionId={idExterno} />
      {/* Sin hueco no se deshabilita con `disabled`: un botón deshabilitado
          no recibe foco, y con teclado o lector de pantalla no se llegaba
          al porqué. `aria-disabled` lo deja enfocable y el motivo va
          asociado como descripción. */}
      <Button
        type="button"
        variant={marcado ? "tinted" : "outline"}
        size="sm"
        aria-pressed={marcado}
        aria-disabled={sinHueco || undefined}
        aria-describedby={sinHueco ? idMotivo : undefined}
        title={sinHueco ? MOTIVO_SIN_HUECO : undefined}
        className={cn(TALLA, sinHueco && "cursor-not-allowed opacity-50")}
        onClick={() => {
          if (!sinHueco) onAlternar();
        }}
      >
        {marcado ? "Quitar del asistente" : "Preguntar por este"}
      </Button>
      {sinHueco && (
        <span id={idMotivo} className="sr-only">
          {MOTIVO_SIN_HUECO}
        </span>
      )}
    </>
  );
}
