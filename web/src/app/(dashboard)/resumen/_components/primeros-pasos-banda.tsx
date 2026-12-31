"use client";

import Link from "next/link";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { marcarDescartado } from "@/components/onboarding/descarte";
import {
  etiquetaProgreso,
  progresoParaTelemetria,
  type EstadoPaso,
  type PasoDerivado,
  type Progreso,
} from "@/components/onboarding/pasos";
import { registrarEvento } from "@/lib/analytics";
import { cn } from "@/lib/utils";
import { FRANJA } from "../_lib/marco";
import { CIFRA, Destino, PUERTA } from "./puertas";

/** El estado va en texto, no solo en la figura. */
const ETIQUETA: Record<EstadoPaso, string> = {
  hecho: "hecho",
  pendiente: "pendiente",
  cargando: "comprobando",
  desconocido: "sin comprobar",
};

function Contenido({ paso: { titulo, gana, destino, estado }, orden }: { paso: PasoDerivado; orden: number }) {
  return (
    <>
      <span aria-hidden="true" className={cn(CIFRA, estado !== "pendiente" && "text-rail-muted")}>
        {estado === "hecho" ? <Check className="size-10" strokeWidth={2.5} /> : orden}
      </span>
      <span className="text-tf-body text-rail-muted min-w-0">
        <span className="text-foreground block font-semibold">{titulo}</span>
        {estado === "pendiente" ? (
          <>
            {gana}
            <span className="sr-only">, pendiente</span>
            <Destino>{destino}</Destino>
          </>
        ) : (
          ETIQUETA[estado]
        )}
      </span>
    </>
  );
}

/** Lo que falta por hacer en una cuenta que empieza, con el aspecto de las puertas. */
export function PrimerosPasosBanda({
  pasos,
  progreso,
  onDescartar,
}: {
  pasos: readonly PasoDerivado[];
  progreso: Progreso;
  /** La banda se desmonta con el foco dentro: quien la monta lo recoge. */
  onDescartar: () => void;
}) {
  function ocultar() {
    marcarDescartado();
    // `progreso` separa a quien la rechaza al entrar de quien la deja con casi todo hecho.
    registrarEvento("onboarding_ocultado", { progreso: progresoParaTelemetria(progreso) });
    onDescartar();
  }

  return (
    <section
      aria-labelledby="primeros-pasos"
      className={cn(FRANJA, "border-rail-line border-t @4xl:grid-cols-[minmax(0,1fr)_auto]")}
    >
      <h2 id="primeros-pasos" className="sr-only">
        Primeros pasos
      </h2>
      <ol className="grid @4xl:grid-cols-3 @4xl:items-center @4xl:gap-x-8">
        {pasos.map((paso, i) => (
          <li key={paso.id} className="border-rail-line border-t first:border-t-0 @4xl:border-t-0">
            {paso.estado === "pendiente" ? (
              <Link href={paso.href} className={PUERTA}>
                <Contenido paso={paso} orden={i + 1} />
              </Link>
            ) : (
              <div className={PUERTA}>
                <Contenido paso={paso} orden={i + 1} />
              </div>
            )}
          </li>
        ))}
      </ol>
      <p className="text-tf-body text-rail-muted flex items-center justify-between gap-x-4 @max-4xl:pb-3 @4xl:flex-col @4xl:items-end @4xl:justify-center">
        {etiquetaProgreso(progreso)}
        <Button
          variant="ghost"
          size="sm"
          onClick={ocultar}
          aria-label="Ocultar los primeros pasos"
          className="text-foreground -mr-2.5 underline underline-offset-4"
        >
          Ocultar
        </Button>
      </p>
    </section>
  );
}
