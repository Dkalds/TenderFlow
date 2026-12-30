"use client";

/**
 * El expediente dentro de la ficha de la oportunidad.
 *
 * La mitad del diagnóstico de producto de 2026-09: el contenido de la
 * licitación (órgano, CPV, plazos, pliegos, cronología, recursos) vivía sólo
 * en el inspector de `/detalle`, y la oportunidad —la pantalla donde se
 * decide— sólo tenía un enlace «Ver anuncio original». Se decidía en una
 * pantalla mirando lo que estaba en la otra.
 *
 * No duplica nada: reutiliza los mismos bloques que monta el inspector
 * (`DocumentosBlock`, `EventosTimeline`, `ResolucionesBlock`,
 * `TecnologiasBlock`), que traen su propio estado de carga, error y vacío. El
 * asistente IA **no** entra aquí: es una superficie con su propio coste y su
 * propio contrato, y vive en `/detalle`.
 *
 * La columna lateral añade los socios de UTE sugeridos para el segmento del
 * expediente (F3.3, `SociosUte`): es aquí, delante de la solvencia que pide el
 * pliego, donde se decide si se va solo o acompañado.
 */
import { ExternalLink } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { CodigoLegible } from "@/components/codigo-legible";
import { DocumentosBlock } from "@/components/documentos-block";
import { EventosTimeline } from "@/components/eventos-timeline";
import { CambiosPliego } from "@/components/pliego/cambios-pliego";
import { ResolucionesBlock } from "@/components/resoluciones-block";
import { TecnologiasBlock } from "@/components/tecnologias-block";
import { SociosUte } from "@/components/competitors/socios-ute";
import { EnlaceIr, Fact, Panel, PanelError, PanelTitle, REJILLA_DATOS, SectionTitle } from "@/components/console/panel";
import { PanelEsqueleto } from "@/components/pursuits/panel-esqueleto";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import { StatusBadge } from "@/components/ui/status-badge";
import { useLicitacion } from "@/hooks/use-licitacion";
import { cn, formatCurrency, formatDate } from "@/lib/utils";
import { fuenteLinkLabel } from "@/lib/fuentes";
import { nombreTecnologia } from "@/lib/tecnologias";
import { urlHttp } from "@/lib/url-http";

/**
 * ¿Es la descripción el resumen automático de PLACSP? Hay anuncios cuya
 * «descripción» es solo «Id licitación: …; Órgano de Contratación: …; Importe:
 * …; Estado: PUB»: ninguna palabra que la rejilla de arriba no diga ya, y el
 * estado en su código crudo. Se omite; cualquier otra descripción se enseña.
 */
function esResumenDeMetadatos(descripcion: string): boolean {
  return /^\s*Id licitaci[oó]n:/i.test(descripcion);
}

export function ExpedientePanel({ licitacionId }: { licitacionId: string }) {
  const { data: licitacion, isLoading, error, refetch } = useLicitacion(licitacionId);

  if (isLoading) return <PanelEsqueleto filas={5} />;

  if (error || !licitacion) {
    return (
      <PanelError
        title="No se pudo cargar el expediente"
        error={error}
        message={error ? undefined : "No existe o ya no está disponible."}
        onRetry={() => void refetch()}
        height={320}
      />
    );
  }

  const l = licitacion;
  // La URL del anuncio la escribe quien publica: sin http(s), no hay enlace.
  const anuncio = urlHttp(l.url);

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex flex-col gap-4">
        <Panel>
          <PanelTitle
            title="Ficha del expediente"
            actions={l.estado ? <StatusBadge value={l.estado} kind="estado" showIcon /> : undefined}
          />
          {/* Rótulos y valores con el `Fact` de la consola, el mismo del
              inspector de Detalle: cifras en sans y mono solo para el CPV. El
              órgano ocupa dos: con él son doce celdas y no queda hueco. */}
          <div className={cn(REJILLA_DATOS, "grid-cols-2 lg:grid-cols-4")}>
            <Fact label="Órgano" value={l.organo_contratacion || null} className="col-span-2" />
            <Fact
              label="Importe de licitación"
              variant="cifra"
              value={l.importe != null ? formatCurrency(l.importe) : null}
            />
            <Fact label="CCAA" value={l.ccaa || null} />
            <Fact label="Provincia" value={l.provincia || null} />
            <Fact label="CPV" variant="codigo" value={l.cpv || null} />
            {/* El código CODICE («1») con su etiqueta del catálogo de
                `/meta/filters`, como en el inspector de Detalle. */}
            <Fact
              label="Tipo de contrato"
              value={
                l.tipo_contrato ? (
                  <CodigoLegible familia="tipo_contrato" codigo={l.tipo_contrato} conAyuda={false} />
                ) : null
              }
            />
            <Fact label="Tecnología" value={nombreTecnologia(l.tecnologia)} />
            <Fact label="Publicación" value={formatDate(l.fecha_publicacion)} />
            <Fact label="Fecha límite" value={formatDate(l.fecha_limite)} />
            <Fact label="Inicio" value={formatDate(l.fecha_inicio)} />
            <Fact label="Fin" value={formatDate(l.fecha_fin)} />
          </div>

          {l.descripcion && !esResumenDeMetadatos(l.descripcion) && (
            <div className="mt-4">
              <SectionTitle>Descripción</SectionTitle>
              <p className="text-tf-body max-w-[75ch] text-pretty whitespace-pre-wrap">{l.descripcion}</p>
            </div>
          )}

          <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2">
            {anuncio && (
              <a
                href={anuncio}
                target="_blank"
                rel="noopener noreferrer"
                className="text-tf-body inline-flex items-center gap-1.5 font-medium"
              >
                {fuenteLinkLabel(l.fuente, anuncio)}
                <ExternalLink className="h-3 w-3" aria-hidden="true" />
                <AvisoPestanaNueva />
              </a>
            )}
            <EnlaceIr href={`/detalle?lic=${encodeURIComponent(licitacionId)}`}>Abrir la licitación</EnlaceIr>
          </div>
        </Panel>

        <Panel>
          <PanelTitle title="Pliegos y documentos" />
          {/* `fichaUrl` da salida cuando el enlace directo al adjunto ya no
              responde (los tokens de PLACSP rotan) o cuando no hemos indexado
              ningún pliego todavía. */}
          <DocumentosBlock licitacionId={licitacionId} fichaUrl={l.url} />
          <CambiosPliego licitacionId={licitacionId} />
        </Panel>
      </div>

      <div className="flex flex-col gap-4">
        <Panel>
          <PanelTitle title="Señal tecnológica" />
          <TecnologiasBlock licitacionId={licitacionId} conTitulo={false} />
        </Panel>

        <Panel>
          <PanelTitle title="Cronología" />
          <EventosTimeline licitacionId={licitacionId} />
        </Panel>

        <Panel>
          <PanelTitle title="Socios de UTE sugeridos" actions={<GlosarioHint termino="ute" />} />
          <SociosUte cpv={l.cpv} ccaa={l.ccaa} />
        </Panel>

        <Panel>
          <PanelTitle title="Recursos" />
          {/* El vacío («Sin recursos registrados») y el fallo los dice el
              propio bloque; el rótulo es el de este panel. */}
          <ResolucionesBlock licitacionId={licitacionId} conTitulo={false} />
          <p className="text-muted-foreground text-tf-meta mt-3">
            Solo aparecen aquí las resoluciones del TACRC publicadas para este expediente.
          </p>
        </Panel>
      </div>
    </div>
  );
}
