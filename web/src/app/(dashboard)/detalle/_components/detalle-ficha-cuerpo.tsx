"use client";

import * as React from "react";
import { AvisoSinPerfil } from "@/components/aviso-sin-perfil";
import { CompetenciaEsperadaBlock } from "@/components/competencia-esperada";
import { Panel, PanelTitle } from "@/components/console/panel";
import { DocumentosBlock } from "@/components/documentos-block";
import { FichaAcciones, FichaAvisos, FichaCota, FichaEstado, FichaOrgano } from "@/components/ficha/ficha-cabecera";
import { FichaCifras } from "@/components/ficha/ficha-cifras";
import { FichaAdjudicatarios } from "@/components/ficha/ficha-adjudicatarios";
import { FichaCumplo } from "@/components/ficha/ficha-cumplo";
import { FichaHistorialPropio } from "@/components/ficha/ficha-historial-propio";
import { FichaMarco } from "@/components/ficha/ficha-marco";
import { FichaModificaciones } from "@/components/ficha/ficha-modificaciones";
import { FichaNovedades } from "@/components/ficha/ficha-novedades";
import { FichaComoSeAdjudica } from "@/components/ficha/ficha-como-se-adjudica";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { FichaSimilares } from "@/components/ficha/ficha-similares";
import { FichaCalendario, FichaCampos } from "@/components/ficha/ficha-campos";
import {
  FichaDescripcion,
  FichaEventos,
  FichaFuente,
  FichaPuntuacion,
  FichaRecursos,
} from "@/components/ficha/ficha-secciones";
import { CambiosPliego } from "@/components/pliego/cambios-pliego";
import { GuionOfertaPanel } from "@/components/pliego/guion-oferta";
import { SimuladorPuntuacion } from "@/components/pliego/simulador-puntuacion";
import { PrediccionBajaBlock } from "@/components/prediccion-baja";
import { TenderFactSheetPanel } from "@/components/pursuits/tender-fact-sheet";
import { TecnologiasBlock } from "@/components/tecnologias-block";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

/**
 * Los bloques de la ficha nacieron para apilarse en el inspector y traen su
 * propio margen superior (`mt-6`) o inferior (`mb-6`). Dentro de un `Panel`
 * ese margen es un hueco: se anula en el primero y en el último.
 */
const PANEL_DE_BLOQUES = "[&>*:first-child]:mt-0 [&>*:last-child]:mb-0";

/**
 * Las secciones, en el orden en que se decide: qué es, qué piden, qué dicen
 * los pliegos, contra quién y qué le ha pasado. El índice de arriba salta a
 * cada una; la ficha completa es larga y sin él había que desplazarse a ciegas.
 */
const SECCIONES = [
  { id: "ficha-expediente", label: "Expediente" },
  { id: "ficha-requisitos", label: "Requisitos" },
  { id: "ficha-pliegos", label: "Pliegos" },
  { id: "ficha-competencia", label: "Competencia" },
  { id: "ficha-historia", label: "Historia" },
] as const;

/**
 * `scroll-mt` deja el título de la sección a la vista bajo el índice pegajoso.
 * En el inspector los bloques traen rótulos de 12 px; aquí cada uno tiene su
 * hoja y su `h3` es el título de ella, del mismo tamaño que `PanelTitle`.
 */
const SECCION = "flex scroll-mt-16 flex-col gap-5 [&_h3]:text-tf-lede [&_h3]:text-foreground";

function IndiceDeSecciones() {
  return (
    <nav
      aria-label="Secciones de la ficha"
      className="border-divider bg-background sticky top-0 z-10 -mx-4 flex [scrollbar-width:none] gap-1 overflow-x-auto border-b px-2 py-1.5 md:-mx-6 md:px-4"
    >
      {SECCIONES.map((seccion) => (
        <a
          key={seccion.id}
          href={`#${seccion.id}`}
          className="text-tf-body text-muted-foreground hover:bg-secondary hover:text-foreground flex-none rounded-md px-2 py-1.5 font-medium transition-colors"
        >
          {seccion.label}
        </a>
      ))}
    </nav>
  );
}

/**
 * El contenido de la ficha completa: todo a la vez, sin pestañas.
 *
 * Arriba lo que decide (estado, título, órgano, acciones —abrir la
 * oportunidad, el dossier—, cifras, avisos y lo que cambió desde tu última
 * visita) y el índice de secciones. Requisitos abre con «¿Cumples lo que
 * piden?» y Competencia lleva, tras la competencia esperada, tu historial con
 * el órgano y el CPV (CU-35). Debajo dos columnas: a la izquierda lo que publica
 * el expediente —el expediente en sí, sus requisitos (lotes, criterios,
 * garantías y solvencia del anuncio) y los pliegos con su ficha y el guion—;
 * a la derecha lo que TenderFlow calcula sobre él —puntuación, competencia,
 * baja, simulador y parecidos— y su historia, eventos y recursos. Por debajo
 * de ~1000 px las dos columnas se apilan.
 *
 * El asistente no tiene panel aquí desde 2026-10: «Preguntar a la IA» de la
 * cabecera abre el asistente único con este expediente, con su resumen.
 */
