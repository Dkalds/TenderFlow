"use client";

import { EnlaceOportunidad } from "@/components/pursuits/pursuit-card";
import {
  AccionVencida,
  AvatarResponsable,
  ImporteOportunidad,
  LosetaPlazo,
  ResultadoCierre,
} from "@/components/pursuits/pursuit-piezas";
import { Button } from "@/components/ui/button";
import type { Pursuit } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
import type { Fase } from "../../_lib/fases";
import type { DatosEnJuego } from "../tablero-view";
import { accionesDe } from "./tarjeta-oportunidad";

/** Una sola fase, en filas: con sitio para leer el título entero, la próxima acción y decidir. */
export function FaseSola({ fase, datos }: { fase: Fase; datos: DatosEnJuego }) {
  const { porFase, irAFase } = datos;
  const items = porFase.get(fase.key) ?? [];
  const volver = () => {
    irAFase(null);
    // Este botón desaparece: el foco pasa al de su fase, no al principio de la página.
    requestAnimationFrame(() => document.getElementById(`boton-${fase.key}`)?.focus());
  };
  return (
    <section id={`fase-${fase.key}`} aria-label={fase.titulo} className="flex-1 scroll-mt-4 px-6 pt-5 pb-7">
      <div className="mb-3 flex items-baseline gap-3">
        <h2 className="font-display text-tf-title font-semibold">{fase.titulo}</h2>
        <p className="text-tf-body text-muted-foreground flex-1">{fase.descripcion}</p>
        <Button type="button" variant="outline" size="sm" onClick={volver}>
          Todas las fases
        </Button>
      </div>
      {items.length ? (
        <ul className="flex flex-col gap-2">
          {items.map((pursuit) => (
            <FilaOportunidad key={pursuit.id} pursuit={pursuit} datos={datos} />
          ))}
        </ul>
      ) : (
        <p className="text-tf-body text-muted-foreground py-3">{fase.vacio}</p>
      )}
    </section>
  );
}

function FilaOportunidad({ pursuit, datos: { tablero } }: { pursuit: Pursuit; datos: DatosEnJuego }) {
  const { botones, avanzar, menu } = accionesDe(pursuit, tablero);
  return (
    <li
      id={`oportunidad-${pursuit.id}`}
      className={cn(
        "bg-card grid scroll-mt-24 grid-cols-[2.75rem_minmax(0,1.6fr)_minmax(0,1fr)_1.75rem_6.5rem_15rem] items-center gap-4 rounded-xl border px-3 py-2.5",
        tablero.elegidaId === pursuit.id ? "border-primary ring-primary ring-1" : "border-divider",
      )}
    >
      <LosetaPlazo pursuit={pursuit} />
      <EnlaceOportunidad pursuit={pursuit} />
      <div className="min-w-0">
        <AccionVencida pursuit={pursuit} />
        <ResultadoCierre pursuit={pursuit} />
      </div>
      <AvatarResponsable nombre={pursuit.responsible_name} />
      <ImporteOportunidad pursuit={pursuit} className="justify-self-end" />
      <div className="flex items-center justify-end gap-1.5">
        {botones}
        {avanzar}
        {menu}
      </div>
    </li>
  );
}
