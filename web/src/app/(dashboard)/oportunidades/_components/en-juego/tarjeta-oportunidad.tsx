"use client";

import { ArrowRight } from "lucide-react";
import { DecidirGoNoGo } from "@/components/pursuits/decidir-go-no-go";
import { PursuitCard } from "@/components/pursuits/pursuit-card";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import type { EtiquetaAplicada } from "@/hooks/use-etiquetas";
import { esTerminal, faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import { tituloDe, type Tablero } from "../../_hooks/use-tablero";
import { FASES, faseDe, type FaseKey } from "../../_lib/fases";
import { bloqueoDeFase, siguienteFase } from "../../_lib/flujo";
import { MoverMenu } from "../mover-menu";

/** Cierra hoy y todavía se llega: lo amarillo del río y el único «Presentar» macizo. */
export function cierraHoy(pursuit: Pursuit): boolean {
  const plazo = faltaPresentar(pursuit.status) ? plazoVisual(pursuit.tender_deadline) : null;
  return plazo?.dias === 0 && plazo.banda !== "pasado";
}

const BOTON = "h-11 xl:h-9";

/**
 * Lo que se puede hacer con una oportunidad desde el tablero, según su fase: la
 * decisión en «Decisión», presentar en «Preparando oferta» y, en las demás, el
 * paso siguiente. El menú lleva todo lo que el flujo permite. Mientras un cambio
 * viaja no se ofrece otro, y a quien solo lee, ninguno.
 */
export function accionesDe(pursuit: Pursuit, tablero: Tablero) {
  if (!tablero.editable || esTerminal(pursuit.status) || tablero.estadoDe(pursuit) !== pursuit.status) return {};
  const titulo = tituloDe(pursuit);
  const menu = <MoverMenu pursuit={pursuit} onMover={(destino) => tablero.moverA(pursuit, destino)} />;

  if (pursuit.status === "go_no_go" && pursuit.decision === "pending") {
    const comunes = {
      sobre: titulo,
      guardando: tablero.decidiendoId === pursuit.id,
      onGuardar: (decision: Parameters<Tablero["decidir"]>[1], alGuardar: () => void) =>
        void tablero.decidir(pursuit, decision, alGuardar),
      className: BOTON,
    };
    return {
      menu,
      botones: (
        <>
          <DecidirGoNoGo {...comunes} etiqueta="Go" fija="go" variant="default" />
          <DecidirGoNoGo {...comunes} etiqueta="No-Go" fija="no_go" variant="outline" />
        </>
      ),
    };
  }

  if (pursuit.status === "preparing") {
    return {
      menu,
      botones: (
        <Button
          type="button"
          size="sm"
          variant={cierraHoy(pursuit) ? "default" : "outline"}
          className={BOTON}
          aria-label={`Presentar: ${titulo}`}
          onClick={() => tablero.moverA(pursuit, "submitted")}
        >
          Presentar
        </Button>
      ),
    };
  }

  // Con el Go tomado, las fases previas se saltan; tras entregar, solo queda el resultado.
  const destino: FaseKey =
    pursuit.decision === "go" && faltaPresentar(pursuit.status)
      ? "preparing"
      : faseDe(siguienteFase(pursuit.status) ?? "won");
  if (bloqueoDeFase(pursuit, destino)) return { menu };
  const paso =
    destino === "cerrada" ? "Registrar el resultado" : `Pasar a ${FASES.find(({ key }) => key === destino)?.titulo}`;
  return {
    menu,
    avanzar: (
      <Pista contenido={paso}>
        <Button
          type="button"
          size="icon-sm"
          variant="ghost"
          className="diana-tactil text-primary size-8 md:size-8"
          aria-label={`${paso}: ${titulo}`}
          onClick={() => tablero.moverA(pursuit, destino)}
        >
          <ArrowRight aria-hidden="true" />
        </Button>
      </Pista>
    ),
  };
}

/** La tarjeta con sus acciones, pintada en la fase en la que se ve aunque el cambio siga en vuelo. */
export function TarjetaOportunidad({
  pursuit,
  etiquetas,
  tablero,
  arrastrable = false,
  ref,
}: {
  pursuit: Pursuit;
  etiquetas?: readonly EtiquetaAplicada[];
  tablero: Tablero;
  arrastrable?: boolean;
  ref?: React.Ref<HTMLElement>;
}) {
  // Arrastrar es otra forma de moverla: se puede cuando el menú también la mueve.
  const acciones = accionesDe(pursuit, tablero);
  return (
    <PursuitCard
      ref={ref}
      pursuit={{ ...pursuit, status: tablero.estadoDe(pursuit) }}
      etiquetas={etiquetas}
      elegida={tablero.elegidaId === pursuit.id}
      arrastrando={tablero.arrastrandoId === pursuit.id}
      onArrastrar={arrastrable && acciones.menu ? () => tablero.empezarArrastre(pursuit) : undefined}
      onSoltar={tablero.terminarArrastre}
      {...acciones}
    />
  );
}
