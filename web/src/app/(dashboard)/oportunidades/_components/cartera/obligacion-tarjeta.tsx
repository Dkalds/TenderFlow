"use client";

/**
 * Una obligación del contrato: qué exige, de dónde sale y cómo va.
 *
 * El origen va siempre a la vista: lo que leyó la ficha enlaza su cita a la
 * página del pliego, y lo que escribió el equipo lo dice. Una revisión no se
 * edita; «Corregir» registra otra que ocupa su sitio, y la fila lo cuenta.
 */
import * as React from "react";
import { FileText } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { Obligacion, Revision, RevisionNueva } from "@/hooks/use-obligaciones";
import type { EvidenceRef } from "@/lib/api-types";
import { cn, diaISO, formatDate } from "@/lib/utils";
import type { Proxima } from "./obligacion-campos";
import { FormularioProxima, FormularioRevision } from "./obligacion-formularios";
import { euros, TIPO_OBLIGACION } from "./obligacion-texto";

export function CabeceraObligacion({
  obligacion,
  onVerCita,
}: {
  obligacion: Obligacion;
  onVerCita: (cita: EvidenceRef) => void;
}) {
  const cita = obligacion.citas?.[0];
  return (
    <div className="space-y-1">
      <p className="text-tf-micro font-medium text-muted-foreground">
        {TIPO_OBLIGACION[obligacion.tipo]}
        {obligacion.origen === "manual" ? " · Añadida a mano" : null}
      </p>
      <h4 className="text-tf-body font-medium break-words">
        {obligacion.titulo}
        {obligacion.importe_eur != null && (
          <span className="tf-tnum font-normal text-muted-foreground">
            {" "}
            · {euros(obligacion.importe_eur)}
          </span>
        )}
      </h4>
      {obligacion.detalle && (
        <p className="text-tf-meta break-words text-muted-foreground">{obligacion.detalle}</p>
      )}
      {cita ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="-ml-2.5 text-primary"
          aria-label={`Ver en el pliego, página ${cita.page_number}: ${obligacion.titulo}`}
          onClick={() => onVerCita(cita)}
        >
          <FileText aria-hidden="true" />
          Ver en el pliego, página {cita.page_number}
        </Button>
      ) : obligacion.origen === "pliego" ? (
        <p className="text-tf-micro text-muted-foreground">La ficha no guardó la cita.</p>
      ) : null}
    </div>
  );
}

function FilaRevision({
  revision,
  onCorregir,
}: {
  revision: Revision;
  onCorregir: (() => void) | null;
}) {
  const quien = [
    revision.registrada_por,
    revision.corregida ? "corregida" : null,
  ].filter(Boolean);
  return (
    <li className="space-y-0.5 py-2">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="tf-tnum text-tf-meta">{formatDate(revision.fecha)}</span>
        <Badge size="sm" variant={revision.cumple ? "success" : "destructive"}>
          {revision.cumple ? "Cumple" : "No cumple"}
        </Badge>
        {revision.penalizacion_eur != null && (
          <span className="tf-tnum text-tf-meta font-medium">
            Penalización: {euros(revision.penalizacion_eur)}
          </span>
        )}
        {onCorregir && (
          <Button
            type="button"
            size="xs"
            variant="ghost"
            className="ml-auto text-muted-foreground"
            aria-label={`Corregir la revisión del ${formatDate(revision.fecha)}`}
            onClick={onCorregir}
          >
            Corregir
          </Button>
        )}
      </div>
      {revision.nota && <p className="text-tf-meta break-words">{revision.nota}</p>}
      {quien.length > 0 && (
        <p className="text-tf-micro text-muted-foreground">{quien.join(" · ")}</p>
      )}
    </li>
  );
}

/** Lo que se ha abierto dentro de la tarjeta: un formulario como mucho. */
type Abierto = { que: "revisar" | "fechar" } | { que: "corregir"; revision: Revision } | null;

export interface AccionesObligacion {
  onRevisar: (clave: string, revision: RevisionNueva, alGuardar: () => void) => void;
  onFechar: (clave: string, proxima: Proxima, alGuardar: () => void) => void;
  onDescartar: (clave: string) => void;
}

export function ObligacionTarjeta({
  obligacion,
  guardando,
  puedeEscribir,
  acciones,
  onVerCita,
}: {
  obligacion: Obligacion;
  guardando: boolean;
  puedeEscribir: boolean;
  acciones: AccionesObligacion;
  onVerCita: (cita: EvidenceRef) => void;
}) {
  const [abierto, setAbierto] = React.useState<Abierto>(null);
  const cerrar = () => setAbierto(null);
  const revisiones = obligacion.revisiones ?? [];
  const proxima = obligacion.proxima_revision;
  const sinRegistrar = obligacion.revision_sin_registrar === true;
  const toca = sinRegistrar || (proxima != null && proxima <= diaISO());

  return (
    <li className="space-y-3 rounded-xl border border-divider p-3">
      <CabeceraObligacion obligacion={obligacion} onVerCita={onVerCita} />

      <p className={cn("text-tf-meta", toca ? "font-medium text-warning" : "text-muted-foreground")}>
        {sinRegistrar
          ? "Revisión pendiente de registrar: la tarea está hecha y falta decir si se cumple"
          : proxima
            ? `${toca ? "Toca revisarla" : "Próxima revisión"}: ${formatDate(proxima)}`
            : "Sin próxima revisión"}
        {obligacion.responsable_name ? ` · ${obligacion.responsable_name}` : null}
      </p>

      {revisiones.length > 0 && (
        <ul aria-label={`Revisiones de ${obligacion.titulo}`} className="divide-y divide-divider border-y border-divider">
          {revisiones.map((revision) => (
            <FilaRevision
              key={revision.id}
              revision={revision}
              onCorregir={
                puedeEscribir ? () => setAbierto({ que: "corregir", revision }) : null
              }
            />
          ))}
        </ul>
      )}

      {abierto?.que === "fechar" ? (
        <FormularioProxima
          obligacion={obligacion}
          guardando={guardando}
          onGuardar={(datos) => acciones.onFechar(obligacion.clave, datos, cerrar)}
          onCancelar={cerrar}
        />
      ) : abierto ? (
        <FormularioRevision
          // Corregir otra revisión empieza de cero, no con lo escrito en la anterior.
          key={abierto.que === "corregir" ? abierto.revision.id : "nueva"}
          corrige={abierto.que === "corregir" ? abierto.revision : undefined}
          responsable={obligacion.responsable_user_id}
          guardando={guardando}
          onGuardar={(datos) => acciones.onRevisar(obligacion.clave, datos, cerrar)}
          onCancelar={cerrar}
        />
      ) : puedeEscribir ? (
        <div className="flex flex-wrap gap-2">
          <Button type="button" size="sm" variant="outline" onClick={() => setAbierto({ que: "revisar" })}>
            Registrar revisión
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setAbierto({ que: "fechar" })}>
            {proxima ? "Cambiar fecha" : "Poner fecha"}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="text-muted-foreground"
            disabled={guardando}
            onClick={() => acciones.onDescartar(obligacion.clave)}
          >
            Descartar
          </Button>
        </div>
      ) : null}
    </li>
  );
}
