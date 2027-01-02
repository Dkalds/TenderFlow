"use client";

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { CampanaDiferida } from "@/components/layout/menus-diferidos";
import { BotonBuscar } from "@/components/layout/scope-barras";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { useHidratado } from "@/hooks/use-hidratado";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { VISTAS_FUSIONADAS } from "@/lib/space-views";
import { useUiStore } from "@/lib/ui-store";
import { CargandoMercado, FalloMercado } from "./_components/estados";
import type { PropsVista } from "./_components/piezas";
import { SelectorTecnologia } from "./_components/selector-tecnologia";
import { useMercado, useTecnologia } from "./_hooks/use-mercado";

/**
 * Mercado: qué compra el sector público en tecnología, en un año y contra el anterior.
 *
 * Una sola pregunta —qué tecnología— manda en las tres pestañas, y va en la cabecera.
 * No lleva barra de ámbito (`console-frame.tsx`): un año cerrado no se filtra por fechas
 * ni por importe, y cada panel enlaza a Licitaciones, que es donde se filtra.
 */
const VISTAS: Record<string, React.ComponentType<PropsVista>> = {
  panorama: dynamic(() => import("./_components/panorama").then((m) => m.Panorama), {
    ssr: false,
    loading: CargandoMercado,
  }),
  tecnologias: dynamic(() => import("./_components/tecnologias").then((m) => m.Tecnologias), {
    ssr: false,
    loading: CargandoMercado,
  }),
  territorio: dynamic(() => import("./_components/territorio").then((m) => m.Territorio), {
    ssr: false,
    loading: CargandoMercado,
  }),
};

const ESPACIO = CONSOLE_SPACES.find((space) => space.key === "mercado")!;
const FUSIONADAS = new Map((VISTAS_FUSIONADAS.mercado ?? []).map((vista) => [vista.key, vista.en]));

export default function MercadoPage() {
  const enlace = useSearchParams();
  const pedida = enlace.get("vista") ?? "";
  const { view, setView } = useSpaceView(ESPACIO);
  const vista = FUSIONADAS.get(pedida) ?? view;
  const Contenido = VISTAS[vista];

  const consulta = useMercado();
  // El HTML del servidor no trae los datos, y al hidratar pueden estar ya en caché.
  const mercado = useHidratado() ? consulta.data : undefined;
  const { ambito, elegir } = useTecnologia(mercado?.ambitos);
  const [ccaa, setCcaa] = useState(enlace.get("ccaa"));
  const buscar = useUiStore((s) => s.setCommandOpen);

  return (
    <SpaceShell
      marco
      spaceKey="mercado"
      view={vista}
      onViewChange={setView}
      actions={
        <>
          <SelectorTecnologia ambitos={mercado?.ambitos ?? []} elegido={ambito} onElegir={elegir} />
          <BotonBuscar onSearch={() => buscar(true)} className="w-40 md:h-9" />
          <span className="max-md:hidden">
            <CampanaDiferida />
          </span>
        </>
      }
    >
      {mercado && ambito ? (
        <Contenido
          mercado={mercado}
          ambito={ambito}
          ccaa={ccaa}
          porCpv={pedida === "cpv"}
          onTecnologia={elegir}
          onPanorama={(codigo) => {
            elegir(codigo);
            setView("panorama");
          }}
          onComunidad={setCcaa}
          onTerritorio={(nombre) => {
            setCcaa(nombre);
            setView("territorio");
          }}
        />
      ) : consulta.isError ? (
        <FalloMercado
          error={consulta.error}
          onReintentar={() => void consulta.refetch()}
          reintentando={consulta.isFetching}
        />
      ) : (
        <CargandoMercado />
      )}
    </SpaceShell>
  );
}