export function DetalleFichaCuerpo({ licitacion: l }: { licitacion: LicitacionDetail }) {
  const idTitulo = React.useId();
  const idFicha = React.useId();

  return (
    <article aria-labelledby={idTitulo} className="mx-auto flex w-full max-w-[1360px] flex-col gap-5 px-4 py-5 md:px-6">
      <header className="flex flex-col gap-4">
        <div className="flex items-start gap-4 md:gap-6">
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <FichaEstado licitacion={l} />
            <h2 id={idTitulo} className="font-display text-tf-title md:text-tf-display font-semibold text-pretty">
              {l.titulo ?? l.id_externo}
            </h2>
            <FichaOrgano licitacion={l} />
          </div>
          <FichaCota licitacion={l} />
        </div>
        {/* En móvil el enlace al portal baja a la barra fija del pie, al
            alcance del pulgar. */}
        <FichaAcciones licitacion={l} conFuente claseFuente="max-md:hidden" />
      </header>

      <FichaCifras licitacion={l} columnas={4} />
      <AvisoSinPerfil signals={l.score_signals} />
      <FichaAvisos flags={l.risk_flags} />
      <FichaNovedades licitacionId={l.id_externo} />
      <IndiceDeSecciones />

      <div className="flex flex-wrap items-start gap-5">
        <div className="flex min-w-0 flex-[999_1_560px] flex-col gap-5">
          <section id="ficha-expediente" aria-labelledby={idFicha} className={SECCION}>
            <Panel>
              <PanelTitle as="h3" id={idFicha} title="Expediente" hint="Lo que publica el órgano de contratación" />
              <FichaCalendario licitacion={l} className="mb-4" />
              <FichaCampos licitacion={l} variante="completa" />
              <FichaFuente licitacion={l} className="mt-3" />
            </Panel>
            {/* Sin adjudicatario y sin estar adjudicado no pinta nada:
                `empty:hidden` no deja un panel en blanco. */}
            <Panel className="empty:hidden">
              <FichaAdjudicatarios licitacion={l} />
            </Panel>
            <Panel className={PANEL_DE_BLOQUES}>
              <FichaDescripcion licitacion={l} />
              <div className="mt-5 [&>*:first-child]:mt-0">
                <TecnologiasBlock licitacionId={l.id_externo} />
              </div>
            </Panel>
          </section>

          <section id="ficha-requisitos" aria-label="Requisitos" className={SECCION}>
            {/* Primero si cumples, luego qué piden: es la pregunta con la que
                se llega a esta sección. */}
            <Panel>
              <FichaCumplo licitacion={l} />
            </Panel>
            <Panel>
              <PanelTitle as="h3" title="Requisitos" hint="Lotes, criterios, garantías y solvencia" />
              <FichaRequisitos licitacion={l} as="h4" />
            </Panel>
          </section>

          <section id="ficha-pliegos" aria-label="Pliegos" className={SECCION}>
            {/* Sin pliegos indexados ni enlace a la ficha del portal, el bloque
                no pinta nada: `empty:hidden` no deja un panel en blanco. */}
            <Panel className={`empty:hidden ${PANEL_DE_BLOQUES}`}>
              <DocumentosBlock licitacionId={l.id_externo} fichaUrl={l.url} />
              <CambiosPliego licitacionId={l.id_externo} />
            </Panel>
            {/* La ficha estructurada y el guion traen su propia superficie. La
                publicación oficial ya está en Requisitos: aquí, solo lo
                extraído del pliego. */}
            <TenderFactSheetPanel licitacionId={l.id_externo} conCondiciones={false} />
            <div className="[&>*:first-child]:mt-0">
              <GuionOfertaPanel licitacionId={l.id_externo} />
            </div>
          </section>
        </div>

        <div className="flex min-w-0 flex-[1_1_380px] flex-col gap-5">
          <section id="ficha-competencia" aria-label="Competencia" className={SECCION}>
            {l.score != null && (
              <Panel>
                <FichaPuntuacion licitacion={l} />
              </Panel>
            )}
            {/* Con qué se gana, antes de contra quién. */}
            <Panel>
              <FichaComoSeAdjudica licitacionId={l.id_externo} />
            </Panel>
            {/* Solo en un marco, un SDA o un contrato basado: ahí los que
                compiten son los admitidos, y va antes que la estimación. */}
            <Panel className="empty:hidden">
              <FichaMarco licitacion={l} />
            </Panel>
            <Panel>
              <CompetenciaEsperadaBlock licitacionId={l.id_externo} className="pb-0" />
            </Panel>
            <Panel>
              <FichaHistorialPropio licitacionId={l.id_externo} />
            </Panel>
            <Panel className={PANEL_DE_BLOQUES}>
              <PrediccionBajaBlock licitacionId={l.id_externo} />
              <div className="mt-5">
                <SimuladorPuntuacion licitacionId={l.id_externo} />
              </div>
            </Panel>
            <Panel>
              <FichaSimilares licitacionId={l.id_externo} importe={l.importe} />
            </Panel>
          </section>

          <section id="ficha-historia" aria-label="Historia" className={SECCION}>
            {/* Sin modificaciones publicadas ni dato del órgano no pinta nada:
                `empty:hidden` no deja un panel en blanco. */}
            <Panel className="empty:hidden">
              <FichaModificaciones licitacion={l} />
            </Panel>
            <Panel>
              <FichaEventos licitacionId={l.id_externo} />
            </Panel>
            <Panel>
              <FichaRecursos licitacionId={l.id_externo} />
            </Panel>
          </section>
        </div>
      </div>
    </article>
  );
}
