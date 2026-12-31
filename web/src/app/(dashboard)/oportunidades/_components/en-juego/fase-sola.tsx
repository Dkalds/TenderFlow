"use client";

import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EnlaceOportunidad } from "@/components/pursuits/pursuit-card";
import { PursuitCommentsButton } from "@/components/pursuits/pursuit-comments-button";
import {
  AccionVencida,
  AvatarResponsable,
  ImporteOportunidad,
  LosetaPlazo,
  ResultadoCierre,
} from "@/components/pursuits/pursuit-piezas";
import { cuandoToca, plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { esTerminal, type Pursuit } from "@/hooks/use-pursuits";
import { adjudicacionEnLinea } from "@/lib/adjudicacion-prevista";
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
    // Recibe el foco cuando se abre desde un botón que desaparece («Ver cerradas»).
    <section
      id={`fase-${fase.key}`}
      aria-label={fase.titulo}
      tabIndex={-1}
      className="flex-1 scroll-mt-4 px-6 pt-5 pb-7 outline-none"
    >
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
        <p className="text-tf-body text-muted-foreground py-3">{datos.vacioDe(fase)}</p>
      )}
    </section>
  );
}

function FilaOportunidad({ pursuit, datos: { tablero, etiquetasPorId } }: { pursuit: Pursuit; datos: DatosEnJuego }) {
  const { botones, avanzar, menu } = accionesDe(pursuit, tablero);
  const dias = plazoVisual(pursuit.next_action_due)?.dias;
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
      <div className="flex min-w-0 flex-col items-start gap-1">
        {pursuit.status === "submitted" && pursuit.expected_award ? (
          <p className="text-tf-meta text-muted-foreground">{adjudicacionEnLinea(pursuit.expected_award)}</p>
        ) : null}
        {/* La tarjeta solo reclama la acción vencida; aquí cabe también la que está por venir. */}
        {pursuit.next_action && !esTerminal(pursuit.status) && (dias == null || dias >= 0) ? (
          <p className="text-tf-meta text-muted-foreground line-clamp-2">
            {pursuit.next_action}
            {dias == null ? null : `, ${cuandoToca(dias)}`}
          </p>
        ) : null}
        <AccionVencida pursuit={pursuit} />
        <ResultadoCierre pursuit={pursuit} />
        <EtiquetaChips etiquetas={etiquetasPorId[String(pursuit.id)]} />
        {pursuit.comments_count ? <PursuitCommentsButton pursuit={pursuit} /> : null}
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
