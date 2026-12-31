"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { parseAsStringLiteral, useQueryState } from "nuqs";
import { EnlaceIr, Panel, PanelError, PanelLoading, panelDePestana } from "@/components/console/panel";
import { ScrollEdgeDelProveedor, ScrollEdgeProvider, ScrollEdgeSentinel } from "@/components/layout/scroll-edge";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { useActiveOrganizationId, useOrganizationMembers } from "@/hooks/use-organization";
import { esTerminal, usePursuit } from "@/hooks/use-pursuits";
import { useTituloPestana } from "@/hooks/use-titulo-pestana";
import { separarFormula } from "@/lib/formula-titulo";
import { llevarA } from "@/lib/llevar-a";
import { cn } from "@/lib/utils";
import type { LugarPaso } from "../../_lib/salida-fase";
import { ANCLA_CAMPOS, CamposCompletos } from "./campos-completos";
import { ColumnaDatos, type Editable } from "./columna-datos";
import { DecisionComite } from "./decision-comite";
import { FichaCabecera } from "./ficha-cabecera";
import { FichaEsqueleto } from "./ficha-esqueleto";
import { FilasPlegables, Tramo } from "./fila-plegable";
import { HistorialFicha } from "./historial-ficha";
import { MatrizPlegada } from "./matriz-plegada";
import { PrecargaFicha, idDeRuta } from "./precarga-ficha";
import { PreparacionCerrada, QueToca } from "./que-toca";
import { PESTANAS, PestanaDiferida } from "./secciones-diferidas";

