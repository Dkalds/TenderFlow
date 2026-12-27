"use client";

import type * as React from "react";
import { DecidirGoNoGo, cambioDeDecision, type Decision } from "@/components/pursuits/decidir-go-no-go";
import { decisionLabel, loteEtiqueta, plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { ROTULO_DATO } from "@/components/console/panel";
import { duracionLegible } from "@/components/ficha/ficha-fechas";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { useLicitacion } from "@/hooks/use-licitacion";
import { useUpdatePursuit, type Pursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { cn, formatCompactCurrency, formatDate } from "@/lib/utils";
import { importeDeOportunidad } from "./ficha-datos";
import { BloqueCompetencia, BloquePrecio, BloqueRequisitos } from "./presentacion-bloques";

/** Las fases en que la API admite tomar la decisión (ver `decision-comite.tsx`). */
const SE_PUEDE_DECIDIR: readonly Pursuit["status"][] = ["identified", "qualifying", "go_no_go"];

/**
 * La oportunidad para proyectarla en el comité (CU-40).
 *
 * Una sola pantalla que responde, en el orden en que se pregunta: qué se juega,
 * si se cumple lo que pide el pliego, contra quién y a qué precio. La decisión se
 * toma aquí mismo, sin volver a la ficha. No tiene datos propios: son los de la
 * ficha, con los mismos hooks, y lo que falta dice por qué falta.
 *
 * El PDF de la cabecera es lo que se deja en la mesa; esto, lo que se mira.
 */
export function PresentacionComite({
  pursuit,
  onCerrar,
  volverA,
}: {
  pursuit: Pursuit;
  onCerrar: () => void;
  /** Quién recibe el foco al cerrar: sin `DialogTrigger`, Radix lo deja en `body`. */
  volverA: React.RefObject<HTMLElement | null>;
}) {
  const { data: licitacion, isPending, isError } = useLicitacion(pursuit.licitacion_id);
  // Cargar o fallar no es «sin publicar».
  const sinDato = isPending ? "Cargando…" : isError ? "No se pudo cargar" : "Sin publicar";
  const plazo = plazoVisual(pursuit.tender_deadline);
  const { importe, etiqueta } = importeDeOportunidad(pursuit, licitacion);
  const alcance = loteEtiqueta(pursuit);

  return (
    <Dialog open onOpenChange={(abierto) => !abierto && onCerrar()}>
      <DialogContent
        onCloseAutoFocus={(evento) => {
          evento.preventDefault();
          volverA.current?.focus();
        }}
        className="top-0 left-0 flex h-dvh w-screen max-w-none translate-x-0 translate-y-0 flex-col overflow-y-auto rounded-none border-0 bg-background"
      >
        <header className="px-5 pt-8 sm:px-10 lg:px-14 lg:pt-12">
          <DialogDescription className="pr-8 text-tf-lede font-normal">
            {[pursuit.tender_organo, pursuit.licitacion_id, alcance].filter(Boolean).join(" · ")}
          </DialogDescription>
          <DialogTitle className="mt-2 max-w-[40ch] font-display text-tf-title text-balance lg:text-tf-hero">
            {pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`}
          </DialogTitle>

          <dl className="mt-6 grid grid-cols-2 gap-x-8 gap-y-5 border-y border-divider py-5 lg:grid-cols-4">
            <Cifra etiqueta={etiqueta} vacio={sinDato}>
              {importe != null ? formatCompactCurrency(importe) : null}
            </Cifra>
            <Cifra
              etiqueta="Plazo de presentación"
              vacio="Sin fecha límite"
              pie={plazo ? formatDate(pursuit.tender_deadline) : undefined}
              className={plazo?.clases.texto}
            >
              {plazo ? (plazo.dias < 0 ? "Vencido" : plazo.texto) : null}
            </Cifra>
            <Cifra etiqueta="Duración" vacio={sinDato}>
              {duracionLegible(licitacion?.duracion_valor, licitacion?.duracion_unidad)}
            </Cifra>
            <Cifra etiqueta="Oferta prevista, sin IVA" vacio="Sin fijar">
              {pursuit.offer_price_eur != null ? formatCompactCurrency(pursuit.offer_price_eur) : null}
            </Cifra>
          </dl>
        </header>

        <div className="grid flex-1 gap-x-10 gap-y-9 px-5 py-8 sm:px-10 lg:grid-cols-3 lg:px-14">
          <BloqueRequisitos pursuit={pursuit} />
          <BloqueCompetencia pursuit={pursuit} />
          <BloquePrecio pursuit={pursuit} />
        </div>

        <PieDecision pursuit={pursuit} />
      </DialogContent>
    </Dialog>
  );
}

/** Un dato de cabecera a tamaño de sala; sin él, la palabra que dice que falta. */
function Cifra({
  etiqueta,
  vacio,
  pie,
  className,
  children,
}: {
  etiqueta: string;
  vacio: string;
  pie?: string;
  className?: string;
  children: string | null | undefined;
}) {
  return (
    <div>
      <dt className={cn(ROTULO_DATO, "text-tf-body")}>{etiqueta}</dt>
      <dd className="mt-1.5">
        {children ? (
          <span className={cn("tf-tnum text-tf-title font-semibold lg:text-tf-hero", className)}>{children}</span>
        ) : (
          <span className="text-tf-title font-normal text-muted-foreground">{vacio}</span>
        )}
        {pie ? <span className="mt-1 block text-tf-body text-muted-foreground">{pie}</span> : null}
      </dd>
    </div>
  );
}

function PieDecision({ pursuit }: { pursuit: Pursuit }) {
  const actualizar = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo guardar la decisión" });
  const sinDecidir = pursuit.decision === "pending";
  const decidir = (tomada: Decision, alGuardar: () => void) =>
    actualizar.mutate(cambioDeDecision(tomada, pursuit.version), {
      onSuccess: () => {
        toast.success("Decisión guardada");
        alGuardar();
      },
    });

  return (
    <footer className="sticky bottom-0 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-divider bg-card px-5 py-4 sm:px-10 lg:px-14">
      <p className="min-w-0 flex-1 basis-64 text-tf-lede font-normal">
        <strong className="font-semibold">
          {sinDecidir ? "Sin decidir" : decisionLabel(pursuit.decision)}
        </strong>
        {pursuit.decision_at ? ` el ${formatDate(pursuit.decision_at)}` : ""}
        {pursuit.decision_reason ? (
          <span className="text-muted-foreground">. {pursuit.decision_reason}</span>
        ) : null}
      </p>
      {sinDecidir && SE_PUEDE_DECIDIR.includes(pursuit.status) ? (
        <DecidirGoNoGo etiqueta="Decidir ahora" guardando={actualizar.isPending} onGuardar={decidir} />
      ) : null}
    </footer>
  );
}
