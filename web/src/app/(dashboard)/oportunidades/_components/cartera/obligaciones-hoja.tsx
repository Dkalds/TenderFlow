"use client";

/**
 * CU-49 — las obligaciones de un contrato de la cartera.
 *
 * Una hoja y no una sección del inspector: el inspector no baja de `xl`, y una
 * revisión se registra donde se hace, también en el móvil. La abren la fila de
 * la cartera y la agenda (`?vista=cartera&obligaciones=<oportunidad>`).
 *
 * El pliego propone y el equipo decide: nada entra en seguimiento solo. Que no
 * haya propuestas puede ser que el pliego no diga nada o que nadie lo haya
 * leído, y son dos frases distintas.
 */
import * as React from "react";
import { Plus } from "lucide-react";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { PanelError, SectionTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import {
  type Obligacion,
  type ObligacionesContrato,
  useAnadirObligacion,
  useCambiarObligacion,
  useObligaciones,
  useRegistrarRevision,
} from "@/hooks/use-obligaciones";
import { usePuedeEscribir } from "@/hooks/use-organization";
import type { EvidenceRef } from "@/lib/api-types";
import { toast } from "@/lib/toast";
import { ID_ABRIR_OBLIGACIONES } from "./compromisos";
import { FormularioObligacion } from "./obligacion-formularios";
import { type AccionesObligacion, CabeceraObligacion, ObligacionTarjeta } from "./obligacion-tarjeta";
import { euros } from "./obligacion-texto";

/** Por qué no hay propuestas, cuando no las hay. */
function sinPropuestas({ estado_ficha, vigentes, descartadas }: ObligacionesContrato): string {
  if (estado_ficha === "sin_ficha") {
    return "El pliego de este contrato todavía no se ha leído. Puedes añadir las obligaciones a mano.";
  }
  if (estado_ficha === "fallida") {
    return "No se pudo leer el pliego de este contrato. Puedes añadir las obligaciones a mano.";
  }
  return [...(vigentes ?? []), ...(descartadas ?? [])].some((o) => o.origen === "pliego")
    ? "Ya has revisado todo lo que propone el pliego."
    : "La ficha del pliego no recoge niveles de servicio, penalidades ni garantías.";
}

function Contenido({
  datos,
  carteraId,
  onVerCita,
}: {
  datos: ObligacionesContrato;
  carteraId: number;
  onVerCita: (cita: EvidenceRef) => void;
}) {
  const puedeEscribir = usePuedeEscribir();
  const anadir = useAnadirObligacion(carteraId);
  const cambiar = useCambiarObligacion(carteraId);
  const revisar = useRegistrarRevision(carteraId);
  const [anadiendo, setAnadiendo] = React.useState(false);
  const guardando = anadir.isPending || cambiar.isPending || revisar.isPending;

  const vigentes = datos.vigentes ?? [];
  const propuestas = datos.propuestas ?? [];
  const descartadas = datos.descartadas ?? [];

  const poner = (obligacion: Obligacion, estado: "vigente" | "descartada", aviso: string) =>
    cambiar.mutate(
      { clave: obligacion.clave, estado },
      { onSuccess: () => toast.success(aviso, { description: obligacion.titulo }) },
    );

  const acciones: AccionesObligacion = {
    onRevisar: (clave, revision, alGuardar) =>
      revisar.mutate(
        { clave, ...revision },
        {
          onSuccess: () => {
            alGuardar();
            toast.success(revision.corrige != null ? "Revisión corregida" : "Revisión registrada");
          },
        },
      ),
    onFechar: (clave, proxima, alGuardar) =>
      cambiar.mutate(
        { clave, estado: "vigente", ...proxima },
        {
          onSuccess: () => {
            alGuardar();
            toast.success("Próxima revisión guardada", { description: "La tienes en la agenda." });
          },
        },
      ),
    onDescartar: (clave) => {
      const obligacion = vigentes.find((o) => o.clave === clave);
      if (obligacion) poner(obligacion, "descartada", "Obligación descartada");
    },
  };

  return (
    <div className="space-y-6">
      <section aria-labelledby="obligaciones-vigentes">
        <SectionTitle
          as="h3"
          id="obligaciones-vigentes"
          hint={
            datos.penalizaciones_eur != null ? `Penalizaciones anotadas: ${euros(datos.penalizaciones_eur)}` : undefined
          }
        >
          En seguimiento
        </SectionTitle>
        {vigentes.length === 0 ? (
          <p className="text-tf-meta text-muted-foreground">
            {propuestas.length > 0
              ? "Ninguna todavía. Acepta las que quieras revisar de las que propone el pliego."
              : "Ninguna todavía."}
          </p>
        ) : (
          <ul className="space-y-2">
            {vigentes.map((obligacion) => (
              <ObligacionTarjeta
                key={obligacion.clave}
                obligacion={obligacion}
                guardando={guardando}
                puedeEscribir={puedeEscribir}
                acciones={acciones}
                onVerCita={onVerCita}
              />
            ))}
          </ul>
        )}
        {puedeEscribir && (
          <div className="mt-3">
            {anadiendo ? (
              <div className="border-divider rounded-xl border p-3">
                <FormularioObligacion
                  guardando={anadir.isPending}
                  onCancelar={() => setAnadiendo(false)}
                  onGuardar={(nueva) =>
                    anadir.mutate(nueva, {
                      onSuccess: () => {
                        setAnadiendo(false);
                        toast.success("Obligación añadida", { description: nueva.titulo });
                      },
                    })
                  }
                />
              </div>
            ) : (
              <Button type="button" size="sm" variant="outline" onClick={() => setAnadiendo(true)}>
                <Plus aria-hidden="true" />
                Añadir a mano
              </Button>
            )}
          </div>
        )}
      </section>

      <section aria-labelledby="obligaciones-propuestas">
        <SectionTitle as="h3" id="obligaciones-propuestas">
          Propuestas del pliego
        </SectionTitle>
        {propuestas.length === 0 ? (
          <p className="text-tf-meta text-muted-foreground">{sinPropuestas(datos)}</p>
        ) : (
          <ul className="divide-divider divide-y">
            {propuestas.map((obligacion) => (
              <li key={obligacion.clave} className="space-y-2 py-3 first:pt-0">
                <CabeceraObligacion obligacion={obligacion} onVerCita={onVerCita} />
                {puedeEscribir && (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={guardando}
                      aria-label={`Aceptar: ${obligacion.titulo}`}
                      onClick={() => poner(obligacion, "vigente", "Obligación en seguimiento")}
                    >
                      Aceptar
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="text-muted-foreground"
                      disabled={guardando}
                      aria-label={`Descartar: ${obligacion.titulo}`}
                      onClick={() => poner(obligacion, "descartada", "Obligación descartada")}
                    >
                      Descartar
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {descartadas.length > 0 && (
        <details>
          <summary className="text-tf-meta text-muted-foreground cursor-pointer font-semibold">
            Descartadas ({descartadas.length})
          </summary>
          <ul className="divide-divider mt-2 divide-y">
            {descartadas.map((obligacion) => (
              <li key={obligacion.clave} className="flex items-center justify-between gap-3 py-2">
                <span className="text-tf-meta min-w-0 break-words">{obligacion.titulo}</span>
                {puedeEscribir && (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="flex-none"
                    disabled={guardando}
                    aria-label={`Recuperar: ${obligacion.titulo}`}
                    onClick={() => poner(obligacion, "vigente", "Obligación recuperada")}
                  >
                    Recuperar
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export function ObligacionesHoja({
  carteraId,
  titulo,
  onCerrar,
}: {
  carteraId: number;
  titulo: string;
  onCerrar: () => void;
}) {
  const { data, isPending, error, refetch } = useObligaciones(carteraId);
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);

  return (
    <Sheet open onOpenChange={(abierta) => !abierta && onCerrar()}>
      <SheetContent
        side="right"
        className="w-full overflow-y-auto sm:max-w-lg"
        sinOrigen={() => document.getElementById(ID_ABRIR_OBLIGACIONES)}
      >
        <SheetHeader className="mb-5 pr-6 text-left">
          <SheetTitle>Obligaciones del contrato</SheetTitle>
          <SheetDescription className="text-tf-meta text-muted-foreground">{titulo}</SheetDescription>
        </SheetHeader>
        {error ? (
          <PanelError title="No se pudieron cargar las obligaciones" error={error} onRetry={() => void refetch()} />
        ) : isPending ? (
          <div className="space-y-3" role="status" aria-label="Cargando las obligaciones">
            <Skeleton className="h-24 w-full rounded-xl" />
            <Skeleton className="h-24 w-full rounded-xl" />
          </div>
        ) : (
          <Contenido datos={data} carteraId={carteraId} onVerCita={setCita} />
        )}
        {cita && data && (
          <PaginaPliegoDialog licitacionId={data.licitacion_id} cita={cita} onClose={() => setCita(null)} />
        )}
      </SheetContent>
    </Sheet>
  );
}
