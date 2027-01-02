"use client";

import * as React from "react";
import { AvisoSinPerfil } from "@/components/aviso-sin-perfil";
import { CompetenciaEsperadaBlock } from "@/components/competencia-esperada";
import { Panel, PanelTitle, SUPERFICIE_PANEL } from "@/components/console/panel";
import { DocumentosBlock } from "@/components/documentos-block";
import {
  ANCLA_GUION,
  FichaAcciones,
  FichaAvisos,
  FichaCota,
  FichaEstado,
  FichaOrgano,
} from "@/components/ficha/ficha-cabecera";
import { FichaCifras } from "@/components/ficha/ficha-cifras";
import { FichaAdjudicatarios } from "@/components/ficha/ficha-adjudicatarios";
import { FichaLicitadores } from "@/components/ficha/ficha-licitadores";
import { FichaCumplo } from "@/components/ficha/ficha-cumplo";
import { FichaHistorialPropio } from "@/components/ficha/ficha-historial-propio";
import { FichaMarco } from "@/components/ficha/ficha-marco";
import { FichaModificaciones } from "@/components/ficha/ficha-modificaciones";
import { FichaNovedades } from "@/components/ficha/ficha-novedades";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { FichaSimilares } from "@/components/ficha/ficha-similares";
import { FichaCampos } from "@/components/ficha/ficha-campos";
import {
  APARTADOS_DE_FICHA,
  FichaCronologia,
  FichaDescripcion,
  FichaFuente,
  FichaPuntuacion,
  SIN_MARGEN_PROPIO,
  TITULOS_DE_SECCION,
} from "@/components/ficha/ficha-secciones";
import { CambiosPliego } from "@/components/pliego/cambios-pliego";
import { GuionOfertaPanel } from "@/components/pliego/guion-oferta";
import { SimuladorPuntuacion } from "@/components/pliego/simulador-puntuacion";
import { PrediccionBajaBlock } from "@/components/prediccion-baja";
import { TecnologiasBlock } from "@/components/tecnologias-block";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { cn } from "@/lib/utils";

/** `scroll-mt` deja el título de la sección a la vista bajo el índice pegajoso. */
const SECCION = cn("scroll-mt-16", TITULOS_DE_SECCION);

/** Dos columnas que por debajo de ~1000 px se apilan, y dentro de cada una sus paneles. */
const BANDA = "flex flex-wrap items-start gap-5";
const PRINCIPAL = "flex min-w-0 flex-[999_1_560px] flex-col gap-5";
const LATERAL = "flex min-w-0 flex-[1_1_380px] flex-col gap-5";

function IndiceDeSecciones() {
  return (
    <nav
      aria-label="Secciones de la ficha"
      className="border-divider bg-background sticky top-0 z-10 -mx-4 flex [scrollbar-width:none] gap-1 overflow-x-auto border-b px-2 py-1.5 md:-mx-6 md:px-4"
    >
      {APARTADOS_DE_FICHA.map(({ key, label }) => (
        <a
          key={key}
          href={`#ficha-${key}`}
          className="text-tf-body text-muted-foreground hover:bg-secondary hover:text-foreground flex-none rounded-md px-2 py-1.5 font-medium transition-colors"
        >
          {label}
        </a>
      ))}
    </nav>
  );
}

/**
 * El contenido de la ficha completa: todo a la vez, sin pestañas.
 *
 * Arriba lo que decide (estado, título, órgano, acciones —abrir la oportunidad,
 * el guion, el dossier—, cifras, avisos y lo que cambió desde tu última visita)
 * y el índice. Sus secciones son las pestañas del inspector, con los mismos
 * nombres y en el mismo orden, también cuando las columnas se apilan:
 *
 * - **Resumen**, a todo el ancho: la puntuación junto a la cronología y, debajo,
 *   lo que publica el anuncio con las modificaciones y las tecnologías.
 * - **Requisitos** y **Guion** en la columna principal: qué piden y qué cubrir.
 * - **Competencia** y **Documentos** en la lateral: contra quién, y los ficheros.
 *
 * El asistente no tiene panel aquí desde 2026-10: «Preguntar a la IA» de la
 * cabecera abre el asistente único con este expediente, con su resumen.
 */
