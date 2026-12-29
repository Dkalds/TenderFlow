"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { PursuitLoteBadge, loteEtiqueta, plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { ChecklistGoNoGo } from "@/components/pursuits/checklist-go-no-go";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditor } from "@/components/etiquetas/etiquetas-objeto";
import { Panel, PanelError, PanelLoading, PanelTabs, panelDePestana } from "@/components/console/panel";
import { ScrollEdgeDelProveedor, ScrollEdgeProvider, ScrollEdgeSentinel } from "@/components/layout/scroll-edge";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { useActiveOrganizationId, useOrganizationMembers } from "@/hooks/use-organization";
import { usePursuit } from "@/hooks/use-pursuits";
import { Button } from "@/components/ui/button";
import { llevarA } from "../../_lib/llevar-a";
import type { LugarPaso } from "../../_lib/salida-fase";
import { AccionesCabecera } from "./acciones-cabecera";
import { ANCLA_CAMPOS, CamposCompletos } from "./campos-completos";
import { ColumnaDatos, type Editable } from "./columna-datos";
import { DecisionComite } from "./decision-comite";
import { FichaEsqueleto } from "./ficha-esqueleto";
import { HistorialFicha } from "./historial-ficha";
import { MatrizPlegada } from "./matriz-plegada";
import { PathFases } from "./path-fases";
import { PrecargaFicha, idDeRuta } from "./precarga-ficha";
import { SalidaDeFase } from "./salida-fase";
import { PestanaDiferida, pestanasDeFicha, type TabKey } from "./secciones-diferidas";

const RevisionOferta = dynamic(() => import("./revision-oferta").then((modulo) => modulo.RevisionOferta), {
  loading: () => <PanelLoading height={140} />,
});

const TareasOferta = dynamic(() => import("./tareas-oferta").then((modulo) => modulo.TareasOferta), {
  loading: () => <PanelLoading height={56} />,
});

// El kit carga Radix Select después de pintar; el hueco conserva su ancla.
const KitPresentacionPanel = dynamic(
  () => import("@/components/pursuits/kit-presentacion").then((modulo) => modulo.KitPresentacionPanel),
  {
    loading: () => (
      <Panel id="ficha-kit" tabIndex={-1} className="outline-none">
        <PanelLoading height={160} />
      </Panel>
    ),
  },
);

// El acta y el visor del pliego añaden unos 20 KB: solo si hubo adjudicación.
const AdjudicacionDetectada = dynamic(
  () => import("@/components/pursuits/adjudicacion-detectada").then((modulo) => modulo.AdjudicacionDetectada),
  { loading: () => <PanelLoading height={140} /> },
);

/** Los paneles del Resumen a los que lleva un paso pendiente. */
const ANCLA_DE_LUGAR = { decision: "ficha-decision", contraste: "ficha-requisitos", kit: "ficha-kit" } as const;

/**
 * Ficha de la oportunidad — el checklist primero.
 *
 * La cabecera dice **en qué punto del workflow está**; el primer bloque, qué
 * pide el pliego y si la organización lo cumple (`cumple | no_cumple |
 * desconocido`, D54 del plan 2026-10), y el siguiente, qué falta para salir
 * de la fase y cuál es el único paso posible. La matriz ponderada, que en
 * producción no tenía ni una puntuación, va plegada al final
 * (`matriz-plegada.tsx`). Avanzar, decidir y apuntar la próxima acción
 * mandan cada uno su propio PATCH con `expected_version`.
 *
 * En `xl` la ficha se parte: a la izquierda lo que se trabaja, a la derecha los
 * datos y la próxima acción, fijos, con la cabecera fija y el scroll en la
 * pestaña. Por debajo, una sola columna en el orden del diseño.
 *
 * Cada paso pendiente del bloque de salida lleva a donde se completa
 * (`completar`); el formulario entero va plegado al final.
 *
 * Lo que no se ve al entrar (las otras pestañas y el editor completo) llega
 * bajo demanda (`secciones-diferidas.tsx`), y lo que solo necesita el id de la
 * URL se pide a la vez que el pursuit en vez de esperarlo (`precarga-ficha.tsx`).
 */

