"use client";

import * as React from "react";
import { ClipboardList, Loader2, RefreshCw } from "lucide-react";
import { PanelEmpty, PanelError, PanelTitle, SectionTitle } from "@/components/console/panel";
import { useExtraerPliego } from "@/components/ficha/ficha-oportunidad";
import { criteriosDelPliego } from "@/components/ficha/requisitos-del-pliego";
import { ListaCriterios } from "@/components/ficha/requisitos-filas";
import { useLecturaDelPliego } from "@/components/ficha/use-lectura-del-pliego";
import { EnlaceAlPliego } from "@/components/pliego/enlace-al-pliego";
import { AccionesDelGuion, Guion } from "@/components/pliego/guion-generado";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { Button } from "@/components/ui/button";
import { useGuionOferta } from "@/hooks/use-guion-oferta";
import { useFactSheetDocumentos } from "@/hooks/use-tender-fact-sheet";
import { ApiError } from "@/lib/api-client";
import type { DocumentoSummary, EvidenceRef } from "@/lib/api-types";
import { ICONO_CONCEPTO } from "@/lib/iconos";
import { getErrorMessage, TIPO_IA_APAGADA } from "@/lib/query-feedback";

/** El mismo que el botón de la cabecera (`ficha-cabecera.tsx`). */
const IconoGuion = ClipboardList;
const IconoPliego = ICONO_CONCEPTO.investigar;

/**
 * Antes de generarlo: qué va a cubrir, y el botón. Se construye sobre los
 * criterios extraídos del pliego, así que sin ellos lo primero es extraerlo: no
 * se ofrece generar algo que solo puede contestar «no hay criterios».
 */
function SinGuion({
  licitacionId,
  documentos,
  verCita,
  children,
}: {
  licitacionId: string;
  documentos: ReadonlyMap<number, DocumentoSummary>;
  verCita: (cita: EvidenceRef) => void;
  /** El botón de generarlo. */
  children: React.ReactNode;
}) {
  const { hechos, isPending, caida } = useLecturaDelPliego(licitacionId);
  const { extrayendo, etapa, extraer } = useExtraerPliego(licitacionId);

  if (extrayendo) {
    return (
      <p role="status" className="text-tf-body text-muted-foreground mt-3 flex items-center gap-2">
        <Loader2 className="h-4 w-4 flex-none animate-spin" aria-hidden="true" />
        {etapa ?? "Descargando y leyendo los pliegos…"} El guion se podrá generar en cuanto termine.
      </p>
    );
  }
  if (!hechos && !isPending && !caida) {
    return (
      <div className="mt-3 flex flex-col items-start gap-3">
        <p className="text-tf-body max-w-prose text-pretty">
          Se construye sobre los criterios del pliego, y el de este expediente aún no se ha extraído. Tarda unos minutos
          y puedes seguir navegando.
        </p>
        <Button onClick={() => void extraer()}>
          <IconoPliego aria-hidden="true" />
          Extraer pliego
        </Button>
      </div>
    );
  }
  const criterios = hechos ? criteriosDelPliego(hechos) : [];
  if (hechos && criterios.length === 0) {
    return (
      <p className="text-tf-body mt-3 max-w-prose text-pretty">
        En el pliego no se han localizado con certeza los criterios de adjudicación, y el guion se construye sobre
        ellos. <EnlaceAlPliego licitacionId={licitacionId} />
      </p>
    );
  }
  return (
    <>
      <div className="mt-3">{children}</div>
      {criterios.length > 0 && (
        <div className="mt-5">
          <SectionTitle as="h4" hint="Extraído del pliego">
            {criterios.length === 1 ? "El criterio que cubre" : `Los ${criterios.length} criterios que cubre`}
          </SectionTitle>
          <ListaCriterios criterios={criterios} documentos={documentos} verCita={verCita} />
        </div>
      )}
    </>
  );
}

