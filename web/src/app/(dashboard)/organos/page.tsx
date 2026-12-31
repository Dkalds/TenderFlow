"use client";

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { Search } from "lucide-react";

import { ExportPopover } from "@/components/export-popover";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { VistaEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { Input } from "@/components/ui/input";
import { useCuentas, type Cuenta } from "@/hooks/use-cuentas";
import { useRepartoOrganos } from "@/hooks/use-organos";
import { useValorDiferido } from "@/hooks/use-valor-diferido";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { useFilterParams } from "@/lib/filters";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { formatNumber } from "@/lib/utils";

import { ListaEsqueleto } from "./_components/lista-esqueleto";

const Seguidos = dynamic(() => import("./_components/seguidos"), { loading: () => <ListaEsqueleto alta /> });
const Todos = dynamic(() => import("./_components/todos"), { loading: () => <ListaEsqueleto /> });
const Reparto = dynamic(() => import("./_components/reparto"), { loading: () => <VistaEsqueleto /> });

const ESPACIO = CONSOLE_SPACES.find((space) => space.key === "organos")!;

const cuantas = (cuentas: Cuenta[]) => cuentas.length;

/**
 * Órganos: quién compra. Los que sigue el equipo, todos los que publican y cómo se reparte
 * el mercado entre ellos. La búsqueda está en las tres pestañas y siempre busca en todos.
 */
export default function OrganosPage() {
  const { view, setView } = useSpaceView(ESPACIO);
  const parametros = useSearchParams();
  const enTodos = view === "todos";
  const buscado = enTodos ? (parametros.get("organo_q") ?? "") : "";
  const seguidos = useCuentas(cuantas).data;
  const publican = useRepartoOrganos().data?.organos;
  // En Seguidos el ámbito no aplica, y una cifra recortada por él pasaría por la de todos.
  const recortado = Object.keys(useFilterParams()).length > 0;
  const total = view === "seguidos" && recortado ? undefined : publican;

  const campo = useValorDiferido(
    buscado,
    (texto) => {
      const busca = texto.trim() !== "";
      if (busca && !enTodos) setView("todos");
      const query = queryActual();
      if (busca) query.set("organo_q", texto);
      else query.delete("organo_q");
      reemplazarQuery(query);
    },
    300,
  );

  function cambiarVista(vista: string) {
    // También descarta lo recién tecleado, que si no devolvería a Todos.
    if (vista !== "todos") campo.aplicarYa("");
    setView(vista);
  }

  const buscar = buscado.trim();
  return (
    <SpaceShell
      spaceKey="organos"
      view={view}
      onViewChange={cambiarVista}
      viewBadges={{ seguidos, todos: total === undefined ? undefined : formatNumber(total) }}
      actions={
        <>
          {enTodos && (
            <ExportPopover
              extraParams={{ recurso: "organos", ...(buscar && { organo_q: buscar }) }}
              label="Exportar órganos"
            />
          )}
          <form
            role="search"
            className="relative w-85 max-w-full max-md:w-[calc(100vw-2rem)]"
            onSubmit={(evento) => {
              evento.preventDefault();
              campo.aplicarYa(campo.valor);
            }}
          >
            <Search
              aria-hidden="true"
              className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
            />
            <Input
              type="search"
              data-search-input
              aria-label="Buscar un órgano"
              placeholder={total === undefined ? "Busca un órgano" : `Busca entre los ${formatNumber(total)} órganos`}
              value={campo.valor}
              onChange={(evento) => campo.cambiar(evento.target.value)}
              className="pl-9 max-md:h-11"
            />
          </form>
        </>
      }
    >
      {view === "todos" ? (
        <Todos buscar={buscar} onQuitarBusqueda={() => campo.aplicarYa("")} />
      ) : view === "reparto" ? (
        <Reparto />
      ) : (
        <Seguidos onVerTodos={() => cambiarVista("todos")} />
      )}
    </SpaceShell>
  );
}