export function FichaOportunidad() {
  const params = useParams<{ id: string }>();
  const { data: pursuit, isPending, error, refetch } = usePursuit(params.id ?? null);
  const [tab, setTab] = React.useState<TabKey>("resumen");
  const [editando, setEditando] = React.useState<Editable | null>(null);
  const [camposAbiertos, setCamposAbiertos] = React.useState(false);
  const idUrl = idDeRuta(params.id);
  // F1.6 — el id de la oportunidad es la clave del objeto etiquetable. Mientras
  // llega el pursuit vale el de la URL, que es el mismo: la petición sale ya.
  const objetoId = pursuit ? String(pursuit.id) : idUrl != null ? String(idUrl) : "";
  const etiquetas = useEtiquetasDe("oportunidad", objetoId ? [objetoId] : []);
  // El historial guarda ids de actor; los nombres son los de la organización,
  // la misma lista que ya pide el editor de responsable. Mientras llega el
  // pursuit se piden los de la organización activa, que es con la que se
  // pregunta por él: si fuese de otra, la API responde 403.
  const organizacionActiva = useActiveOrganizationId();
  const miembros = useOrganizationMembers(pursuit?.organization_id ?? organizacionActiva);
  // Va como primer hijo del `div` raíz en las tres salidas de abajo, y eso es
  // lo que hace que React no lo desmonte al llegar el pursuit: sus consultas
  // pasan a los componentes de «Resumen» sin quedarse un instante sin
  // observador (React Query cancela la petición en vuelo de una consulta que se
  // queda sin ninguno si su `queryFn` usa el `signal`).
  const precarga = idUrl != null && (isPending || tab === "resumen") ? <PrecargaFicha pursuitId={idUrl} /> : null;

  if (isPending) {
    // El mismo esqueleto que el `loading.tsx` de la ruta: la página enseña lo
    // mismo mientras pide la oportunidad (ver `ficha-esqueleto.tsx`).
    return (
      <div className="contents">
        {precarga}
        <FichaEsqueleto />
      </div>
    );
  }

  if (error || !pursuit) {
    return (
      <div className="grid h-full place-items-center p-10">
        {precarga}
        <PanelError
          title="No se pudo abrir esta oportunidad"
          error={error}
          message={error ? undefined : "No existe o ya no está disponible."}
          onRetry={() => void refetch()}
        />
      </div>
    );
  }

  const alcance = loteEtiqueta(pursuit);
  const plazo = plazoVisual(pursuit.tender_deadline);
  const version = `${pursuit.id}:${pursuit.version}`;

  const completar = (lugar: LugarPaso) => {
    if (lugar === "oferta" || lugar === "responsable" || lugar === "proxima") {
      // El editor se abre en su celda y se lleva el foco; enfocarlo lo trae a
      // la vista si la columna de datos estaba fuera.
      setEditando(lugar);
    } else if (lugar === "campos") {
      setCamposAbiertos(true);
      // Al siguiente fotograma, con el cuerpo ya montado.
      requestAnimationFrame(() => llevarA(ANCLA_CAMPOS));
    } else {
      llevarA(ANCLA_DE_LUGAR[lugar]);
    }
  };
  const columnaDatos = <ColumnaDatos pursuit={pursuit} editando={editando} onEditar={setEditando} />;

  return (
    // Por debajo de `xl` la cabecera scrollea con el contenido: con título,
    // path y pestañas mide más que la pantalla de un móvil, y fija dejaba a la
    // pestaña una caja de scroll de ~48px. Es un bloque y no un flex para que
    // el centinela no encoja a 0px. `relative` para que los `<select>` nativos
    // ocultos de Radix y los `sr-only` del editor, que son absolutos, scrolleen
    // con la caja en vez de estirar el documento. En `xl` vuelve a ser la
    // columna de siempre: cabecera fija y scroll en la pestaña.
    <div className="relative h-full min-h-0 overflow-y-auto xl:static xl:flex xl:flex-col xl:overflow-visible">
      {precarga}
      {/* Borde de scroll propio, como `SpaceShell`: por debajo de `xl` scrollea
          esta caja y no `#main-content`, así que el centinela del marco no se
          entera. El borde va `sticky` dentro de la caja para que ella siga
          siendo la raíz del `precarga` de arriba; en `xl` no scrollea y el
          borde no aparece nunca. `PrecargaFicha` no pinta nada, así que el
          centinela sigue siendo el primer elemento de la caja. */}
      <ScrollEdgeProvider>
        <ScrollEdgeSentinel />
        <div className="pointer-events-none sticky top-0 z-30 h-0">
          <ScrollEdgeDelProveedor />
        </div>
      </ScrollEdgeProvider>
      <header className="border-divider bg-card flex-none border-b px-4 pt-3.5">
        {/* Bajo `md` las acciones van debajo del título: en la misma fila sus
            ~290px dejaban el título a una palabra por línea. */}
        <div className="flex flex-col gap-2 break-words lg:flex-row lg:items-start lg:gap-3">
          <div className="min-w-0 flex-1">
            <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
              <span className="text-muted-foreground text-tf-micro font-mono break-all">{pursuit.licitacion_id}</span>
              {/* El lote va aquí y no en el título: dos oportunidades del mismo
                  expediente comparten título y sólo el lote las separa. */}
              {alcance ? (
                <PursuitLoteBadge pursuit={pursuit} />
              ) : (
                <span className="text-muted-foreground text-tf-micro">Expediente completo</span>
              )}
              <EtiquetaChips etiquetas={etiquetas.data?.[objetoId]} />
              <EtiquetasEditor
                objetoTipo="oportunidad"
                objetoId={objetoId}
                aplicadas={etiquetas.data?.[objetoId]}
                descripcion="esta oportunidad"
              />
            </div>

            <h1 className="font-display text-tf-title max-w-[74ch] font-semibold text-pretty">
              {pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`}
            </h1>

            <p className="text-muted-foreground text-tf-body mt-1">
              {pursuit.tender_organo ?? `Referencia ${pursuit.licitacion_id}`} ·{" "}
              {pursuit.responsible_name ?? "Sin responsable"}
            </p>
            {tab === "resumen" && (
              <nav aria-label="Acciones rápidas de la oportunidad" className="mt-2 xl:hidden">
                <p className="text-tf-meta">
                  {plazo?.banda === "pasado" ? "Vencido" : "Plazo"}: {plazo?.fecha ?? "sin confirmar"}
                  {plazo?.hora && ` · ${plazo.hora} (hora peninsular)`}
                </p>
                <div className="mt-1 flex flex-wrap gap-2">
                  <Button className="min-h-11" variant="outline" onClick={() => completar("decision")}>
                    GO / NO-GO
                  </Button>
                  <Button className="min-h-11" variant="outline" onClick={() => completar("responsable")}>
                    Responsable
                  </Button>
                  <Button className="min-h-11" variant="outline" onClick={() => llevarA("ficha-entrega")}>
                    Entrega
                  </Button>
                </div>
              </nav>
            )}
          </div>

          <AccionesCabecera pursuit={pursuit} />
        </div>

        <PathFases pursuit={pursuit} className="mt-3.5" />

        <div className="mt-3">
          <PanelTabs
            label="Secciones de la oportunidad"
            idBase="ficha"
            value={tab}
            onChange={setTab}
            tabs={pestanasDeFicha(pursuit)}
          />
        </div>
      </header>

      {/* Solo en `xl` es esta la caja con scroll, y solo ahí la columna de
          datos es `sticky`: por debajo scrollea la raíz, cabecera incluida.
          Por eso el `relative` que la raíz deja en `xl:static` pasa aquí en
          `xl`: sin él, los `<select>` ocultos del editor colgaban del viewport
          y el documento medía 1356 px a 1366×768. En la raíz solo movería el
          desborde a `#main-content`. */}
      <div className="px-4 pt-4 pb-8 xl:relative xl:min-h-0 xl:flex-1 xl:overflow-y-auto">
        <div {...panelDePestana("ficha", tab)} className="rounded-md">
          {tab === "resumen" ? (
            <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
              <div className="flex min-w-0 flex-col gap-3">
                {/* Cierre asistido: sólo aparece cuando la ingesta ya conoce una
                    adjudicación de este expediente. */}
                {pursuit.adjudicacion && <AdjudicacionDetectada pursuit={pursuit} />}
                {/* D54: lo primero es qué pide el pliego y si la organización
                    lo cumple; la decisión se toma debajo, con eso delante. */}
                <ChecklistGoNoGo
                  pursuitId={pursuit.id}
                  licitacionId={pursuit.licitacion_id}
                  onAbrirPliego={() => {
                    setTab("pliego");
                    // El enlace desaparece con la pestaña: el foco va a la
                    // pestaña de destino en vez de caer al `body`.
                    requestAnimationFrame(() => document.getElementById("ficha-tab-pliego")?.focus());
                  }}
                />
                <SalidaDeFase pursuit={pursuit} onCompletar={completar} />
                <div id="ficha-entrega" tabIndex={-1}>
                  <RevisionOferta key={pursuit.id} pursuit={pursuit} />
                </div>
                <DecisionComite key={version} pursuit={pursuit} />
              </div>

              {columnaDatos}

              {/* El trabajo de la oferta, lo que ha pasado y, plegados, la
                  matriz ponderada y el formulario entero. */}
              <div className="flex min-w-0 flex-col gap-3 xl:col-start-1">
                <TareasOferta key={pursuit.id} pursuitId={pursuit.id} organizationId={pursuit.organization_id} />
                <KitPresentacionPanel pursuitId={pursuit.id} organizationId={pursuit.organization_id} />
                <HistorialFicha pursuit={pursuit} miembros={miembros.data ?? []} />
                <MatrizPlegada pursuit={pursuit} />
                <CamposCompletos pursuit={pursuit} abierto={camposAbiertos} onAlternar={setCamposAbiertos} />
              </div>
            </div>
          ) : tab === "pliego" || tab === "precio" ? (
            <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
              <div className="min-w-0">
                <PestanaDiferida tab={tab} pursuit={pursuit} />
              </div>
              {columnaDatos}
            </div>
          ) : (
            <PestanaDiferida tab={tab} pursuit={pursuit} />
          )}
        </div>
      </div>
    </div>
  );
}