/**
 * F2.6 — guion de la oferta técnica por criterio (D33).
 *
 * Sólo esquema: puntos a cubrir por criterio, cada uno con sus citas al
 * pliego. Un punto sin cita se enseña **marcado** como «sin base en el
 * pliego», no se esconde: puede ser una buena idea, pero quien redacta tiene
 * que ver que es una propuesta y no una exigencia.
 *
 * Generarlo cuesta presupuesto de LLM de la organización, así que sólo se
 * pide con el botón. Cada cita abre la página del pliego (F2.5).
 */
export function GuionOfertaPanel({
  licitacionId,
  className,
}: {
  licitacionId: string;
  /** La superficie, donde no la ponga ya el contenedor. */
  className?: string;
}) {
  const { guion, generar, obtenerFichero } = useGuionOferta(licitacionId);
  const { data } = useFactSheetDocumentos(licitacionId);
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);
  const tituloId = React.useId();

  const documentos = React.useMemo(() => new Map((data?.items ?? []).map((doc) => [doc.id, doc])), [data]);
  const nombreDoc = (documentoId: number) => {
    const doc = documentos.get(documentoId);
    return doc ? (doc.filename ?? doc.tipo) : `Documento ${documentoId}`;
  };

  const error = generar.error;
  // El 429 trae en su `detail` cuándo vuelve a haber presupuesto: es lo que
  // hay que leer. El resto (y la IA apagada, que también es un 429), con el
  // mensaje humano de siempre.
  const mensajeError =
    error instanceof ApiError && error.status === 429 && error.tipo !== TIPO_IA_APAGADA
      ? `Presupuesto de IA agotado: ${error.message}`
      : error
        ? getErrorMessage(error, "accion")
        : null;
  const criterios = guion?.criterios ?? [];

  const boton = (
    <Button
      size={guion ? "sm" : "default"}
      variant={guion ? "outline" : "default"}
      onClick={() => generar.mutate()}
      disabled={generar.isPending}
      aria-busy={generar.isPending}
    >
      {generar.isPending ? (
        <Loader2 className="animate-spin" aria-hidden="true" />
      ) : guion ? (
        <RefreshCw aria-hidden="true" />
      ) : (
        <IconoGuion aria-hidden="true" />
      )}
      {generar.isPending ? "Generando…" : guion ? "Regenerar" : "Generar guion"}
    </Button>
  );

  return (
    <section aria-labelledby={tituloId} className={className}>
      <PanelTitle as="h3" id={tituloId} title="Guion de la oferta técnica" className="mb-1" />
      <p className="text-tf-body text-muted-foreground max-w-prose text-pretty">
        Los puntos que tu memoria tiene que cubrir en cada criterio de adjudicación, con la página del pliego que lo
        pide. Es un esquema: el texto lo escribe tu equipo.
      </p>

      {guion && (
        <div className="mt-3">
          {criterios.length > 0 ? (
            <AccionesDelGuion
              guion={guion}
              licitacionId={licitacionId}
              nombreDoc={nombreDoc}
              obtenerFichero={obtenerFichero}
            >
              {boton}
            </AccionesDelGuion>
          ) : (
            boton
          )}
        </div>
      )}

      {mensajeError && (
        <PanelError variant="inline" title="No se pudo generar el guion" message={mensajeError} error={error} />
      )}

      {!guion && (
        <SinGuion licitacionId={licitacionId} documentos={documentos} verCita={setCita}>
          {boton}
        </SinGuion>
      )}

      {guion?.sin_guion && <PanelEmpty size="sm" title="Sin guion para este pliego" hint={guion.sin_guion} />}

      {guion?.citas_organizacion_fallidas && (
        <p className="text-tf-meta text-muted-foreground mt-3">
          No se pudieron consultar los documentos de tu organización. Regenera el guion para volver a intentarlo.
        </p>
      )}

      {criterios.length > 0 && <Guion criterios={criterios} nombreDoc={nombreDoc} verCita={setCita} />}

      {cita && (
        <PaginaPliegoDialog
          licitacionId={licitacionId}
          cita={cita}
          nombreDocumento={nombreDoc(cita.documento_id)}
          onClose={() => setCita(null)}
        />
      )}
    </section>
  );
}
