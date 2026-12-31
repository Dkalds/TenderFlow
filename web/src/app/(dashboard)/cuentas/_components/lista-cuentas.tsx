"use client";

/**
 * La cartera de cuentas del equipo, con lo que pasa hoy en cada una.
 *
 * La primera versión era una lista de nombres: decía a quién se seguía y nada
 * de qué pasaba con ellos. Cada ficha trae ahora cuatro datos —licitaciones
 * abiertas, última publicación, contratos que vencen y oportunidades
 * activas— que calcula la API (`GET /cuentas/resumen`, ADR-014) con su
 * universo y su ventana, que se explican debajo de la lista.
 *
 * El resumen llega aparte de la lista: es más caro, y la lista se pinta sin
 * esperarlo. Una cifra que no ha llegado es un esqueleto, no un cero.
 */

import * as React from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { Plus } from "lucide-react";

import { PanelEmpty, PanelError, ROTULO_DATO, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditor } from "@/components/etiquetas/etiquetas-objeto";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import {
  useCuentas,
  useCuentasResumen,
  type Cuenta,
  type CuentaResumen,
  type CuentasResumen,
} from "@/hooks/use-cuentas";
import { cn, EMPTY, formatDate, formatNumber } from "@/lib/utils";

import { EditarCuentaDialog } from "../../organos/ficha/_components/editar-cuenta-dialog";
import { ListaCuentasEsqueleto, REJILLA_CUENTAS } from "./lista-cuentas-esqueleto";
import { useBajaConDeshacer } from "../_hooks/use-baja-con-deshacer";

// Diferido: trae el menú de Radix, que la primera pintura de la lista no necesita.
const CuentaMenu = dynamic(() => import("./cuenta-menu").then((m) => ({ default: m.CuentaMenu })), {
  ssr: false,
  loading: () => <span className="h-7 w-7 flex-none" />,
});

/** El cero va en gris: lo que se busca con la vista es la cuenta que se mueve. */
function Cifra({ rotulo, valor, cargando }: { rotulo: string; valor: number | undefined; cargando: boolean }) {
  return (
    <div className="flex flex-col-reverse justify-end">
      <dt className={ROTULO_DATO}>{rotulo}</dt>
      <dd
        className={cn(
          "tf-tnum font-display text-tf-display font-semibold",
          !valor && "text-muted-foreground font-normal",
        )}
      >
        {cargando ? (
          <span className="flex h-[1lh] items-center">
            <Skeleton className="h-5 w-8 rounded-sm" />
          </span>
        ) : (
          formatNumber(valor)
        )}
      </dd>
    </div>
  );
}

function Organos({ cuenta }: { cuenta: Cuenta }) {
  const organos = cuenta.organos ?? [];
  // Una cuenta de un órgano que se llama como él no necesita repetirlo.
  if (organos.length === 1 && organos[0].organo_nombre === cuenta.nombre) return null;
  if (organos.length === 1) {
    return <span className="text-tf-meta text-muted-foreground block truncate">{organos[0].organo_nombre}</span>;
  }
  return <span className="text-tf-meta text-muted-foreground block">{organos.length} órganos</span>;
}