export function DetalleFichaCuerpo({ licitacion: l }: { licitacion: LicitacionDetail }) {
  const idTitulo = React.useId();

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

      {/* Los paneles con `empty:hidden` son de bloques que se callan cuando no
          tienen nada que decir: sin él quedaría una hoja en blanco. */}
      <section id="ficha-resumen" aria-label="Resumen" className={cn(SECCION, "flex flex-col gap-5")}>
        {/* Banda propia: apilada, la cronología sigue a la puntuación en vez de
            quedar bajo los datos básicos. Sin puntuación ni adjudicatarios la
            columna principal se quita y la cronología ocupa el ancho. */}
        <div className={cn(BANDA, "items-stretch")}>
          <div className={cn(PRINCIPAL, "not-has-[>*>*]:hidden [&>*:last-child]:grow")}>
            <Panel className="empty:hidden">
              <FichaAdjudicatarios licitacion={l} />
            </Panel>
            <Panel className="empty:hidden">
              <FichaLicitadores licitacion={l} />
            </Panel>
            <Panel className="empty:hidden">
              <FichaPuntuacion licitacion={l} />
            </Panel>
          </div>
          <Panel className="min-w-0 flex-[1_1_380px]">
            <FichaCronologia licitacion={l} />
          </Panel>
        </div>
        <div className={BANDA}>
          <div className={PRINCIPAL}>
            <Panel>
              <PanelTitle as="h3" title="Lo esencial" hint="Lo que publica el órgano de contratación" />
              <FichaCampos licitacion={l} variante="completa" />
              <FichaFuente licitacion={l} className="mt-3" />
            </Panel>
            <Panel>
              <FichaDescripcion licitacion={l} />
            </Panel>
          </div>
          <div className={LATERAL}>
            <Panel className="empty:hidden">
              <FichaModificaciones licitacion={l} />
            </Panel>
            <Panel className={SIN_MARGEN_PROPIO}>
              <TecnologiasBlock licitacionId={l.id_externo} />
            </Panel>
          </div>
        </div>
      </section>

      <div className={BANDA}>
        <div className={PRINCIPAL}>
          <section id="ficha-requisitos" aria-label="Requisitos" className={cn(SECCION, "flex flex-col gap-5")}>
            {/* Primero si cumples, luego qué piden: es la pregunta con la que
                se llega a esta sección. */}
            <Panel>
              <FichaCumplo licitacion={l} />
            </Panel>
            <FichaRequisitos licitacion={l} variante="completa" />
          </section>

          <section id={ANCLA_GUION} aria-label="Guion" className={SECCION}>
            <GuionOfertaPanel licitacionId={l.id_externo} className={cn(SUPERFICIE_PANEL, "px-4 py-4 md:px-5")} />
          </section>
        </div>

        <div className={LATERAL}>
          <section id="ficha-competencia" aria-label="Competencia" className={cn(SECCION, "flex flex-col gap-5")}>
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
            <Panel className={SIN_MARGEN_PROPIO}>
              <PrediccionBajaBlock licitacionId={l.id_externo} />
              <div className="mt-5">
                <SimuladorPuntuacion licitacionId={l.id_externo} />
              </div>
            </Panel>
            <Panel>
              <FichaSimilares licitacionId={l.id_externo} importe={l.importe} />
            </Panel>
          </section>

          <section id="ficha-documentos" aria-label="Documentos" className={SECCION}>
            <Panel className={SIN_MARGEN_PROPIO}>
              <DocumentosBlock licitacionId={l.id_externo} fichaUrl={l.url} />
              <CambiosPliego licitacionId={l.id_externo} />
            </Panel>
          </section>
        </div>
      </div>
    </article>
  );
}
