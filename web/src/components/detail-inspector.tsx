"use client";

import * as React from "react";
import { Maximize2, X } from "lucide-react";
import { AvisoSinPerfil } from "@/components/aviso-sin-perfil";
import { CompetenciaEsperadaBlock } from "@/components/competencia-esperada";
import { DocumentosBlock } from "@/components/documentos-block";
import { TecnologiasBlock } from "@/components/tecnologias-block";
import { ANCLA_COMPARABLES } from "@/components/bajas-comparables";
import { FichaPrecio } from "@/components/prediccion-baja";
import { CambiosPliego } from "@/components/pliego/cambios-pliego";
import { GuionOfertaPanel } from "@/components/pliego/guion-oferta";
import { SectionTitle } from "@/components/console/panel";
import { PanelTabs, panelDePestana } from "@/components/console/panel-tabs";
import { FichaAcciones, FichaAvisos, FichaCota, FichaEstado, FichaOrgano } from "@/components/ficha/ficha-cabecera";
import { FichaCifras } from "@/components/ficha/ficha-cifras";
import { FichaCampos } from "@/components/ficha/ficha-campos";
import { FichaCumplo } from "@/components/ficha/ficha-cumplo";
import { FichaAdjudicatarios } from "@/components/ficha/ficha-adjudicatarios";
import { FichaLicitadores } from "@/components/ficha/ficha-licitadores";
import { FichaHistorialPropio } from "@/components/ficha/ficha-historial-propio";
import { FichaMarco } from "@/components/ficha/ficha-marco";
import { FichaModificaciones } from "@/components/ficha/ficha-modificaciones";
import { FichaRelanzamiento } from "@/components/ficha/ficha-relanzamiento";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { FichaSimilares } from "@/components/ficha/ficha-similares";
import {
  APARTADOS_DE_FICHA,
  FichaCronologia,
  FichaDescripcion,
  FichaFuente,
  FichaPuntuacion,
  SIN_MARGEN_PROPIO,
  TITULOS_DE_SECCION,
} from "@/components/ficha/ficha-secciones";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { cn } from "@/lib/utils";

/**
 * Inspector de la licitación — la ficha en el mismo plano que la tabla.
 *
 * Lo que decide si mirar una licitación va arriba y sin pestañas: estado,
 * título, órgano y lugar con la puntuación al lado, las acciones (con el guion
 * de la oferta junto a la principal), las cifras (importe, fecha límite, baja y
 * ofertas esperadas), de cuál parece la segunda convocatoria, si lo parece, y los
 * avisos del score.
 *
 * Debajo, cinco pestañas. Cada dato vive en una sola, y con el mismo nombre que
 * su sección de la ficha completa (`APARTADOS_DE_FICHA`):
 *
 * - **Resumen**: quién lo ganó, si ya tiene adjudicatario; de qué está hecha la
 *   puntuación y la cronología, que son lo que se viene a mirar; después las
 *   modificaciones y lo que publica el anuncio.
 * - **Requisitos**: si los cumples y todo lo que piden, venga del anuncio o del
 *   pliego. Hasta 2026-12 lo del pliego iba en otra pestaña, y no se sabía en
 *   cuál mirar.
 * - **Guion**: qué cubrir en la oferta técnica, criterio a criterio.
 * - **Competencia**: contra cuántos y contra quién, tu historial con el órgano,
 *   a cuánto bajaron los parecidos, el simulador y los expedientes parecidos.
 * - **Documentos**: los ficheros y qué cambió en ellos.
 *
 * Todo el contenido se desplaza en una sola caja y las pestañas se quedan
 * pegadas arriba: con la cabecera fija, en un portátil de 768 px de alto el
 * contenido de la pestaña se quedaba con un tercio de la altura.
 *
 * Con `onExpandir`, un botón abre la ficha completa (todas las secciones a la
 * vez, a pantalla entera).
 */

type TabKey = (typeof APARTADOS_DE_FICHA)[number]["key"];

