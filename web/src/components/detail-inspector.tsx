"use client";

import * as React from "react";
import { Maximize2, X } from "lucide-react";
import { AvisoSinPerfil } from "@/components/aviso-sin-perfil";
import { CompetenciaEsperadaBlock } from "@/components/competencia-esperada";
import { TenderFactSheetPanel } from "@/components/pursuits/tender-fact-sheet";
import { DocumentosBlock } from "@/components/documentos-block";
import { TecnologiasBlock } from "@/components/tecnologias-block";
import { PrediccionBajaBlock } from "@/components/prediccion-baja";
import { CambiosPliego } from "@/components/pliego/cambios-pliego";
import { SimuladorPuntuacion } from "@/components/pliego/simulador-puntuacion";
import { GuionOfertaPanel } from "@/components/pliego/guion-oferta";
import { useResoluciones } from "@/hooks/use-resoluciones";
import { PanelTabs, SectionTitle, panelDePestana } from "@/components/console/panel";
import { FichaAcciones, FichaAvisos, FichaCota, FichaEstado, FichaOrgano } from "@/components/ficha/ficha-cabecera";
import { FichaCifras } from "@/components/ficha/ficha-cifras";
import { FichaCampos } from "@/components/ficha/ficha-campos";
import { FichaAdjudicatarios } from "@/components/ficha/ficha-adjudicatarios";
import { FichaMarco } from "@/components/ficha/ficha-marco";
import { FichaModificaciones } from "@/components/ficha/ficha-modificaciones";
import { FichaComoSeAdjudica } from "@/components/ficha/ficha-como-se-adjudica";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { FichaSimilares } from "@/components/ficha/ficha-similares";
import {
  FichaDescripcion,
  FichaEventos,
  FichaFuente,
  FichaPuntuacion,
  FichaRecursos,
} from "@/components/ficha/ficha-secciones";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

/**
 * Inspector de la licitación — la ficha en el mismo plano que la tabla.
 *
 * Lo que decide si mirar una licitación va arriba y sin pestañas: estado,
 * título, órgano y lugar con la puntuación al lado, las acciones, las cifras
 * (importe, fecha límite, baja y ofertas esperadas) y los avisos del score.
 *
 * Bajo las cifras, «Cómo se adjudica»: el reparto de los criterios que publica
 * el anuncio o, sin sus pesos, por qué no lo hay.
 *
 * Debajo, cinco pestañas con lo que antes se apilaba en una:
 *
 * - **Resumen**: los campos, quién lo ganó (si ya tiene adjudicatario), el
 *   desglose de la puntuación, la descripción (recortada), las tecnologías, el
 *   enlace al portal, las modificaciones del contrato (las publicadas y cuánto
 *   amplía ese órgano los suyos) y los eventos.
 * - **Requisitos**: lotes, criterios, garantías y solvencia, siempre los
 *   cuatro: los del anuncio, los del pliego o qué falta para tenerlos. Antes iban dentro de la ficha de los pliegos, en la
 *   pestaña Pliegos, y eran lo último que se veía de lo que decide si te
 *   presentas.
 * - **Competencia**: los admitidos del acuerdo marco o el sistema dinámico
 *   (solo en un marco, un SDA o un contrato basado), competencia esperada,
 *   baja esperada, simulador de puntuación y los expedientes parecidos, que
 *   antes alargaban el Resumen.
 * - **Pliegos**: documentos, lo extraído del pliego (lotes, criterios, ANS,
 *   certificaciones citables) y el guion de oferta que se apoya en ello.
 * - (Hasta 2026-10 había una quinta, **IA**, con su propio chat y su resumen.
 *   Hoy «Preguntar a la IA» de la cabecera abre el asistente único con este
 *   expediente, y el resumen es un turno de esa conversación.)
 * - **Recursos**: resoluciones del TACRC.
 *
 * Todo el contenido se desplaza en una sola caja y las pestañas se quedan
 * pegadas arriba: con la cabecera fija, en un portátil de 768 px de alto el
 * contenido de la pestaña se quedaba con un tercio de la altura.
 *
 * Con `onExpandir`, un botón abre la ficha completa (todas las secciones a la
 * vez, a pantalla entera).
 */

