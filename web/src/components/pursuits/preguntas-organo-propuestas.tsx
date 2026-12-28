"use client";

import { Aviso, ROTULO_DATO } from "@/components/console/panel";
import { CitasDuda } from "@/components/pursuits/pregunta-organo";
import { Button } from "@/components/ui/button";
import type { PreguntasOrgano } from "@/hooks/use-preguntas-organo";
import type { EvidenceRef } from "@/lib/api-types";
import { cn, formatDate } from "@/lib/utils";

export type VerPagina = (cita: EvidenceRef, documento: string) => void;

/** Hasta cuándo se puede preguntar, con la frase del pliego; si no se sabe, se dice. */
export function PlazoPreguntas({ datos, onVerPagina }: { datos: PreguntasOrgano; onVerPagina: VerPagina }) {
  const plazo = datos.plazo;
  if (!plazo) {
    return (
      <p className="text-tf-meta text-muted-foreground">
        Plazo para preguntar: sin dato.{" "}
        {datos.revision_fallida
          ? "No se ha podido leer el pliego; compruébalo en el pliego o en el anuncio."
          : datos.estado_ficha === "extraida"
            ? "La ficha del pliego no lo recoge; compruébalo en el pliego o en el anuncio."
            : "Sale de la ficha del pliego, que aún no está extraída."}
      </p>
    );
  }
  const cita = plazo.cita;
  return (
    <Aviso
      role="note"
      tone={datos.plazo_vencido ? "warning" : "info"}
      title={
        plazo.fecha
          ? datos.plazo_vencido
            ? `El plazo para preguntar acabó el ${formatDate(plazo.fecha)}`
            : `Puedes preguntar hasta el ${formatDate(plazo.fecha)}`
          : "El pliego fija el plazo para preguntar sin una fecha concreta"
      }
    >
      <span className="break-words">«{plazo.texto}»</span>
      {plazo.explicacion ? ` ${plazo.explicacion}` : null}
      {cita ? (
        <>
          {" "}
          <button
            type="button"
            className="text-primary rounded-sm underline-offset-4 hover:underline"
            onClick={() => onVerPagina(cita, "Documento del pliego")}
          >
            Ver la página {cita.page_number}
          </button>
        </>
      ) : null}
    </Aviso>
  );
}

/** Las contradicciones detectadas, cada una con sus dos partes y su pregunta. */
export function PropuestasPreguntas({
  datos,
  puedeEscribir,
  guardando,
  onDecidir,
  onVerPagina,
}: {
  datos: PreguntasOrgano;
  puedeEscribir: boolean;
  guardando: boolean;
  onDecidir: (clave: string, descartar: boolean) => void;
  onVerPagina: VerPagina;
}) {
  const propuestas = datos.propuestas ?? [];
  if (datos.revision_fallida) {
    return (
      <Aviso tone="warning" title="No se ha podido revisar el pliego">
        Puede haber contradicciones que no estás viendo. Las preguntas del equipo siguen aquí.
      </Aviso>
    );
  }
  if (propuestas.length === 0) return null;
  return (
    <section aria-label="Lo que no cuadra en el pliego">
      <h5 className={cn("mb-1.5", ROTULO_DATO)}>Lo que no cuadra en el pliego</h5>
      <ul className="divide-divider divide-y">
        {propuestas.map((propuesta) => (
          <li key={propuesta.clave} className="space-y-2 py-3 first:pt-0 last:pb-0">
            <p className="text-tf-body font-medium">{propuesta.titulo}</p>
            <CitasDuda citas={propuesta.citas} onVerPagina={onVerPagina} />
            <p className="text-tf-body max-w-[75ch] break-words">
              <span className="text-muted-foreground">Pregunta propuesta: </span>
              {propuesta.texto}
            </p>
            {puedeEscribir ? (
              <div className="flex flex-wrap gap-1.5">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={guardando}
                  aria-label={`Añadir a las preguntas: ${propuesta.titulo}`}
                  onClick={() => onDecidir(propuesta.clave, false)}
                >
                  Añadir a las preguntas
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  disabled={guardando}
                  aria-label={`Descartar: ${propuesta.titulo}`}
                  onClick={() => onDecidir(propuesta.clave, true)}
                >
                  Descartar
                </Button>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
