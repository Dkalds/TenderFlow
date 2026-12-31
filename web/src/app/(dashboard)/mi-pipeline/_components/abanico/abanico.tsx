"use client";

/**
 * El abanico de días de Pendiente: lo atrasado, hoy, los quince días que vienen y
 * lo que queda más allá, una tira por cada uno y siempre una abierta. Debajo, la
 * cinta de contratos por renovar y el pie.
 *
 * Qué tira se abre al entrar lo dice `tiraDeEntrada`; la que elige la persona
 * manda mientras tenga algo dentro y no cambie el contador que filtra. No va en
 * la URL: el enlace que se comparte es el del contador, y la tira se deduce de él.
 */

import * as React from "react";
import { Button } from "@/components/ui/button";
import type { Agenda } from "../../_hooks/use-agenda";
import { type AgendaContador, CONTADORES } from "../agenda/agenda-meta";
import { type ClaveTira, ocupada, repartir, type Tira, tiraDeEntrada } from "./abanico-tiras";
import { Cinta } from "./cinta";
import { Pie } from "./pie";
import { TiraDia, TiraVacia } from "./tira";
import { TiraAbierta } from "./tira-abierta";

const PASO: Record<string, (indice: number, total: number) => number> = {
  ArrowRight: (indice) => indice + 1,
  ArrowDown: (indice) => indice + 1,
  ArrowLeft: (indice) => indice - 1,
  ArrowUp: (indice) => indice - 1,
  Home: () => 0,
  End: (_indice, total) => total - 1,
};

export function Abanico({ agenda: suya }: { agenda: Agenda }) {
  const { compromisos } = suya;
  const abanico = React.useMemo(() => repartir(compromisos), [compromisos]);
  // Un contador en el que ya no cuenta nada no apaga el abanico entero: se dice y se quita desde ahí.
  const enVano =
    suya.filtro != null && !suya.isLoading && !compromisos.some(({ cuenta_en }) => cuenta_en?.includes(suya.filtro!));
  const agenda = enVano ? { ...suya, filtro: null } : suya;
  const { filtro } = agenda;
  // El día es el de la respuesta, que es cuando se contó `dias_restantes`: con la
  // pestaña abierta toda la noche, los dos cambian a la vez. Antes, el de entrada.
  const [entrada] = React.useState(() => Date.now());
  const ahora = new Date(agenda.recibida || entrada);
  const [elegida, setElegida] = React.useState<{
    clave: ClaveTira;
    filtro: AgendaContador | null;
    anima: boolean;
  } | null>(null);

  const { tiras } = abanico;
  // Hoy se puede abrir aunque esté vacía: dice qué es lo siguiente.
  const seAbre = (tira: Tira) => ocupada(tira) || tira.clave === "hoy";
  const vale = elegida?.filtro === filtro && tiras.some((tira) => tira.clave === elegida.clave && seAbre(tira));
  const abierta = vale ? elegida.clave : tiraDeEntrada(abanico, filtro);
  const anima = vale && elegida.anima;

  const abrir = (tira: Tira, conPuntero: boolean) => setElegida({ clave: tira.clave, filtro, anima: conPuntero });

  const raiz = React.useRef<HTMLDivElement>(null);
  /**
   * Resolver lo último de una tira, o un contrato de la cinta, quita de la pantalla el botón que se acaba de
   * pulsar, y el foco cae al documento. React no avisa con `blur` de lo que
   * desmonta, así que `dentro` sigue en alto y el foco pasa a la que se abre.
   */
  const dentro = React.useRef(false);
  React.useEffect(() => {
    if (!dentro.current || document.activeElement !== document.body) return;
    raiz.current?.querySelector<HTMLElement>('[data-tira][aria-expanded="true"]')?.focus();
  });

  const alPulsarTecla = (event: React.KeyboardEvent<HTMLButtonElement>) => {
    const paso = PASO[event.key];
    // Con un modificador es del navegador: Alt+← vuelve atrás.
    if (!paso || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    const botones = [...(raiz.current?.querySelectorAll<HTMLElement>("[data-tira]") ?? [])];
    botones[paso(botones.indexOf(event.currentTarget), botones.length)]?.focus();
  };

  const siguiente = tiras.slice(tiras.findIndex(({ clave }) => clave === "hoy") + 1).find(ocupada);

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- no es una interacción: solo apunta si el foco está dentro, para devolverlo cuando desaparece el botón que lo tenía
    <div
      ref={raiz}
      role="group"
      aria-label="Tus compromisos por días"
      onFocus={() => (dentro.current = true)}
      onBlur={() => (dentro.current = false)}
      className="@container/abanico flex flex-col gap-1 md:min-h-0 md:flex-1"
    >
      {enVano && suya.filtro && (
        <p className="text-tf-body flex flex-wrap items-center gap-x-3 gap-y-1 pb-2">
          <span>Nada en «{CONTADORES.find(({ key }) => key === suya.filtro)?.frase}».</span>
          <Button type="button" variant="outline" size="sm" onClick={() => suya.alternarFiltro(suya.filtro!)}>
            Quitar el filtro
          </Button>
        </p>
      )}
      <ol
        aria-label="Días"
        aria-busy={agenda.isLoading}
        className="flex flex-col gap-1 @5xl/abanico:max-h-[44rem] @5xl/abanico:min-h-[26rem] @5xl/abanico:flex-1 @5xl/abanico:flex-row"
      >
        {tiras.map((tira) =>
          seAbre(tira) ? (
            <TiraDia
              key={tira.clave}
              tira={tira}
              ahora={ahora}
              abierta={tira.clave === abierta}
              filtro={filtro}
              anima={anima}
              cargando={agenda.isLoading}
              onAbrir={abrir}
              onKeyDown={alPulsarTecla}
            >
              <TiraAbierta tira={tira} agenda={agenda} ahora={ahora} siguiente={siguiente} onAbrir={abrir} />
            </TiraDia>
          ) : (
            <TiraVacia key={tira.clave} tira={tira} ahora={ahora} anima={anima} />
          ),
        )}
      </ol>
      <Cinta abanico={abanico} agenda={agenda} ahora={ahora} />
      <Pie agenda={agenda} />
    </div>
  );
}