const RevisionOferta = dynamic(() => import("./revision-oferta").then((modulo) => modulo.RevisionOferta), {
  loading: () => <PanelLoading height={56} />,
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
const ANCLA_DE_LUGAR = {
  decision: "ficha-decision",
  contraste: "ficha-requisitos",
  kit: "ficha-kit",
} as const;

/** `?tab=`: la pestaña se enlaza y sobrevive a una recarga; sin valor, o con uno que no existe, «Resumen». */
const PESTANA_EN_URL = parseAsStringLiteral(PESTANAS).withDefault("resumen").withOptions({ history: "replace" });

const REJILLA = "grid items-start gap-x-6 gap-y-5 xl:grid-cols-[minmax(0,1fr)_340px]";

/**
 * Ficha de la oportunidad, en tres preguntas: dónde está, qué toca y cuánto
 * vale.
 *
 * La cabecera dice **en qué punto del workflow está** (`ficha-cabecera.tsx`);
 * el primer tramo, qué pide el pliego y si la organización lo cumple, qué falta
 * para salir de la fase y la decisión (`que-toca.tsx`); la columna de datos,
 * cuánto vale y para cuándo. Debajo, preparar la oferta, y al final el
 * historial y lo que se usa de vez en cuando, plegado. Avanzar, decidir y
 * apuntar la próxima acción mandan cada uno su propio PATCH con
 * `expected_version`.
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
  const [tab, setTab] = useQueryState("tab", PESTANA_EN_URL);
  const [editando, setEditando] = React.useState<Editable | null>(null);
  const [camposAbiertos, setCamposAbiertos] = React.useState(false);
  const [entregaAbierta, setEntregaAbierta] = React.useState(false);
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
  useTituloPestana(
    pursuit?.tender_title ? `${separarFormula(pursuit.tender_title).resto} · ${pursuit.licitacion_id}` : null,
  );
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

  // Solo sin datos: una relectura que falla no puede tirar la ficha, con lo que
  // haya a medio escribir en ella.
  if (!pursuit) {
    return (
      <div className="grid h-full place-items-center p-10">
        {precarga}
        <h1 className="sr-only">Oportunidad</h1>
        <PanelError
          title="No se pudo abrir esta oportunidad"
          error={error}
          message={error ? undefined : "No existe o ya no está disponible."}
          onRetry={() => void refetch()}
          action={<EnlaceIr href="/oportunidades">Volver a Oportunidades</EnlaceIr>}
        />
      </div>
    );
  }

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
    } else if (lugar === "entrega") {
      setEntregaAbierta(true);
      requestAnimationFrame(() => llevarA("ficha-entrega"));
    } else {
      llevarA(ANCLA_DE_LUGAR[lugar]);
    }
  };
  const abrirPliego = () => {
    void setTab("pliego");
    // El enlace desaparece con la pestaña: el foco va a la pestaña de destino
    // en vez de caer al `body`.
    requestAnimationFrame(() => document.getElementById("ficha-tab-pliego")?.focus());
  };
  const cerrada = esTerminal(pursuit.status);
  const columnaDatos = <ColumnaDatos pursuit={pursuit} editando={editando} onEditar={setEditando} />;
  const kit = <KitPresentacionPanel pursuitId={pursuit.id} organizationId={pursuit.organization_id} />;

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
      <FichaCabecera
        pursuit={pursuit}
        objetoId={objetoId}
        etiquetas={etiquetas.data}
        tab={tab}
        onTab={(destino) => void setTab(destino)}
        onCompletar={completar}
        onEntrega={() => completar("entrega")}
      />

      {/* Solo en `xl` es esta la caja con scroll, y solo ahí la columna de
          datos es `sticky`: por debajo scrollea la raíz, cabecera incluida.
          Por eso el `relative` que la raíz deja en `xl:static` pasa aquí en
          `xl`: sin él, los `<select>` ocultos del editor colgaban del viewport
          y el documento medía 1356 px a 1366×768. En la raíz solo movería el
          desborde a `#main-content`. */}
      <div className="px-4 pt-5 pb-10 md:px-6 xl:relative xl:min-h-0 xl:flex-1 xl:overflow-y-auto">
        {error ? (
          <PanelError
            variant="inline"
            title="No se pudo actualizar: lo que ves puede ser antiguo"
            error={error}
            onRetry={() => void refetch()}
            className="pt-0 pb-5"
          />
        ) : null}
        <div {...panelDePestana("ficha", tab)} className="rounded-md">
          {tab === "resumen" ? (
            <div className={cn(REJILLA, "gap-y-8")}>
              {/* Qué toca. Sin titular propio: lo es el de la salida de fase. */}
              <div className="flex min-w-0 flex-col gap-3">
                {/* Cierre asistido: sólo aparece cuando la ingesta ya conoce una
                    adjudicación de este expediente. */}
                {pursuit.adjudicacion && <AdjudicacionDetectada pursuit={pursuit} />}
                <QueToca pursuit={pursuit} onCompletar={completar} onAbrirPliego={abrirPliego} />
                <DecisionComite key={version} pursuit={pursuit} />
              </div>

              {columnaDatos}

              <div className="flex min-w-0 flex-col gap-8 xl:col-start-1">
                <Tramo titulo={cerrada ? "Cómo se preparó la oferta" : "Preparar la oferta"}>
                  {cerrada ? null : kit}
                  <FilasPlegables>
                    {cerrada ? (
                      <PreparacionCerrada pursuit={pursuit} onAbrirPliego={abrirPliego}>
                        {kit}
                      </PreparacionCerrada>
                    ) : null}
                    <TareasOferta key={pursuit.id} pursuitId={pursuit.id} organizationId={pursuit.organization_id} />
                    <div id="ficha-entrega" tabIndex={-1} className="outline-none">
                      <RevisionOferta
                        key={pursuit.id}
                        pursuit={pursuit}
                        abierta={entregaAbierta}
                        onAlternar={setEntregaAbierta}
                      />
                    </div>
                  </FilasPlegables>
                </Tramo>
                <Tramo titulo="Historial y ajustes">
                  <FilasPlegables>
                    <HistorialFicha pursuit={pursuit} miembros={miembros.data ?? []} />
                    <MatrizPlegada pursuit={pursuit} />
                    <CamposCompletos pursuit={pursuit} abierto={camposAbiertos} onAlternar={setCamposAbiertos} />
                  </FilasPlegables>
                </Tramo>
              </div>
            </div>
          ) : tab === "pliego" || tab === "precio" ? (
            <div className={REJILLA}>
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