/** Las secciones de una pestaña, una bajo otra y separadas por un filete. */
function Secciones({ children }: { children: React.ReactNode }) {
  return (
    <div
      className={cn(
        TITULOS_DE_SECCION,
        "[&>*]:border-divider flex flex-col [&>*]:pb-5 [&>*+*]:border-t [&>*+*]:pt-5 [&>*:last-child]:pb-0",
      )}
    >
      {children}
    </div>
  );
}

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
  const idPestanas = React.useId();
  const caja = React.useRef<HTMLDivElement>(null);
  const cabecera = React.useRef<HTMLDivElement>(null);
  const panel = React.useRef<HTMLDivElement>(null);

  // Al cambiar de licitación se vuelve a Resumen: dejar abierta la pestaña de
  // Requisitos de la fila anterior invita a leer el pliego equivocado. /detalle
  // ya monta una ficha por expediente (`key`); esto cubre a quien la reutilice
  // sin `key`. Se deriva durante el render (patrón recomendado por React para
  // un valor externo) en vez de con un efecto, que provocaría un render en
  // cascada.
  const [prevId, setPrevId] = React.useState(l.id_externo);
  if (prevId !== l.id_externo) {
    setPrevId(l.id_externo);
    setTab("resumen");
  }

  // Las pestañas comparten el scroll: sin esto, cambiar a media lectura dejaba
  // la nueva por la mitad. `traer` la sube bajo la cabecera y le da el foco: es
  // para quien llega desde un botón de arriba, que si no no vería nada.
  const irA = (siguiente: TabKey, traer = false) => {
    setTab(siguiente);
    requestAnimationFrame(() => {
      const alto = cabecera.current?.offsetHeight ?? 0;
      if (caja.current && (traer || caja.current.scrollTop > alto)) caja.current.scrollTop = alto;
      if (traer) panel.current?.focus({ preventScroll: true });
    });
  };

  // Dentro de Competencia, hasta el bloque: no es lo primero de la pestaña.
  const verBajas = () => {
    setTab("competencia");
    requestAnimationFrame(() => {
      const bloque = panel.current?.querySelector<HTMLElement>(`#${ANCLA_COMPARABLES}`);
      bloque?.scrollIntoView({ block: "start" });
      bloque?.focus({ preventScroll: true });
    });
  };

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
      <div ref={caja} className="relative min-h-0 flex-1 overflow-y-auto">
        <div ref={cabecera} className="flex flex-col gap-4 px-4 pt-4 pb-4">
          <div className="flex items-start gap-4">
            <div className="flex min-w-0 flex-1 flex-col gap-1.5">
              <h2 className="font-display text-tf-title font-semibold text-pretty">{l.titulo ?? l.id_externo}</h2>
              <FichaOrgano licitacion={l} />
            </div>
            <FichaCota licitacion={l} />
          </div>
          <FichaAcciones licitacion={l} onGuion={() => irA("guion", true)} />
          <FichaCifras licitacion={l} columnas={2} onBajas={verBajas} />
          <FichaRelanzamiento anterior={l.parece_relanzar_a} />
          <AvisoSinPerfil signals={l.score_signals} />
          <FichaAvisos flags={l.risk_flags} />
        </div>

        <div className="border-divider bg-card sticky top-0 z-10 border-b px-4 pt-2">
          <PanelTabs
            tabs={[...APARTADOS_DE_FICHA]}
            value={tab}
            onChange={irA}
            label="Secciones de la ficha"
            idBase={idPestanas}
            className="border-b-0 pb-2"
          />
        </div>

        {/* El panel lleva foco propio (`panelDePestana`): una pestaña puede no
            tener ningún control dentro, y el lector tiene que poder llegar. */}
        <div
          ref={panel}
          {...panelDePestana(idPestanas, tab)}
          className="focus-visible:ring-ring px-4 pt-5 pb-6 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
        >
          {tab === "resumen" && (
            <Secciones>
              <FichaAdjudicatarios licitacion={l} />
              <FichaLicitadores licitacion={l} />
              <FichaPuntuacion licitacion={l} />
              <FichaCronologia licitacion={l} />
              {/* Sin modificaciones publicadas ni dato del órgano no pinta nada. */}
              <FichaModificaciones licitacion={l} variante="inspector" />
              <section aria-labelledby={`${idPestanas}-campos`}>
                <SectionTitle as="h3" id={`${idPestanas}-campos`}>
                  Lo esencial
                </SectionTitle>
                <FichaCampos licitacion={l} variante="inspector" />
                <FichaFuente licitacion={l} className="mt-3" />
              </section>
              <FichaDescripcion licitacion={l} recortar />
              <div className={SIN_MARGEN_PROPIO}>
                <TecnologiasBlock licitacionId={l.id_externo} />
              </div>
            </Secciones>
          )}

          {tab === "requisitos" && (
            <Secciones>
              {/* Primero si cumples, luego qué piden: es la pregunta con la que
                  se llega aquí. */}
              <FichaCumplo licitacion={l} />
              <FichaRequisitos licitacion={l} />
            </Secciones>
          )}

          {tab === "guion" && <GuionOfertaPanel licitacionId={l.id_externo} />}

          {tab === "competencia" && (
            <Secciones>
              {/* En un marco, un SDA o un contrato basado compiten los
                  admitidos: va antes que la estimación, como en la ficha
                  completa. En un expediente corriente no pinta nada. */}
              <FichaMarco licitacion={l} variante="inspector" />
              {/* Contra cuántos y contra quién, antes del precio: es el contexto
                  con el que se lee. */}
              <CompetenciaEsperadaBlock licitacionId={l.id_externo} />
              <FichaHistorialPropio licitacionId={l.id_externo} />
              <FichaPrecio licitacionId={l.id_externo} />
              {/* Qué más se compra parecido, de cualquier órgano: el contexto
                  del precio, después de las cifras que lo deciden. */}
              <FichaSimilares licitacionId={l.id_externo} importe={l.importe} />
            </Secciones>
          )}

          {tab === "documentos" && (
            <div className={cn(TITULOS_DE_SECCION, SIN_MARGEN_PROPIO)}>
              {/* `fichaUrl` da salida cuando el enlace directo al adjunto ya no
                  responde (tokens rotativos de PLACSP) y cuando no hay ningún
                  pliego indexado. */}
              <DocumentosBlock licitacionId={l.id_externo} fichaUrl={l.url} />
              <CambiosPliego licitacionId={l.id_externo} />
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