function QueCuentan({ resumen }: { resumen: CuentasResumen }) {
  const filas: { cifra: string; ambito: CuentasResumen["ambito_abiertas"] }[] = [
    { cifra: "Abiertas", ambito: resumen.ambito_abiertas },
    { cifra: "Última publicación", ambito: resumen.ambito_ultima_publicacion },
    { cifra: "Vencen", ambito: resumen.ambito_vencen },
    { cifra: "Oportunidades", ambito: resumen.ambito_oportunidades },
  ];
  return (
    <details className="text-tf-meta text-muted-foreground">
      <summary className="text-foreground cursor-pointer font-medium select-none">Qué cuentan estas cifras</summary>
      <dl className="mt-2 grid gap-2 sm:grid-cols-2">
        {filas.map(({ cifra, ambito }) => (
          <div key={cifra}>
            <dt className="text-foreground font-medium">{cifra}</dt>
            <dd>
              {ambito.ventana} {ambito.universo}
            </dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

/** Los datos de cada ficha, para el vacío: los mismos rótulos que lleva. */
const DE_CADA_CUENTA = [
  { titulo: "Abiertas", descripcion: "Sus licitaciones tecnológicas con el plazo abierto." },
  { titulo: "Vencen en 12 meses", descripcion: "Los contratos que terminan en ese tiempo." },
  { titulo: "Oportunidades", descripcion: "Las que tu equipo tiene activas." },
  { titulo: "Última publicación", descripcion: "El día en que vimos su licitación más reciente." },
];

export function ListaCuentas({
  puedeEscribir,
  onNueva,
}: {
  puedeEscribir: boolean;
  onNueva?: React.MouseEventHandler<HTMLButtonElement>;
}) {
  // `isPending` y no `isLoading`: mientras no se sabe la organización, la
  // consulta está retenida e `isLoading` daba la lista por vacía.
  const { data, isPending, isError, error, refetch } = useCuentas();
  const resumen = useCuentasResumen();
  const { dejarDeSeguir, pendiente } = useBajaConDeshacer();
  const [editando, setEditando] = React.useState<Cuenta | null>(null);
  const cuentas = data ?? [];
  // F1.6 — etiquetas de todas las cuentas en una sola petición, y de la misma
  // organización que las cuentas: hasta 2026-09-25 la lista salía de la
  // personal y las etiquetas de la activa.
  const etiquetas =
    useEtiquetasDe(
      "cuenta",
      cuentas.map((cuenta) => String(cuenta.id)),
    ).data ?? {};
  const porCuenta = React.useMemo(() => {
    const mapa = new Map<number, CuentaResumen>();
    for (const fila of resumen.data?.filas ?? []) mapa.set(fila.cuenta_id, fila);
    return mapa;
  }, [resumen.data]);

  if (isPending) return <ListaCuentasEsqueleto />;
  if (isError) {
    return <PanelError title="No se pudieron cargar las cuentas" error={error} onRetry={() => void refetch()} />;
  }

  if (cuentas.length === 0) {
    // Vacío declarado y con la acción al lado: una tabla en blanco se lee como
    // que la pantalla está rota, no como que todavía no hay nada.
    return (
      <div className={SUPERFICIE_PANEL}>
        <PanelEmpty
          size="pagina"
          title="Tu equipo todavía no sigue ninguna cuenta"
          hint="Crea una cuenta con los órganos de un cliente y todo el equipo recibirá en la campana sus publicaciones nuevas y los contratos que entren en sus últimos seis meses."
          action={
            onNueva ? (
              <Button onClick={onNueva}>
                <Plus aria-hidden="true" />
                Nueva cuenta
              </Button>
            ) : undefined
          }
          muestra={DE_CADA_CUENTA}
        />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <ul className={REJILLA_CUENTAS}>
        {cuentas.map((cuenta) => {
          // Sin fila no hay dato (una cuenta recién creada con el resumen aún por
          // refrescar, o el resumen caído): «—», no un cero ni «sin publicaciones».
          const fila = resumen.isError ? undefined : porCuenta.get(cuenta.id);
          const aplicadas = etiquetas[String(cuenta.id)];
          return (
            <li key={cuenta.id} className={cn(SUPERFICIE_PANEL, "flex flex-col p-5 pb-3")}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <Link
                    href={`/cuentas/${cuenta.id}`}
                    className="font-display text-tf-lede hover:text-primary block font-semibold text-pretty hover:underline"
                  >
                    {cuenta.nombre}
                  </Link>
                  <Organos cuenta={cuenta} />
                  {cuenta.nota && <p className="text-tf-meta text-muted-foreground line-clamp-2">{cuenta.nota}</p>}
                </div>
                {puedeEscribir && (
                  <CuentaMenu
                    nombre={cuenta.nombre}
                    onEditar={() => setEditando(cuenta)}
                    onDejar={() =>
                      dejarDeSeguir(
                        cuenta,
                        (aplicadas ?? []).map((etiqueta) => etiqueta.id),
                      )
                    }
                    pendiente={pendiente}
                  />
                )}
              </div>
              {/* `mt-auto`: las cifras de una fila de fichas quedan a la misma altura. */}
              <dl className="mt-auto grid grid-cols-[1fr_1.3fr_1fr] gap-x-4 pt-5 pb-4">
                <Cifra rotulo="Abiertas" valor={fila?.abiertas} cargando={resumen.isLoading} />
                <Cifra rotulo="Vencen en 12 meses" valor={fila?.vencen} cargando={resumen.isLoading} />
                <Cifra rotulo="Oportunidades" valor={fila?.oportunidades_activas} cargando={resumen.isLoading} />
              </dl>
              <div className="border-divider-subtle flex min-h-11 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t pt-2">
                <div className="text-tf-meta text-muted-foreground flex items-center gap-1.5">
                  Última publicación
                  {resumen.isLoading ? (
                    <Skeleton className="h-3 w-16 rounded-sm" />
                  ) : (
                    <span className="text-foreground tf-tnum font-medium">
                      {!fila
                        ? EMPTY
                        : fila.ultima_publicacion
                          ? formatDate(fila.ultima_publicacion)
                          : "Sin publicaciones"}
                    </span>
                  )}
                </div>
                <div className="-mr-2 ml-auto flex flex-wrap items-center gap-1.5">
                  <EtiquetaChips etiquetas={aplicadas} />
                  {puedeEscribir && (
                    <EtiquetasEditor
                      objetoTipo="cuenta"
                      objetoId={String(cuenta.id)}
                      aplicadas={aplicadas}
                      descripcion={cuenta.nombre}
                      soloIcono
                    />
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>

      {resumen.data && <QueCuentan resumen={resumen.data} />}

      {editando && (
        <EditarCuentaDialog
          cuenta={editando}
          open
          onOpenChange={(abierto) => {
            if (!abierto) setEditando(null);
          }}
        />
      )}
    </div>
  );
}
