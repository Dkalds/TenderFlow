"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { useQueryState } from "nuqs";
import { EnlaceIr, PanelError } from "@/components/console/panel";
import { panelDePestana } from "@/components/console/panel-tabs";
import { usePursuit, type Pursuit } from "@/hooks/use-pursuits";
import { useTituloPestana } from "@/hooks/use-titulo-pestana";
import { memoriaDeDibujo } from "@/hooks/use-valores-animados";
import { separarFormula } from "@/lib/formula-titulo";
import { cuandoEste, llevarA } from "@/lib/llevar-a";
import { useSalidaFase } from "../../_hooks/use-salida-fase";
import type { LugarPaso } from "../../_lib/salida-fase";
import { ANCLA_TAREAS, lugarDe, type Vista } from "../_lib/vistas";
import { BarraFicha, ID_CONVERSACION } from "./barra-ficha";
import { DialogosFicha } from "./dialogos-ficha";
import { FichaProvider, type Dialogo, type Fila } from "./ficha-contexto";
import { FichaEsqueleto, VistaEsqueleto } from "./ficha-esqueleto";
import { PrecargaFicha, idDeRuta } from "./precarga-ficha";
import { VistaResumen } from "./vista-resumen";

const cargando = () => <VistaEsqueleto />;

// La ficha abre en Resumen: las otras cuatro llegan al abrirlas.
const VISTA: Record<Vista, React.ComponentType> = {
  resumen: VistaResumen,
  encaje: dynamic(() => import("./vista-encaje").then((modulo) => modulo.VistaEncaje), { loading: cargando }),
  precio: dynamic(() => import("./vista-precio").then((modulo) => modulo.VistaPrecio), { loading: cargando }),
  oferta: dynamic(() => import("./vista-oferta").then((modulo) => modulo.VistaOferta), { loading: cargando }),
  expediente: dynamic(() => import("./vista-expediente").then((modulo) => modulo.VistaExpediente), {
    loading: cargando,
  }),
};

const PanelConversacion = dynamic(() => import("./panel-conversacion").then((modulo) => modulo.PanelConversacion), {
  ssr: false,
});

/** El bloque al que lleva cada paso que no se resuelve en un diálogo. */
const ANCLA_DE_LUGAR = {
  decision: ["resumen", "ficha-decision"],
  contraste: ["encaje", "ficha-requisitos"],
  kit: ["oferta", "ficha-kit"],
  entrega: ["oferta", "ficha-entrega"],
} as const;

/** La oportunidad ya leída: la barra, la vista abierta y lo que se abre encima. */
function Ficha({ pursuit, tab, onTab }: { pursuit: Pursuit; tab: string | null; onTab: (tab: Vista | null) => void }) {
  const lugar = lugarDe(tab);
  const salida = useSalidaFase(pursuit);
  const [dialogo, setDialogo] = React.useState<Dialogo | null>(null);
  const [conversando, setConversando] = React.useState(false);
  // Solo se monta en el navegador, con la oportunidad ya leída: aquí hay `window`.
  const [abiertas, setAbiertas] = React.useState<Record<Fila, boolean>>(() => ({
    tareas: window.location.hash === `#${ANCLA_TAREAS}`,
    entrega: false,
    documento: false,
  }));
  const [rio] = React.useState(memoriaDeDibujo);
  const { vista } = lugar;

  const alternar = (fila: Fila, abierta: boolean) => setAbiertas((antes) => ({ ...antes, [fila]: abierta }));
  const irA = (destino: Vista, ancla?: string) => {
    onTab(destino);
    // Sin bloque al que ir, a su pestaña: el enlace que se pulsó se va con la vista vieja.
    if (ancla) cuandoEste(`#${ancla}`, llevarA);
    else cuandoEste(`#ficha-tab-${destino}`, (pestana) => pestana.focus());
  };
  const completar = (destino: LugarPaso) => {
    if (destino === "oferta" || destino === "responsable" || destino === "campos") {
      setDialogo(destino);
    } else if (destino === "proxima") {
      alternar("tareas", true);
      onTab("resumen");
      cuandoEste(`#${ANCLA_TAREAS} form input`, llevarA);
    } else {
      if (destino === "entrega") alternar("entrega", true);
      const [donde, ancla] = ANCLA_DE_LUGAR[destino];
      irA(donde, ancla);
    }
  };
  const cerrarConversacion = () => {
    setConversando(false);
    if (lugar.conversacion) onTab(null);
  };

  const Contenido = VISTA[vista];
  return (
    <FichaProvider value={{ pursuit, vista, irA, abrir: setDialogo, completar, salida, abiertas, alternar, rio }}>
      <BarraFicha onConversacion={() => setConversando(true)} />
      <div {...panelDePestana("ficha", vista)} className="focus-visible:-outline-offset-2">
        <Contenido />
      </div>
      <DialogosFicha dialogo={dialogo} onCerrar={() => setDialogo(null)} />
      {conversando || lugar.conversacion ? (
        <PanelConversacion pursuit={pursuit} volverA={ID_CONVERSACION} onCerrar={cerrarConversacion} />
      ) : null}
    </FichaProvider>
  );
}

