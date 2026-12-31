"use client";

import { ExternalLink } from "lucide-react";
import { EnlaceIr, Fact, Panel, PanelError, PanelTitle, SectionTitle } from "@/components/console/panel";
import { DocumentosBlock } from "@/components/documentos-block";
import { EventosTimeline } from "@/components/eventos-timeline";
import { FichaCampos } from "@/components/ficha/ficha-campos";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { useLecturaDelPliego } from "@/components/ficha/use-lectura-del-pliego";
import { CambiosPliego } from "@/components/pliego/cambios-pliego";
import { PanelEsqueleto } from "@/components/pursuits/panel-esqueleto";
import { TecnologiasBlock } from "@/components/tecnologias-block";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { StatusBadge } from "@/components/ui/status-badge";
import { useLicitacion } from "@/hooks/use-licitacion";
import { fuenteLinkLabel } from "@/lib/fuentes";
import { esResumenDeMetadatos, type LicitacionDetail } from "@/lib/licitacion-detail";
import { urlHttp } from "@/lib/url-http";
import { formatCurrency } from "@/lib/utils";
import { perfilDe } from "../_lib/rio-ficha";
import { fraseDeVida, perfilDeVida, sitiosDe, sobreLaAdjudicacion, vidaDe, type Sitios } from "../_lib/vida-contrato";
import { DibujoVida, Mojones, VidaEnVertical } from "./dibujo-vida";
import { DOS_COLUMNAS, Detalle, Escena, FranjaRio } from "./escena";
import { useFicha } from "./ficha-contexto";

const SIN_AGUA = perfilDe(() => 0);

/** Lo que publica el anuncio. El importe y el plazo están arriba, y las fechas en el río. */
function ElContrato({ licitacion: l, lote }: { licitacion: LicitacionDetail; lote: string | null | undefined }) {
  // La URL del anuncio la escribe quien publica: sin http(s), no hay enlace.
  const anuncio = urlHttp(l.url);
  const extraidas = useLecturaDelPliego(l.id_externo).hechos?.extensions ?? [];
  // Sin esto la raya de vacío contradiría a las prórrogas del pliego, que salen más abajo con su cita.
  const delPliego = extraidas.length
    ? `${extraidas.map(({ description }) => description).join("; ")} (según el pliego)`
    : null;
  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="El contrato"
        hint={lote ? `Del expediente completo, no solo del lote ${lote}` : undefined}
        actions={l.estado ? <StatusBadge value={l.estado} kind="estado" showIcon /> : undefined}
      />
      <FichaCampos licitacion={{ ...l, prorroga_descripcion: l.prorroga_descripcion || delPliego }} variante="completa">
        <Fact label="Órgano" value={l.organo_contratacion} className="col-span-2" />
        <Fact label="Expediente" value={l.expediente} variant="codigo" />
        <Fact
          label="Importe con IVA"
          value={l.importe_con_iva != null ? formatCurrency(l.importe_con_iva) : null}
          variant="cifra"
        />
      </FichaCampos>
      {l.descripcion && !esResumenDeMetadatos(l.descripcion) ? (
        <div className="mt-4">
          <SectionTitle as="h3">Descripción</SectionTitle>
          <p className="text-tf-body max-w-[75ch] text-pretty whitespace-pre-wrap">{l.descripcion}</p>
        </div>
      ) : null}
      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2">
        {anuncio ? (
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
        ) : null}
        <EnlaceIr href={`/detalle?lic=${encodeURIComponent(l.id_externo)}`}>Abrir la licitación</EnlaceIr>
      </div>
    </Panel>
  );
}

/** Qué contrato es: cuánto dura, a qué obliga si se gana y lo que se ha publicado de él. */
export function VistaExpediente() {
  const { pursuit } = useFicha();
  const { licitacion_id: licitacionId } = pursuit;
  const consulta = useLicitacion(licitacionId);
  // El mismo GET que tipa /detalle: ver `ficha-flotante.tsx`.
  const licitacion = consulta.data as LicitacionDetail | undefined;

  if (!licitacion) {
    return (
      <>
        <Escena frase={{ primera: "El contrato.", segunda: null, espera: false }} perfil={SIN_AGUA} />
        <Detalle>
          {consulta.isPending ? (
            <PanelEsqueleto filas={5} />
          ) : (
            <PanelError
              title="No se pudo cargar el expediente"
              error={consulta.error}
              message={consulta.error ? undefined : "No existe o ya no está disponible."}
              onRetry={() => void consulta.refetch()}
              height={320}
            />
          )}
        </Detalle>
      </>
    );
  }

  const vida = vidaDe({ licitacion, pursuit });
  const tumbado = (sitios: Sitios) => ({
    perfil: perfilDeVida(sitios),
    agua: <Mojones sitios={sitios} />,
    dibujo: <DibujoVida vida={vida} sitios={sitios} />,
  });
  const { dibujo: enTableta, ...tableta } = tumbado(sitiosDe(vida, true));
  return (
    <>
      <Escena
        frase={fraseDeVida(vida, licitacion, pursuit)}
        sub={sobreLaAdjudicacion(vida, pursuit)}
        {...tumbado(sitiosDe(vida))}
        tableta={
          <FranjaRio {...tableta} entera>
            {enTableta}
          </FranjaRio>
        }
        estrecho={<VidaEnVertical vida={vida} />}
      />
      <Detalle>
        <div className={DOS_COLUMNAS}>
          <div className="flex min-w-0 flex-col gap-4">
            <ElContrato licitacion={licitacion} lote={pursuit.lote_numero} />
            <FichaRequisitos licitacion={licitacion} variante="completa" bloques={["contrato"]} />
          </div>
          <div className="flex min-w-0 flex-col gap-4">
            <Panel>
              <PanelTitle as="h2" title="Pliegos y documentos" />
              {/* `fichaUrl` da salida cuando el enlace al adjunto ya no responde (los de
                  PLACSP caducan) o cuando no hay ningún pliego indexado todavía. */}
              <DocumentosBlock licitacionId={licitacionId} fichaUrl={licitacion.url} />
              <CambiosPliego licitacionId={licitacionId} />
            </Panel>
            <Panel>
              <PanelTitle as="h2" title="Cronología" />
              <EventosTimeline licitacion={licitacion} />
            </Panel>
            <Panel>
              <PanelTitle as="h2" title="Señal tecnológica" />
              <TecnologiasBlock licitacionId={licitacionId} conTitulo={false} />
            </Panel>
          </div>
        </div>
      </Detalle>
    </>
  );
}
