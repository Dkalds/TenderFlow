"use client";

import * as React from "react";
import { Plus } from "lucide-react";

import { EnlaceIr } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { SpaceShell } from "@/components/layout/space-shell";
import { usePuedeEscribir, useRolActivo } from "@/hooks/use-organization";

import { ListaCuentas } from "./_components/lista-cuentas";
import { NuevaCuentaDialog } from "./_components/nueva-cuenta-dialog";

/**
 * F1.5 — Cuentas objetivo.
 *
 * `Mercado › Órganos` era un corte analítico sin acción: enseñaba cuánto
 * licita un órgano y no dejaba hacer nada al respecto. Este espacio añade lo
 * que faltaba: seguir a un cliente —con todos sus órganos de contratación— y
 * ver qué pasa con él y qué tiene el equipo con él, en la lista y en la ficha
 * de cada cuenta (`/cuentas/[id]`).
 *
 * El ranking de órganos sigue viviendo en Mercado con todos sus filtros, y la
 * cabecera enlaza a él. Lo que
 * une las dos pantallas es la acción: el botón «Seguir» del panel de órgano
 * de Mercado crea o completa una cuenta de esta lista (`useSeguimiento` enruta
 * los órganos a `/cuentas`).
 *
 * Todo el estado es del servidor y de la **organización activa**. La API
 * decide el permiso —un `viewer` recibe 403—, y la pantalla además le esconde
 * lo que no puede hacer, en vez de ofrecerle botones que siempre fallan.
 */

export default function CuentasPage() {
  const puedeEscribir = usePuedeEscribir();
  const soloLectura = useRolActivo() === "viewer";
  const [creando, setCreando] = React.useState(false);

  return (
    <SpaceShell
      spaceKey="cuentas"
      actions={
        <>
          <EnlaceIr href="/mercado?vista=organos">Todos los órganos</EnlaceIr>
          {puedeEscribir && (
            <Button size="sm" onClick={() => setCreando(true)}>
              <Plus aria-hidden="true" />
              Nueva cuenta
            </Button>
          )}
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {soloLectura && (
          <p className="text-tf-meta text-muted-foreground">
            Tu rol en esta organización es de solo lectura: ves las cuentas del equipo, pero no puedes crearlas ni
            cambiarlas.
          </p>
        )}
        <ListaCuentas puedeEscribir={puedeEscribir} onNueva={puedeEscribir ? () => setCreando(true) : undefined} />
      </div>
      <NuevaCuentaDialog open={creando} onOpenChange={setCreando} />
    </SpaceShell>
  );
}