/**
 * La ficha de una oportunidad: cinco vistas, una pregunta cada una, y en las
 * cinco lo mismo arriba y lo mismo abajo.
 *
 * Arriba, la escena (`escena.tsx`): qué pasa, dicho en dos líneas, y el río que
 * lo enseña. Abajo, el detalle con el que se trabaja. La barra no se va al bajar
 * y dice cómo está cada vista sin abrirla. La conversación y los diálogos se
 * abren encima de la que haya.
 *
 * `?tab=` enlaza la vista y sobrevive a una recarga; los valores de antes siguen
 * llevando a donde está ahora lo que enlazaban (`_lib/vistas.ts`).
 */
export function FichaOportunidad() {
  const params = useParams<{ id: string }>();
  const { data: pursuit, isPending, error, refetch } = usePursuit(params.id ?? null);
  const [tab, setTab] = useQueryState("tab", { history: "replace" });
  const raiz = React.useRef<HTMLDivElement>(null);
  const idUrl = idDeRuta(params.id);
  useTituloPestana(
    pursuit?.tender_title ? `${separarFormula(pursuit.tender_title).resto} · ${pursuit.licitacion_id}` : null,
  );
  // Va como primer hijo del `div` raíz en las tres salidas de abajo, y eso es
  // lo que hace que React no lo desmonte al llegar el pursuit: sus consultas
  // pasan a los componentes de «Resumen» sin quedarse un instante sin
  // observador (React Query cancela la petición en vuelo de una consulta que se
  // queda sin ninguno si su `queryFn` usa el `signal`).
  const precarga =
    idUrl != null && (isPending || lugarDe(tab).vista === "resumen") ? <PrecargaFicha pursuitId={idUrl} /> : null;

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

  return (
    // `relative` para que los `<select>` nativos ocultos de Radix y los
    // `sr-only`, que son absolutos, scrolleen con la caja en vez de estirar el
    // documento. `scroll-pt`: lo que tapa la barra pegada arriba.
    <div ref={raiz} className="relative h-full scroll-pt-28 overflow-y-auto lg:scroll-pt-16">
      {precarga}
      {error ? (
        <PanelError
          variant="inline"
          title="No se pudo actualizar: lo que ves puede ser antiguo"
          error={error}
          onRetry={() => void refetch()}
          className="px-4 md:px-6"
        />
      ) : null}
      <Ficha
        key={pursuit.id}
        pursuit={pursuit}
        tab={tab}
        onTab={(destino) => {
          void setTab(destino);
          // Cada vista se lee desde arriba.
          if (destino && destino !== lugarDe(tab).vista) raiz.current?.scrollTo?.({ top: 0 });
        }}
      />
    </div>
  );
}
