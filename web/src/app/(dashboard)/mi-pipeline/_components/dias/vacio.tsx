"use client";

/** Lo que se dice donde no hay filas: por qué, y cómo salir de ahí. */

import Link from "next/link";
import { Button } from "@/components/ui/button";
import type { Agenda } from "../../_hooks/use-agenda";
import { contadorDeEnlace, FILTROS } from "./reparto";

function vacioDe(agenda: Agenda): { titulo: string; texto: string; radar?: boolean } {
  const { filtroDias } = agenda;
  if (agenda.compromisos.length > 0 && filtroDias) {
    const enlace = contadorDeEnlace(filtroDias);
    return {
      titulo: enlace ? `Ya no queda nada en «${enlace.frase}»` : FILTROS.find(({ key }) => key === filtroDias)!.vacio,
      texto: "Hay otras cosas en la agenda que este filtro no enseña.",
    };
  }
  if (agenda.soloMios) {
    return { titulo: "No llevas nada ahora mismo", texto: "Puede haber cosas del resto del equipo." };
  }
  if (agenda.conAmbito) {
    return {
      titulo: "Nada en este ámbito",
      texto: "Estás viendo solo unas tecnologías o comunidades. Quita el filtro de arriba para ver el resto.",
      radar: true,
    };
  }
  return {
    titulo: "Aquí verás qué toca cada día",
    texto: agenda.editable
      ? "Plazos de presentación, decisiones y tareas de las licitaciones que sigas, ordenados por día."
      : "Cuando tu equipo abra oportunidades, sus plazos y tareas aparecerán aquí.",
    radar: true,
  };
}

export function Vacio({ agenda }: { agenda: Agenda }) {
  const { titulo, texto, radar } = vacioDe(agenda);
  return (
    <div className="flex flex-col items-center px-6 py-10 text-center">
      <h3 className="font-display text-tf-title font-semibold text-balance">{titulo}</h3>
      <p className="text-tf-body text-muted-foreground mt-1.5 mb-4 max-w-[52ch] text-pretty">{texto}</p>
      {radar ? (
        <Button asChild>
          <Link href="/radar">Buscar en el Radar</Link>
        </Button>
      ) : (
        <Button type="button" variant="outline" onClick={agenda.verTodo}>
          Ver todo
        </Button>
      )}
    </div>
  );
}