type TabKey = "resumen" | "requisitos" | "competencia" | "pliegos" | "recursos";

const TABS: { key: TabKey; label: string }[] = [
  { key: "resumen", label: "Resumen" },
  { key: "requisitos", label: "Requisitos" },
  { key: "competencia", label: "Competencia" },
  { key: "pliegos", label: "Pliegos" },
  { key: "recursos", label: "Recursos" },
];

export function DetailInspector({
  licitacion: l,
  onClose,
  onExpandir,
}: {
  licitacion: LicitacionDetail;
  onClose: () => void;
  onExpandir?: () => void;
}) {
  const [tab, setTab] = React.useState<TabKey>("resumen");
  const { data: resoluciones } = useResoluciones(l.id_externo);
  const idPestanas = React.useId();

  // Al cambiar de licitación se vuelve a Resumen: dejar abierta la pestaña de
  // Pliegos de la fila anterior invita a leer el pliego equivocado. /detalle ya
  // monta una ficha por expediente (`key`); esto cubre a quien la reutilice
  // sin `key`. Se deriva durante el render (patrón recomendado por React para
  // un valor externo) en vez de con un efecto, que provocaría un render en
  // cascada.
  const [prevId, setPrevId] = React.useState(l.id_externo);
  if (prevId !== l.id_externo) {
    setPrevId(l.id_externo);
    setTab("resumen");
  }

  const resolucionesCount = resoluciones?.items?.length ?? 0;
  // Sólo se cuenta lo que se puede contar sin pedir un dato extra. Un contador
  // inventado en una pestaña es peor que ningún contador.
  const pestanas = TABS.map((item) =>
    item.key === "recursos" && resolucionesCount > 0 ? { ...item, badge: resolucionesCount } : item,
  );

  return (
    <aside aria-label="Ficha de la licitación" className="bg-card flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="border-divider flex flex-none items-center gap-2 border-b px-4 py-2">
        <FichaEstado licitacion={l} className="flex-1" />
        {onExpandir && (
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={onExpandir}
                aria-label="Abrir la ficha completa"
                className="text-muted-foreground"
              >
                <Maximize2 aria-hidden="true" />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Ficha completa, a pantalla entera</TooltipContent>
          </Tooltip>
        )}
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={onClose}
              aria-label="Cerrar ficha"
              className="text-muted-foreground"
            >
              <X aria-hidden="true" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Cerrar · Esc</TooltipContent>
        </Tooltip>
      </div>

      {/* Una sola caja con scroll, `relative` para que los `sr-only` y los
          absolutos de dentro no tomen el viewport como bloque contenedor
          (docs/UX_AUDIT.md, «scroll fantasma»). Las pestañas van `sticky`. */}
      <div className="relative min-h-0 flex-1 overflow-y-auto">
        <div className="flex flex-col gap-4 px-4 pt-4 pb-4">
          <div className="flex items-start gap-4">
            <div className="flex min-w-0 flex-1 flex-col gap-1.5">
              <h2 className="font-display text-tf-title font-semibold text-pretty">{l.titulo ?? l.id_externo}</h2>
              <FichaOrgano licitacion={l} />
            </div>
            <FichaCota licitacion={l} />
          </div>
          <FichaAcciones licitacion={l} />
          <FichaCifras licitacion={l} columnas={2} />
          <AvisoSinPerfil signals={l.score_signals} />
          <FichaAvisos flags={l.risk_flags} />
          <FichaComoSeAdjudica licitacionId={l.id_externo} />
        </div>

        <div className="border-divider bg-card sticky top-0 z-10 border-b px-4 pt-2">
          <PanelTabs
            tabs={pestanas}
            value={tab}
            onChange={setTab}
            label="Secciones de la ficha"
            idBase={idPestanas}
            className="border-b-0 pb-2"
          />
        </div>

        {/* El panel lleva foco propio (`panelDePestana`): «Resumen» puede no
            tener ningún control dentro, y el lector tiene que poder llegar. */}
        <div
          {...panelDePestana(idPestanas, tab)}
          className="focus-visible:ring-ring px-4 pt-4 pb-6 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
        >
          {tab === "resumen" && (
            <div className="flex flex-col gap-5">
              <section aria-labelledby={`${idPestanas}-campos`}>
                <SectionTitle as="h3" id={`${idPestanas}-campos`}>
                  Lo esencial
                </SectionTitle>
                <FichaCampos licitacion={l} variante="inspector" />
                <FichaFuente licitacion={l} className="mt-3" />
              </section>
              <FichaAdjudicatarios licitacion={l} />
              <FichaPuntuacion licitacion={l} />
              <FichaDescripcion licitacion={l} recortar />
              <div className="[&>*:first-child]:mt-0">
                <TecnologiasBlock licitacionId={l.id_externo} />
              </div>
              {/* Lo que el contrato acabó costando, antes de la cronología; sin
                  modificaciones publicadas ni dato del órgano no pinta nada. */}
              <FichaModificaciones licitacion={l} variante="inspector" />
              <div className="border-divider border-t pt-4">
                <FichaEventos licitacionId={l.id_externo} />
              </div>
            </div>
          )}

          {tab === "requisitos" && <FichaRequisitos licitacion={l} />}
          {tab === "competencia" && (
            <div>
              {/* En un marco, un SDA o un contrato basado compiten los
                  admitidos: va antes que la estimación, como en la ficha
                  completa. En un expediente corriente no pinta nada. */}
              <div className="mb-5 empty:hidden">
                <FichaMarco licitacion={l} variante="inspector" />
              </div>
              {/* Contra cuántos y contra quién, antes de la baja esperada y del
                  simulador: es el contexto con el que se leen los dos. */}
              <CompetenciaEsperadaBlock licitacionId={l.id_externo} />
              <div className="mb-4.5 [&>*:first-child]:mt-0">
                <PrediccionBajaBlock licitacionId={l.id_externo} />
              </div>
              {/* F2.2 — junto a la baja esperada: es con esa baja con la que se
                  mide el rival, y el simulador la ofrece como referencia. */}
              <SimuladorPuntuacion licitacionId={l.id_externo} />
              {/* Qué más se compra parecido, de cualquier órgano: el contexto
                  del precio, después de las cifras que lo deciden. */}
              <div className="mt-6">
                <FichaSimilares licitacionId={l.id_externo} importe={l.importe} />
              </div>
            </div>
          )}

          {tab === "pliegos" && (
            <div className="[&>*:first-child]:mt-0">
              {/* `fichaUrl` da salida cuando el enlace directo al adjunto ya no
                  responde (tokens rotativos de PLACSP) y cuando no hay ningún
                  pliego indexado. */}
              <DocumentosBlock licitacionId={l.id_externo} fichaUrl={l.url} />
              <CambiosPliego licitacionId={l.id_externo} />
              {/* Ficha estructurada (lotes, criterios, ANS, certificaciones…)
                  con citas verificables; «Extraer ficha» descarga los pliegos
                  pendientes bajo demanda. */}
              <div className="mt-6">
                <TenderFactSheetPanel licitacionId={l.id_externo} conCondiciones={false} />
              </div>
              {/* F2.6 — se construye sobre los criterios de esa misma ficha. */}
              <GuionOfertaPanel licitacionId={l.id_externo} />
            </div>
          )}

          {tab === "recursos" && <FichaRecursos licitacionId={l.id_externo} />}
        </div>
      </div>
    </aside>
  );
}
