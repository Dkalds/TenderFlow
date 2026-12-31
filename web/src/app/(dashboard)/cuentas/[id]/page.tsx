"use client";

/**
 * Ficha de una cuenta: el cliente, sus órganos y qué pasa con él.
 *
 * Es la mitad de F1.5 que la primera versión no construyó: «marcar un órgano
 * como cuenta objetivo **y abrir su vista**». Responde a la pregunta de quien
 * trabaja cuentas —«¿qué hay con este cliente y qué toca ahora?»—: primero su
 * tamaño, en las cifras del órgano; luego lo que ha publicado, los contratos que
 * vencen con quién los tiene y lo que el equipo tiene abierto con él; y al final
 * cómo contrata.
 *
 * Las cifras las calcula la API y cada bloque declara su universo y su
 * ventana (ADR-014). La cabecera sigue la forma de la ficha de oportunidad:
 * identidad arriba, acciones a la derecha, cerrar vuelve a la lista.
 */

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Pencil, Trash2, X } from "lucide-react";

import { Button, buttonVariants } from "@/components/ui/button";
import { EnlaceIr, PanelError } from "@/components/console/panel";
import { CUERPO_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditorDiferido } from "@/components/etiquetas/etiquetas-diferidas";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { useFichaCuenta } from "@/hooks/use-cuentas";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useTituloPestana } from "@/hooks/use-titulo-pestana";
import { cn } from "@/lib/utils";

import { EditarCuentaDialog } from "../../organos/ficha/_components/editar-cuenta-dialog";
import { useBajaConDeshacer } from "../_hooks/use-baja-con-deshacer";
import { AnalisisOrgano } from "./_components/analisis-organo";
import { BloqueOportunidades, BloquePublicaciones, BloqueVencimientos } from "./_components/bloques";
import { FichaCuentaEsqueleto } from "./_components/ficha-esqueleto";
import { OrganosCuenta } from "./_components/organos-cuenta";

function cuentaIdDe(parametro: string | undefined): number | null {
  const id = Number(parametro);
  return Number.isInteger(id) && id > 0 ? id : null;
}

export default function FichaCuentaPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const cuentaId = cuentaIdDe(params.id);
  const { data: ficha, isPending, error, refetch } = useFichaCuenta(cuentaId);
  const puedeEscribir = usePuedeEscribir();
  const objetoId = cuentaId != null ? String(cuentaId) : "";
  const etiquetas = useEtiquetasDe("cuenta", objetoId ? [objetoId] : []);
  const { dejarDeSeguir, pendiente } = useBajaConDeshacer();
  const [editando, setEditando] = React.useState(false);
  useTituloPestana(ficha?.cuenta.nombre);

  if (cuentaId == null) {
    return (
      <div className="grid h-full place-items-center p-10">
        <h1 className="sr-only">Cuenta</h1>
        <PanelError
          title="Esa cuenta no existe"
          message="El enlace no es de ninguna cuenta."
          action={<EnlaceIr href="/cuentas">Volver a Cuentas</EnlaceIr>}
        />
      </div>
    );
  }

  if (isPending) return <FichaCuentaEsqueleto />;

  if (error || !ficha) {
    return (
      <div className="grid h-full place-items-center p-10">
        <h1 className="sr-only">Cuenta</h1>
        <PanelError
          title="No se pudo abrir esta cuenta"
          error={error}
          message={error ? undefined : "No existe o ya no está disponible."}
          onRetry={() => void refetch()}
          action={<EnlaceIr href="/cuentas">Volver a Cuentas</EnlaceIr>}
        />
      </div>
    );
  }

  const { cuenta } = ficha;
  const aplicadas = etiquetas.data?.[objetoId];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="border-divider bg-card flex-none border-b px-4 pt-3 pb-4 md:px-6 md:pt-4">
        {/* `flex-wrap`: en una pantalla estrecha las acciones bajan de línea
            en vez de salirse por la derecha. */}
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <div className="flex min-h-8 min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <Link
              href="/cuentas"
              className="text-tf-meta text-muted-foreground hover:text-foreground diana-tactil transition-colors"
            >
              Cuentas
            </Link>
            <EtiquetaChips etiquetas={aplicadas} />
            {puedeEscribir && (
              <EtiquetasEditorDiferido
                objetoTipo="cuenta"
                objetoId={objetoId}
                aplicadas={aplicadas}
                descripcion={cuenta.nombre}
              />
            )}
          </div>

          <div className="-mx-2.5 flex flex-none items-center gap-1 max-sm:w-[calc(100%+1.25rem)] sm:mr-0">
            {puedeEscribir && (
              <>
                <Button variant="ghost" size="sm" onClick={() => setEditando(true)}>
                  <Pencil aria-hidden="true" />
                  Editar
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={pendiente}
                  onClick={() =>
                    dejarDeSeguir(
                      cuenta,
                      (aplicadas ?? []).map((etiqueta) => etiqueta.id),
                      () => router.push("/cuentas"),
                    )
                  }
                >
                  <Trash2 aria-hidden="true" />
                  Dejar de seguir
                </Button>
              </>
            )}
            <Link
              href="/cuentas"
              aria-label="Cerrar la ficha"
              className={buttonVariants({
                variant: "ghost",
                size: "icon-sm",
                className: "text-muted-foreground ml-auto flex-none sm:ml-2",
              })}
            >
              <X aria-hidden="true" />
            </Link>
          </div>
        </div>
        <h1 className="font-display text-tf-title md:text-tf-display mt-1 max-w-[56ch] font-semibold text-balance">
          {cuenta.nombre}
        </h1>
        {cuenta.nota && <p className="text-tf-lede text-muted-foreground mt-1 max-w-[74ch]">{cuenta.nota}</p>}
      </header>

      {/* `relative`, como el cuerpo de `SpaceShell`: el «Quitar» de cada órgano
          lleva un `sr-only` absoluto que, sin él, colgaría de `#main-content` y
          no de esta caja; con muchos órganos, `#main-content` scrollearía
          también. */}
      <div className={cn("relative min-h-0 flex-1 overflow-y-auto", CUERPO_ESPACIO)}>
        <AnalisisOrgano organos={cuenta.organos ?? []}>
          <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
            <div className="flex min-w-0 flex-col gap-4">
              <BloquePublicaciones bloque={ficha.publicaciones} organos={cuenta.organos ?? []} />
              <BloqueVencimientos
                bloque={ficha.vencimientos}
                conOrgano={(cuenta.organos ?? []).length > 1}
                puedeEscribir={puedeEscribir}
              />
            </div>
            <aside className="flex min-w-0 flex-col gap-4">
              <BloqueOportunidades bloque={ficha.oportunidades} />
              <OrganosCuenta cuenta={cuenta} puedeEscribir={puedeEscribir} />
            </aside>
          </div>
        </AnalisisOrgano>
      </div>

      {puedeEscribir && <EditarCuentaDialog cuenta={cuenta} open={editando} onOpenChange={setEditando} />}
    </div>
  );
}
