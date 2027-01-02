"use client";

/** Lo que se cambia de la empresa, un tema por hoja. Se descarga al abrir la primera. */

import * as React from "react";
import type { Guardia } from "@/components/aviso-cambios-sin-guardar";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import type { Editor } from "../../_lib/editores";
import { Biblioteca } from "./biblioteca";
import { EditorAmbito } from "./editor-ambito";
import { EditorCapacidad } from "./editor-capacidad";
import { EditorDatos } from "./editor-datos";
import { EditorNifs } from "./editor-nifs";

const TEXTOS: Record<Editor, { titulo: string; ayuda: string }> = {
  certificaciones: {
    titulo: "Tus papeles",
    ayuda:
      "Certificaciones, estar al corriente, ROLECE… Los que caducan te los recordamos 60, 30 y 7 días antes, si pones la fecha.",
  },
  facturacion: {
    titulo: "Lo que facturas",
    ayuda: "Los pliegos miran el mejor de tus tres últimos años.",
  },
  referencias: {
    titulo: "Los contratos que puedes enseñar",
    ayuda: "Trabajos parecidos ya hechos: con ellos sabemos si llegas a la solvencia técnica de un pliego.",
  },
  perfiles_equipo: {
    titulo: "La gente que acreditas",
    ayuda: "Perfiles de tu plantilla, con sus años de experiencia.",
  },
  nif: {
    titulo: "Los NIF de tu empresa",
    ayuda:
      "Con los que se presenta. Con ellos te proponemos qué oportunidades ganaste y dejas de salir como competidora de ti misma.",
  },
  datos: {
    titulo: "Los datos de tu empresa",
    ayuda:
      "Con ellos se rellenan los documentos de cada oferta. Los ve todo el equipo. El DNI de quien firma no se guarda: se escribe en cada documento.",
  },
  ambito: {
    titulo: "Qué concursos miras",
    ayuda: "Lo que puntúa el Radar de todo el equipo y lo que levanta cada edificio.",
  },
  biblioteca: {
    titulo: "Biblioteca de documentos",
    ayuda:
      "Los certificados, currículos y memorias que se repiten en cada oferta. En una oportunidad se añaden desde sus adjuntos. Solo los ve tu organización.",
  },
};

export function Hoja({
  editor,
  organizationId,
  canManage,
  onCerrar,
}: {
  editor: Editor;
  organizationId: number;
  canManage: boolean;
  onCerrar: () => void;
}) {
  const { titulo, ayuda } = TEXTOS[editor];
  // Escape, la X y pulsar fuera cierran la hoja: con cambios a medias, el editor pregunta antes.
  const guardia: Guardia = React.useRef(null);
  const cerrar = () => (guardia.current ? guardia.current(onCerrar) : onCerrar());
  const comunes = { organizationId, canManage, onGuardado: onCerrar, guardia };
  return (
    <Sheet open onOpenChange={(abierta) => !abierta && cerrar()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader className="mb-5 pr-6 text-left">
          <SheetTitle className="font-display text-tf-title">{titulo}</SheetTitle>
          <SheetDescription className="text-tf-body text-muted-foreground text-pretty">{ayuda}</SheetDescription>
        </SheetHeader>
        {editor === "nif" ? (
          <EditorNifs {...comunes} />
        ) : editor === "datos" ? (
          <EditorDatos {...comunes} />
        ) : editor === "ambito" ? (
          <EditorAmbito {...comunes} />
        ) : editor === "biblioteca" ? (
          <Biblioteca organizationId={organizationId} guardia={guardia} />
        ) : (
          <EditorCapacidad organizationId={organizationId} familia={editor} onGuardado={onCerrar} guardia={guardia} />
        )}
      </SheetContent>
    </Sheet>
  );
}
