"use client";

/**
 * Pendiente — la vista de entrada de la Agenda.
 *
 * Los mismos compromisos de dos maneras: el **abanico** de días
 * (`_components/abanico/`), que es con lo que se entra, y la **lista** con su
 * inspector (`_components/agenda/`), detrás de «Ver en lista» (`?lista=1`). La
 * lista tiene además el carril **Por triar**, las señales de tus reglas, que no
 * tienen un día en el que caer. Los tramos y el orden vienen de la API
 * (`GET /pursuits/agenda`): el frontend no fusiona ni clasifica (ADR-014).
 *
 * Encima, los contadores, que filtran al pulsarlos en las dos.
 *
 * Gestos de la lista: J/K recorren, S sigue, X descarta, C completa la tarea
 * activa, ⏎ abre. El modo, el carril, el filtro y `solo_mios` viven en la URL
 * para que la vista sea enlazable.
 *
 * Estado y gestos viven en `_hooks/use-agenda.ts`. Aquí queda el reparto de la
 * pantalla y el estado de error, que es el único que sustituye a todo lo demás.
 */

import * as React from "react";
import { PanelError } from "@/components/console/panel";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { useAgenda } from "../_hooks/use-agenda";
import { Abanico } from "./abanico/abanico";
import { AgendaContadores } from "./agenda/agenda-contadores";
import { AgendaInspector } from "./agenda/agenda-inspector";
import { AgendaLista } from "./agenda/agenda-lista";
import { RetirarNoPresentada } from "./agenda/retirar-no-presentada";

export default function AgendaView() {
  const agenda = useAgenda();
  const { enLista } = agenda;

  // Pasar de una a otra desmonta el botón que se acaba de pulsar: el foco va a
  // donde empieza la que entra, y no al principio de la página.
  const raiz = React.useRef<HTMLDivElement>(null);
  const antes = React.useRef(enLista);
  React.useEffect(() => {
    if (antes.current === enLista) return;
    antes.current = enLista;
    if (document.activeElement !== document.body) return;
    raiz.current?.querySelector<HTMLElement>('[data-ver-por-dias], [data-tira][aria-expanded="true"]')?.focus();
  }, [enLista]);

  if (agenda.error) {
    return (
      <PanelError
        title="No se pudo cargar la agenda"
        error={agenda.error}
        onRetry={() => void agenda.refetch()}
        height={320}
      />
    );
  }

  return (
    // Desde `md` la vista mide lo que mide el cuerpo de la página y la lista
    // se queda con el alto que sobra; en móvil va en flujo y se desplaza la
    // página. Sin esto la lista necesitaba un `calc(100vh - N)` que había que
    // reajustar cada vez que cambiaba lo que tenía encima.
    <div ref={raiz} className="flex flex-col gap-3 md:h-full md:min-h-0">
      <AgendaContadores agenda={agenda} />

      {enLista ? (
        <div className="grid grid-cols-1 gap-4 md:min-h-0 md:flex-1 md:grid-rows-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_320px]">
          <AgendaLista agenda={agenda} />
          <AgendaInspector agenda={agenda} />
        </div>
      ) : (
        <Abanico agenda={agenda} />
      )}

      <RetirarNoPresentada
        items={agenda.porRetirar}
        retirando={agenda.retirando}
        onCancelar={agenda.cancelarRetirada}
        onConfirmar={(seleccion, retirada) => void agenda.confirmarRetirada(seleccion, retirada)}
      />
      {agenda.citaAbierta?.cita && (
        <PaginaPliegoDialog
          licitacionId={agenda.citaAbierta.expediente_pliego}
          cita={agenda.citaAbierta.cita}
          onClose={agenda.cerrarCita}
        />
      )}
    </div>
  );
}
