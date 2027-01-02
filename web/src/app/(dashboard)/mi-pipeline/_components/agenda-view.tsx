"use client";

/**
 * Pendiente — la vista de entrada de la Agenda.
 *
 * Los mismos compromisos de dos maneras: **día a día** (`_components/dias/`), que
 * es con lo que se entra, y la **lista** con su inspector
 * (`_components/agenda/`), detrás de «Ver en lista» (`?lista=1`), con los
 * contadores encima. La lista tiene además el carril **Por triar**, las señales
 * de tus reglas, que no tienen un día en el que caer. Los tramos y el orden
 * vienen de la API (`GET /pursuits/agenda`): el frontend no fusiona ni clasifica
 * (ADR-014).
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
import { CUERPO_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { cn } from "@/lib/utils";
import { useAgenda } from "../_hooks/use-agenda";
import { AgendaContadores } from "./agenda/agenda-contadores";
import { AgendaInspector } from "./agenda/agenda-inspector";
import { AgendaLista } from "./agenda/agenda-lista";
import { RetirarNoPresentada } from "./agenda/retirar-no-presentada";
import { Dias } from "./dias/dias";

export default function AgendaView() {
  const agenda = useAgenda();
  const { enLista, isLoading } = agenda;

  /** Dónde empieza la vista: a donde va el foco cuando desaparece el botón que lo tenía. */
  const raiz = React.useRef<HTMLDivElement>(null);
  const inicio = () => raiz.current?.querySelector<HTMLElement>('[data-ver-por-dias], [data-dia][tabindex="0"]');

  // Pasar de una vista a otra desmonta el botón que se acaba de pulsar. Al
  // entrar no se ha pulsado ninguno: `?carril=triaje` sin reglas se pinta como
  // lista mientras carga y acaba por días, y ese cambio no mueve el foco.
  const antes = React.useRef<boolean | null>(null);
  React.useEffect(() => {
    if (isLoading || antes.current === enLista) return;
    const alEntrar = antes.current == null;
    antes.current = enLista;
    if (!alEntrar && document.activeElement === document.body) inicio()?.focus();
  }, [enLista, isLoading]);

  if (agenda.error) {
    return (
      <div className={CUERPO_ESPACIO}>
        <PanelError
          title="No se pudo cargar la agenda"
          error={agenda.error}
          onRetry={() => void agenda.refetch()}
          height={320}
        />
      </div>
    );
  }

  return (
    <div ref={raiz} className="h-full">
      {enLista ? (
        // Desde `md` la vista mide lo que mide el cuerpo de la página y la lista
        // se queda con el alto que sobra; en móvil va en flujo y se desplaza
        // entera. Sin esto la lista necesitaba un `calc(100vh - N)` que había
        // que reajustar cada vez que cambiaba lo que tenía encima.
        <div className={cn(CUERPO_ESPACIO, "flex h-full flex-col gap-3 overflow-y-auto")}>
          <AgendaContadores agenda={agenda} />
          <div className="grid grid-cols-1 gap-4 md:min-h-0 md:flex-1 md:grid-rows-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_320px]">
            <AgendaLista agenda={agenda} />
            <AgendaInspector agenda={agenda} />
          </div>
        </div>
      ) : (
        <Dias agenda={agenda} />
      )}

      <RetirarNoPresentada
        items={agenda.porRetirar}
        retirando={agenda.retirando}
        onCancelar={agenda.cancelarRetirada}
        onConfirmar={(seleccion, retirada) => void agenda.confirmarRetirada(seleccion, retirada)}
        sinOrigen={inicio}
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
