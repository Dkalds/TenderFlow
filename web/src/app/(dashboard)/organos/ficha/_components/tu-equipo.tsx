"use client";

import * as React from "react";
import { flushSync } from "react-dom";
import Link from "next/link";
import { Loader2, Pencil, Plus, X } from "lucide-react";

import { Panel, PanelTitle, SectionTitle } from "@/components/console/panel";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditorDiferido } from "@/components/etiquetas/etiquetas-diferidas";
import { cuandoToca, statusLabel } from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import { useAnadirOrganos, type Cuenta } from "@/hooks/use-cuentas";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import type { FichaOrgano } from "@/hooks/use-organos";
import { usePuedeEscribir, useRolActivo } from "@/hooks/use-organization";
import type { PursuitStatus } from "@/hooks/use-pursuits";
import { useSeguirOrgano } from "@/hooks/use-seguir-organo";
import { terminoDelCliente } from "@/lib/organos";
import { cn, daysLeft, EMPTY } from "@/lib/utils";

import { EditarCuentaDialog } from "./editar-cuenta-dialog";
import { SelectorOrganos } from "./selector-organos";

const BLOQUE = "border-divider border-t py-3";

const nada = (texto: string) => <p className="text-muted-foreground">{texto}</p>;

function Oportunidades({ items }: { items: NonNullable<FichaOrgano["oportunidades"]["items"]> }) {
  return (
    <div className={BLOQUE}>
      <SectionTitle as="h3" className="mb-1.5">
        Oportunidades
      </SectionTitle>
      {items.length === 0 ? (
        nada("Ninguna todavía")
      ) : (
        <ul className="space-y-2">
          {items.map(({ id, titulo, licitacion_id, lote_numero, status, activa, next_action, next_action_due }) => {
            const dias = daysLeft(next_action_due);
            return (
              <li key={id}>
                <Link href={`/oportunidades/${id}`} className="hover:text-primary line-clamp-2 font-medium">
                  <TituloLicitacion titulo={titulo ?? licitacion_id} />
                  {lote_numero && `, lote ${lote_numero}`}
                </Link>
                <p className="text-tf-meta text-muted-foreground">
                  {statusLabel(status as PursuitStatus)}
                  {activa && next_action && `, ${next_action}`}
                  {activa && next_action && dias != null && ` (${cuandoToca(dias)})`}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function Etiquetas({ cuenta, puedeEscribir }: { cuenta: Cuenta; puedeEscribir: boolean }) {
  const objetoId = String(cuenta.id);
  const { data } = useEtiquetasDe("cuenta", [objetoId]);
  const aplicadas = data?.[objetoId];
  return (
    <div className={BLOQUE}>
      <SectionTitle as="h3" className="mb-1.5">
        Etiquetas
      </SectionTitle>
      <div className="flex flex-wrap items-center gap-1.5">
        <EtiquetaChips etiquetas={aplicadas} />
        {puedeEscribir ? (
          <EtiquetasEditorDiferido
            objetoTipo="cuenta"
            objetoId={objetoId}
            aplicadas={aplicadas}
            descripcion={cuenta.nombre}
          />
        ) : (
          !aplicadas?.length && nada(data ? "Ninguna" : EMPTY)
        )}
      </div>
    </div>
  );
}

function AnadirOrganos({ cuenta, onCerrar }: { cuenta: Cuenta; onCerrar: () => void }) {
  const [elegidos, setElegidos] = React.useState<string[]>([]);
  const anadir = useAnadirOrganos();
  const [primero] = cuenta.organos ?? [];
  const formulario = React.useRef<HTMLFormElement>(null);
  // Sustituye al botón que lo abrió: sin esto, el foco se quedaría en ninguna parte.
  React.useEffect(() => formulario.current?.querySelector("input")?.focus(), []);
  return (
    <form
      ref={formulario}
      className="border-divider mt-2 space-y-3 rounded-md border p-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (elegidos.length > 0) anadir.mutate({ cuentaId: cuenta.id, organos: elegidos }, { onSuccess: onCerrar });
      }}
    >
      <SelectorOrganos
        seleccionados={elegidos}
        onChange={setElegidos}
        cuentaId={cuenta.id}
        textoInicial={primero && terminoDelCliente({ nombre: cuenta.nombre, organo_nombre: primero.organo_nombre })}
      />
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" className="diana-tactil" onClick={onCerrar}>
          Cancelar
        </Button>
        <Button type="submit" size="sm" className="diana-tactil" disabled={elegidos.length === 0 || anadir.isPending}>
          {anadir.isPending && <Loader2 className="animate-spin" aria-hidden="true" />}
          {elegidos.length > 0 ? `Añadir ${elegidos.length}` : "Añadir"}
        </Button>
      </div>
    </form>
  );
}

function OrganosDelCliente({ cuenta, puedeEscribir }: { cuenta: Cuenta; puedeEscribir: boolean }) {
  const [anadiendo, setAnadiendo] = React.useState(false);
  const { dejarOrgano, enVuelo } = useSeguirOrgano();
  const organos = cuenta.organos ?? [];
  const abrir = React.useRef<HTMLButtonElement>(null);
  const cerrar = () => {
    flushSync(() => setAnadiendo(false));
    abrir.current?.focus();
  };
  return (
    <div className={BLOQUE}>
      <SectionTitle as="h3" className="mb-1.5">
        Órganos de este cliente
      </SectionTitle>
      <ul className="space-y-1">
        {organos.map(({ id, organo_nombre, organo_norm }) => (
          <li key={id} className={cn("flex items-start gap-2", organos.length > 1 && "max-md:min-h-11")}>
            <span className="min-w-0 flex-1 text-pretty">{organo_nombre}</span>
            {puedeEscribir && organos.length > 1 && (
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="diana-tactil text-muted-foreground -my-1 flex-none"
                aria-label={`Quitar ${organo_nombre}`}
                disabled={enVuelo}
                onClick={() => dejarOrgano(cuenta, organo_nombre, organo_norm)}
              >
                <X aria-hidden="true" />
              </Button>
            )}
          </li>
        ))}
      </ul>
      {puedeEscribir &&
        (anadiendo ? (
          <AnadirOrganos cuenta={cuenta} onCerrar={cerrar} />
        ) : (
          <Button
            ref={abrir}
            type="button"
            variant="outline"
            size="sm"
            className="diana-tactil mt-2"
            onClick={() => setAnadiendo(true)}
          >
            <Plus aria-hidden="true" />
            Añadir otro órgano
          </Button>
        ))}
    </div>
  );
}

function Seguido({ ficha, cuenta }: { ficha: FichaOrgano; cuenta: Cuenta }) {
  const puedeEscribir = usePuedeEscribir();
  const [editando, setEditando] = React.useState(false);
  return (
    <>
      <PanelTitle
        as="h2"
        id="tu-equipo"
        title="Tu equipo"
        actions={
          puedeEscribir && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="diana-tactil -my-1 -mr-2.5"
              aria-label="Editar el nombre y la nota"
              onClick={() => setEditando(true)}
            >
              <Pencil aria-hidden="true" />
              Editar
            </Button>
          )
        }
      />
      <Oportunidades items={ficha.oportunidades.items ?? []} />
      <div className={BLOQUE}>
        <SectionTitle as="h3" className="mb-1.5">
          Nota
        </SectionTitle>
        {cuenta.nota ? (
          <p className="text-pretty whitespace-pre-line">{cuenta.nota}</p>
        ) : puedeEscribir ? (
          <Button type="button" variant="outline" size="sm" className="diana-tactil" onClick={() => setEditando(true)}>
            Escribir una nota
          </Button>
        ) : (
          nada("Sin nota")
        )}
      </div>
      <Etiquetas cuenta={cuenta} puedeEscribir={puedeEscribir} />
      <OrganosDelCliente cuenta={cuenta} puedeEscribir={puedeEscribir} />
      {puedeEscribir && <EditarCuentaDialog cuenta={cuenta} open={editando} onOpenChange={setEditando} />}
    </>
  );
}

/** Lo que el equipo tiene con este órgano. Sin seguirlo, qué ganaría si lo siguiera. */
export function TuEquipo({ ficha }: { ficha: FichaOrgano }) {
  const soloLee = useRolActivo() === "viewer";
  return (
    <section aria-labelledby="tu-equipo">
      <Panel className="text-tf-body pb-1">
        {ficha.cuenta ? (
          <Seguido ficha={ficha} cuenta={ficha.cuenta} />
        ) : (
          <>
            <PanelTitle as="h2" id="tu-equipo" title="Tu equipo" />
            {soloLee ? (
              <p className="mb-3 text-pretty">Tu equipo no sigue a este órgano: sus novedades no os avisan.</p>
            ) : (
              <>
                <p className="mb-3 text-pretty">
                  Si lo sigues, tu equipo recibe un aviso cuando publica una licitación y cuando a un contrato le quedan
                  seis meses.
                </p>
                <p className="text-muted-foreground mb-3 text-pretty">
                  También podréis ponerle nota y etiquetas, y ver aquí las oportunidades que tengáis con él.
                </p>
              </>
            )}
          </>
        )}
      </Panel>
    </section>
  );
}
