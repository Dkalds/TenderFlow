"use client";

import * as React from "react";
import { ArrowRight, Check, TriangleAlert } from "lucide-react";
import { PanelError, PanelLoading, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useControlOferta } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";
import { cn, formatCurrency } from "@/lib/utils";
import { bloqueosAparte, estadoDeRevision } from "../../_lib/bloqueos-entrega";
import { useFicha } from "./ficha-contexto";

type Marca = "hecho" | "falta" | "bloquea";

const FILA = "border-divider-subtle flex items-start gap-3 border-t px-4 py-3 md:px-5";

function Fila({ marca, texto, dato }: { marca: Marca; texto: string; dato?: string }) {
  return (
    <li className={FILA}>
      <span
        aria-hidden="true"
        className={cn(
          "mt-px grid size-5 flex-none place-items-center rounded-full",
          marca === "hecho"
            ? "bg-accent text-accent-foreground"
            : marca === "falta" && "border-muted-foreground border-2",
        )}
      >
        {marca === "hecho" ? <Check className="size-3" /> : null}
        {marca === "bloquea" ? <TriangleAlert className="text-destructive size-4.5" /> : null}
      </span>
      <span className="text-tf-body flex min-w-0 flex-1 flex-wrap justify-between gap-x-3">
        <span className="font-medium">
          {marca === "bloquea" ? <span className="sr-only">Bloquea: </span> : null}
          {texto}
        </span>
        {dato ? <span className="text-tf-meta text-muted-foreground min-w-0 wrap-anywhere">{dato}</span> : null}
      </span>
    </li>
  );
}

/** La última revisión, punto por punto. Si la oferta cambió después, lo confirmado ya no vale. */
function Revision({ control, pursuit }: { control: Schemas["ControlOferta"]; pursuit: Pursuit }) {
  const ultima = control.historial.at(0);
  const fichero = (id: number | null | undefined) =>
    id == null ? null : (control.adjuntos.find((adjunto) => adjunto.id === id)?.nombre ?? `Archivo #${id}`);
  const version = fichero(ultima?.oferta_id);
  const justificante = fichero(ultima?.justificante_id);
  const marca = (hecho: boolean | undefined): Marca => (hecho && !control.revisar ? "hecho" : "falta");
  return (
    <ul>
      {bloqueosAparte(control, pursuit).map((bloqueo) => (
        <Fila key={bloqueo} marca="bloquea" texto={bloqueo} />
      ))}
      <Fila marca={marca(version != null)} texto="Versión de la oferta" dato={version ?? "Sin elegir"} />
      <Fila marca={marca(ultima?.firma)} texto="Firma comprobada" dato={ultima?.firma ? undefined : "Sin comprobar"} />
      {pursuit.submitted_at ? (
        <Fila marca={marca(justificante != null)} texto="Justificante de entrega" dato={justificante ?? "Sin elegir"} />
      ) : null}
      <Fila marca={marca(control.vigente)} texto="Revisión de la entrega" dato={estadoDeRevision(control)} />
      {control.avisos.map((aviso) => (
        <Fila key={aviso} marca="falta" texto={aviso} />
      ))}
    </ul>
  );
}

/** Lo que hay que mirar antes de entregar, además de los documentos: el precio y el control de entrega. */
export function AntesDePresentar() {
  const { pursuit, irA, completar } = useFicha();
  const tituloId = React.useId();
  const enCurso = pursuit.status === "preparing" || pursuit.status === "submitted";
  const { consulta } = useControlOferta(pursuit.id, enCurso);
  const oferta = pursuit.offer_price_eur;
  return (
    <section aria-labelledby={tituloId} className={cn(SUPERFICIE_PANEL, "min-w-0 overflow-hidden")}>
      <h2 id={tituloId} className="font-display text-tf-title px-4 py-3 font-semibold md:px-5">
        {pursuit.submitted_at ? "Con qué se presentó" : "Antes de presentar"}
      </h2>
      <button
        type="button"
        onClick={() => irA("precio")}
        className={cn(FILA, "tf-pressable hover:bg-muted w-full cursor-pointer items-center text-left")}
      >
        <span className="text-tf-body flex-1">{pursuit.submitted_at ? "Oferta" : "Oferta prevista"}</span>
        <strong className="font-display tf-tnum text-tf-lede font-semibold">
          {oferta == null ? "Sin fijar" : formatCurrency(oferta)}
        </strong>
        <ArrowRight aria-hidden="true" className="size-4 flex-none" />
      </button>
      {!enCurso ? null : consulta.data ? (
        <Revision control={consulta.data} pursuit={pursuit} />
      ) : consulta.error ? (
        <PanelError
          variant="inline"
          title="No se pudo comprobar la entrega"
          error={consulta.error}
          onRetry={() => void consulta.refetch()}
          className="px-4 md:px-5"
        />
      ) : (
        <PanelLoading height={160} />
      )}
      <div className="border-divider-subtle border-t px-4 py-3 md:px-5">
        <Button type="button" variant="outline" size="sm" onClick={() => completar("entrega")}>
          Abrir el control de entrega
        </Button>
      </div>
    </section>
  );
}
