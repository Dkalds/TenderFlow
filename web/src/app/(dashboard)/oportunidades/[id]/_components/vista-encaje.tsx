"use client";

import * as React from "react";
import { Panel, PanelEmpty, PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { SociosUte } from "@/components/competitors/socios-ute";
import { ExtraerPliegoBoton } from "@/components/ficha/ficha-oportunidad";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { filasContrastables } from "@/components/ficha/requisitos-datos";
import { useLecturaDelPliego } from "@/components/ficha/use-lectura-del-pliego";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { PanelEsqueleto } from "@/components/pursuits/panel-esqueleto";
import { PreguntasOrganoPanel } from "@/components/pursuits/preguntas-organo";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import { useCondicionesOficiales } from "@/hooks/use-condiciones-oficiales";
import { useLicitacion } from "@/hooks/use-licitacion";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { useFactSheetDocumentos, useTenderFactSheetExtraction } from "@/hooks/use-tender-fact-sheet";
import type { EvidenceRef } from "@/lib/api-types";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { llevarA } from "@/lib/llevar-a";
import { cn } from "@/lib/utils";
import { pliegoLeido } from "../_lib/conclusion-requisitos";
import { familiasDe, fraseDeEncaje, VEREDICTO, type Requisito } from "../_lib/encaje";
import { HILO, perfilDe } from "../_lib/rio-ficha";
import { DibujoPuentes, PuentesEnVertical } from "./dibujo-puentes";
import { DOS_COLUMNAS, Detalle, Escena } from "./escena";
import { useFicha } from "./ficha-contexto";
import { FilaPlegable } from "./fila-plegable";
import { DetalleRequisito, Procedencia, TablaEncaje } from "./tabla-encaje";

const CAUCE = perfilDe(() => 30);
const SIN_AGUA = perfilDe(() => HILO);
/** A donde lleva «Ver requisitos» desde el Resumen. */
const ANCLA = "ficha-requisitos";

function Socios({ licitacion, falta }: { licitacion: LicitacionDetail; falta: boolean }) {
  // Sin nada que cubrir, está a mano pero no se pide.
  const [abierta, setAbierta] = React.useState(falta);
  return (
    <div className={cn(SUPERFICIE_PANEL, "min-w-0")}>
      <FilaPlegable
        titulo="Con quién ir en UTE"
        abierta={abierta}
        onAlternar={setAbierta}
        accion={<GlosarioHint termino="ute" />}
      >
        <SociosUte cpv={licitacion.cpv} ccaa={licitacion.ccaa} />
      </FilaPlegable>
    </div>
  );
}

/** Qué pide el pliego y qué tienes tú de ello: cada requisito es un puente. */
export function VistaEncaje() {
  const { pursuit } = useFicha();
  const { licitacion_id: licitacionId } = pursuit;
  const { data: contraste, isPending, error, refetch } = usePursuitChecklist(pursuit.id);
  const lectura = useTenderFactSheetExtraction(licitacionId);
  const { hechos } = useLecturaDelPliego(licitacionId);
  const anuncio = useCondicionesOficiales(licitacionId).data;
  const expediente = useLicitacion(licitacionId);
  const documentos = useFactSheetDocumentos(licitacionId).data?.items ?? [];
  const lateral = useMediaQuery("(min-width: 80rem)");
  const movil = !useMediaQuery("(min-width: 48rem)");
  const [elegida, setElegida] = React.useState<string | null>(null);
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);

  const familias = familiasDe(contraste, filasContrastables({ ambitos: anuncio?.ambitos ?? null, hechos }));
  const requisitos = familias.flatMap((familia) => familia.requisitos);
  const hay = requisitos.length > 0;
  // Con sitio al lado siempre hay uno abierto: de entrada, el primero que pide algo.
  const elegido =
    requisitos.find(({ clave }) => clave === elegida) ??
    (lateral
      ? (requisitos.find(({ veredicto }) => veredicto === "no_cumple") ??
        requisitos.find(({ veredicto }) => veredicto === "desconocido") ??
        requisitos[0])
      : undefined);
  const elegir = (clave: string) => setElegida(clave === elegida && !lateral ? null : clave);
  const enElRio = (clave: string) => {
    setElegida(clave);
    // El detalle se abre en su fila, que puede quedar fuera de la pantalla.
    if (!lateral) llevarA(`requisito-${clave}`);
  };

  const docsPorId = new Map(documentos.map((doc) => [doc.id, doc]));
  const docDeLaCita = cita ? docsPorId.get(cita.documento_id) : undefined;
  const detalle = (requisito: Requisito) => (
    <DetalleRequisito requisito={requisito} documentos={docsPorId} verCita={setCita} />
  );
  const comun = { familias, elegido: elegido?.clave };
  const licitacion = expediente.data as LicitacionDetail | undefined;
  const sinLeer = contraste != null && !pliegoLeido(contraste.ficha_estado);

  return (
    <>
      <Escena
        frase={fraseDeEncaje(contraste, lectura.isStarting || lectura.running)}
        acciones={sinLeer && !hay ? <ExtraerPliegoBoton licitacionId={licitacionId} /> : undefined}
        perfil={hay ? CAUCE : SIN_AGUA}
        dibujo={hay ? <DibujoPuentes {...comun} elegir={enElRio} /> : null}
        estrecho={
          hay && contraste ? (
            <>
              <PuentesEnVertical id={ANCLA} {...comun} elegir={elegir}>
                {(requisito) => <div className={cn(SUPERFICIE_PANEL, "p-3.5")}>{detalle(requisito)}</div>}
              </PuentesEnVertical>
              <p className="text-tf-meta text-rail-muted px-4 pb-4 text-pretty">
                <Procedencia contraste={contraste} />
              </p>
            </>
          ) : null
        }
      />
      <Detalle>
        {isPending ? (
          <PanelEsqueleto filas={6} />
        ) : !contraste ? (
          <Panel id={ANCLA} tabIndex={-1} className="outline-none">
            <PanelError
              variant="inline"
              title="No se pudo contrastar el pliego con tu capacidad"
              error={error}
              message={error ? undefined : "No hay respuesta que enseñar. Vuelve a intentarlo."}
              onRetry={() => void refetch()}
            />
          </Panel>
        ) : !hay ? (
          // Sin leer, lo dicen la frase de arriba y su botón.
          sinLeer ? null : (
            <Panel>
              <PanelEmpty
                size="linea"
                title="El pliego no trae requisitos que comparar"
                hint="Se ha leído, pero no dice qué solvencia, certificaciones ni equipo pide: lo que falta es el pliego, no tu perfil."
              />
            </Panel>
          )
        ) : movil ? null : (
          <div className={DOS_COLUMNAS}>
            <TablaEncaje id={ANCLA} {...comun} contraste={contraste} elegir={elegir} lateral={lateral}>
              {detalle}
            </TablaEncaje>
            {lateral && elegido ? (
              // Pegado bajo la barra: con veinte requisitos, el elegido no se pierde al bajar.
              <section
                aria-label="Requisito elegido"
                aria-live="polite"
                className={cn(SUPERFICIE_PANEL, "sticky top-18 min-w-0 px-5 py-4")}
              >
                <h2 className="text-tf-lede font-display font-semibold wrap-anywhere">{elegido.item.requisito}</h2>
                <p className="text-tf-meta text-muted-foreground mt-1 mb-3">
                  {elegido.familia} · {VEREDICTO[elegido.veredicto]}
                </p>
                {detalle(elegido)}
              </section>
            ) : null}
          </div>
        )}
        <div className={DOS_COLUMNAS}>
          <div id="ficha-preguntas" tabIndex={-1} className="min-w-0 outline-none">
            <PreguntasOrganoPanel pursuitId={pursuit.id} licitacionId={licitacionId} />
          </div>
          {licitacion && contraste ? <Socios licitacion={licitacion} falta={contraste.no_cumple > 0} /> : null}
        </div>
        {expediente.isPending ? (
          <PanelEsqueleto />
        ) : !licitacion ? (
          <PanelError
            title="No se pudo cargar lo que pide el pliego"
            error={expediente.error}
            onRetry={() => void expediente.refetch()}
          />
        ) : (
          <div id={contraste && !hay ? ANCLA : undefined} tabIndex={-1} className="outline-none">
            {/* El mismo GET que tipa /detalle: ver `ficha-flotante.tsx`. */}
            <FichaRequisitos
              licitacion={licitacion}
              variante="completa"
              sinContrastados
              bloques={["fuentes", "presentarte", "contrato"]}
            />
          </div>
        )}
      </Detalle>
      {/* Montado solo con una cita abierta: cerrado no pide nada. */}
      {cita ? (
        <PaginaPliegoDialog
          licitacionId={licitacionId}
          cita={cita}
          nombreDocumento={docDeLaCita ? (docDeLaCita.filename ?? docDeLaCita.tipo) : null}
          onClose={() => setCita(null)}
        />
      ) : null}
    </>
  );
}
