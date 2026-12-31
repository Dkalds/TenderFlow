"use client";

import dynamic from "next/dynamic";
import { PanelLoading } from "@/components/console/panel";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import type { Pursuit } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
import { decisionesPermitidas } from "../../_lib/flujo";
import { EditorOferta, EditorResponsable } from "./ficha-datos-editores";

const PursuitEditor = dynamic(
  () => import("@/components/pursuits/pursuit-editor").then((modulo) => modulo.PursuitEditor),
  { loading: () => <PanelLoading height={420} /> },
);

const TITULO = {
  oferta: "Oferta prevista",
  responsable: "Responsable",
  campos: "Editar todos los campos",
} as const;
const EXPLICACION = {
  oferta: "Lo que se piensa ofertar, sin IVA.",
  responsable: "Quién lleva esta oportunidad.",
  campos: "Para corregir un dato de la oportunidad.",
} as const;

/** Corregir un dato de la oportunidad, desde la vista en la que se eche en falta. */
export function DialogoEditar({
  que,
  pursuit,
  onCerrar,
}: {
  que: keyof typeof TITULO;
  pursuit: Pursuit;
  onCerrar: () => void;
}) {
  return (
    <Dialog open onOpenChange={(abierto) => !abierto && onCerrar()}>
      <DialogContent className={cn(que === "campos" ? "max-w-2xl" : "max-w-sm")}>
        <DialogTitle>{TITULO[que]}</DialogTitle>
        <DialogDescription className="mt-1 mb-4">{EXPLICACION[que]}</DialogDescription>
        {que === "oferta" ? (
          <EditorOferta pursuit={pursuit} onCerrar={onCerrar} />
        ) : que === "responsable" ? (
          <EditorResponsable pursuit={pursuit} onCerrar={onCerrar} />
        ) : (
          <PursuitEditor pursuit={pursuit} decisiones={decisionesPermitidas(pursuit)} />
        )}
      </DialogContent>
    </Dialog>
  );
}
