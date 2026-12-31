"use client";

/** Dónde trabajas: el mapa elige comunidades y cuenta lo que hay para ti en cada una. */

import { useMemo } from "react";
import dynamic from "next/dynamic";
import { Panel, PanelLoading, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import type { ScoringPreview } from "@/lib/api-types";
import type { Perfil } from "../../_hooks/use-perfil-scoring";

const SpainMap = dynamic(() => import("@/components/charts/spain-map").then((m) => ({ default: m.SpainMap })), {
  loading: () => <PanelLoading height={320} />,
});

const TEXTOS = {
  ayuda: "pulsa Intro para añadirla o quitarla de donde trabajas.",
  accion: "Añadir o quitar",
  vacio: "ninguna",
};
const SIN_CALCULAR = { ...TEXTOS, vacio: "sin calcular" };

/** El mapa la llama de otra forma que los datos (`shared/geo.py`). */
const comoEnLosDatos = (ccaa: string) => (ccaa === "Islas Baleares" ? "Baleares" : ccaa);

export function Donde({ perfil, previa }: { perfil: Perfil; previa: ScoringPreview | undefined }) {
  const { ccaa } = perfil.valores;
  const comunidades = previa?.comunidades;
  const sinComunidad = previa?.sin_comunidad ?? 0;
  const datos = useMemo(() => {
    const conAlguna = (comunidades ?? []).map((c) => ({ ccaa: c.ccaa, value: c.para_ti }));
    // Las elegidas sin ninguna para ti salen con su cero: que se vea que están puestas.
    const vacias = comunidades ? ccaa.filter((nombre) => !conAlguna.some((c) => c.ccaa === nombre)) : [];
    return [...conAlguna, ...vacias.map((nombre) => ({ ccaa: nombre, value: 0 }))];
  }, [comunidades, ccaa]);

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Dónde"
        hint={ccaa.length === 0 ? "Toda España" : ccaa.length === 1 ? ccaa[0] : `${ccaa.length} comunidades`}
        actions={
          ccaa.length > 0 && (
            <Button size="sm" variant="outline" onClick={() => perfil.cambiar({ ccaa: [] })}>
              Toda España
            </Button>
          )
        }
      />
      {/* La columna es estrecha: las cifras del mapa van a la talla que lleva en el móvil. */}
      <div className="[&_text]:text-tf-hero">
        <SpainMap
          data={datos}
          metric="Para ti"
          activas={new Set(ccaa)}
          textos={previa ? TEXTOS : SIN_CALCULAR}
          onCcaaClick={(nombre) => perfil.alternarCcaa(comoEnLosDatos(nombre))}
        />
      </div>
      {sinComunidad > 0 && (
        <p className="text-tf-meta text-muted-foreground mt-2">
          {sinComunidad === 1
            ? "Hay 1 más que no dice dónde es: te llega siempre."
            : `Hay ${sinComunidad} más que no dicen dónde son: te llegan siempre.`}
        </p>
      )}
    </Panel>
  );
}
