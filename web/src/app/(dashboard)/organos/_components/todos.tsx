"use client";

import * as React from "react";
import Link from "next/link";

import { PanelEmpty, PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { BotonSeguirOrgano } from "@/components/organos/boton-seguir-organo";
import { Button } from "@/components/ui/button";
import { CabeceraOrdenable } from "@/components/ui/cabecera-ordenable";
import { Th } from "@/components/ui/table";
import type { Cuenta } from "@/hooks/use-cuentas";
import { useOrganos, useOrganosSeguidos, type OrdenOrganos, type OrganoFila } from "@/hooks/use-organos";
import { useFilterParams } from "@/lib/filters";
import { hrefFichaOrgano } from "@/lib/organos";
import { cn, formatCompactCurrency, formatDate, formatNumber } from "@/lib/utils";

import { FECHAS_ESTIMADAS, SIN_AGREGADAS } from "../_lib/meses";
import { ListaEsqueleto } from "./lista-esqueleto";

// En tableta quedan las cuatro primeras, y las fijas miden lo que piden su rótulo y su botón.
const COLUMNAS: { clave: OrdenOrganos; rotulo: string; ancho: string }[] = [
  { clave: "nombre", rotulo: "Órgano", ancho: "lg:w-[40%]" },
  { clave: "licitaciones", rotulo: "Licitaciones", ancho: "w-32 lg:w-[10%]" },
  { clave: "importe", rotulo: "Importe", ancho: "w-28 lg:w-[10%]" },
  { clave: "abiertas", rotulo: "Abiertas", ancho: "w-28 lg:w-[8%]" },
  { clave: "vencen", rotulo: "Vencen en 12 meses", ancho: "max-lg:hidden lg:w-[10%]" },
  { clave: "publicacion", rotulo: "Publicó", ancho: "max-lg:hidden lg:w-[10%]" },
];

const CELDA = "border-divider-subtle border-b px-3";
// La cifra acaba donde su rótulo, que deja a su derecha el sitio de la flecha de orden.
const CIFRA = cn(CELDA, "pr-7 text-right max-md:hidden");
const CIFRA_ANCHA = cn(CIFRA, "max-lg:hidden");

const cuantas = (n: number, una: string, varias: string) => `${formatNumber(n)} ${n === 1 ? una : varias}`;

function Fila({ fila, cuenta }: { fila: OrganoFila; cuenta: Cuenta | undefined }) {
  // Con un solo órgano, el cliente es él mismo.
  const cliente = (cuenta?.organos?.length ?? 0) > 1 ? cuenta?.nombre : undefined;
  const sitio = cliente ? (fila.ccaa ? `${fila.ccaa}, dentro de ${cliente}` : `Dentro de ${cliente}`) : fila.ccaa;
  const enEstrecho = [
    fila.ccaa,
    cuantas(fila.licitaciones, "licitación", "licitaciones"),
    fila.abiertas > 0 && cuantas(fila.abiertas, "abierta", "abiertas"),
  ];
  return (
    <tr className="hover:bg-primary-hover max-md:border-divider-subtle transition-colors duration-110 max-md:flex max-md:items-center max-md:gap-3 max-md:border-b max-md:px-4 max-md:py-3 max-md:last:border-b-0 md:h-14">
      <th
        scope="row"
        className={cn(
          CELDA,
          "py-2 text-left font-normal max-md:min-w-0 max-md:flex-1 max-md:border-0 max-md:p-0 md:pl-5",
        )}
      >
        <Link
          href={hrefFichaOrgano(fila.organo)}
          className="diana-tactil hover:text-primary line-clamp-2 font-medium hover:underline"
        >
          {fila.organo}
        </Link>
        {sitio && <span className="text-tf-meta text-muted-foreground block truncate max-md:hidden">{sitio}</span>}
        <span className="text-tf-meta text-muted-foreground block md:hidden">
          {enEstrecho.filter(Boolean).join(", ")}
        </span>
      </th>
      <td className={CIFRA}>{formatNumber(fila.licitaciones)}</td>
      <td className={CIFRA}>{formatCompactCurrency(fila.importe)}</td>
      <td className={cn(CIFRA, fila.abiertas === 0 && "text-muted-foreground")}>{formatNumber(fila.abiertas)}</td>
      <td className={cn(CIFRA_ANCHA, fila.vencen === 0 && "text-muted-foreground")}>{formatNumber(fila.vencen)}</td>
      <td className={cn(CIFRA_ANCHA, "text-muted-foreground")}>{formatDate(fila.ultima_publicacion)}</td>
      <td className={cn(CELDA, "text-right max-md:flex-none max-md:border-0 max-md:p-0 md:pr-5")}>
        <BotonSeguirOrgano organo={fila.organo} organoNorm={fila.organo_norm} alcance="organo" />
      </td>
    </tr>
  );
}

/** Todos los órganos que publican en el ámbito, se sigan o no: se buscan, se ordenan y se siguen. */
export default function Todos({ buscar, onQuitarBusqueda }: { buscar: string; onQuitarBusqueda: () => void }) {
  const [orden, setOrden] = React.useState<{ clave: OrdenOrganos; desc: boolean }>({
    clave: "licitaciones",
    desc: true,
  });
  const organos = useOrganos({ buscar, orden: orden.clave, desc: orden.desc });
  const seguidos = useOrganosSeguidos().data;
  const conFiltros = Object.keys(useFilterParams()).length > 0;

  if (organos.isPending) return <ListaEsqueleto />;
  if (!organos.data) {
    return (
      <PanelError
        title="No se pudieron cargar los órganos"
        error={organos.error}
        onRetry={() => void organos.refetch()}
      />
    );
  }

  const filas = organos.data.pages.flatMap((pagina) => pagina.items ?? []);
  const { total } = organos.data.pages[organos.data.pages.length - 1];
  if (filas.length === 0) {
    // El vacío es de la búsqueda anterior: de esta aún no se sabe nada.
    if (organos.isPlaceholderData) return <ListaEsqueleto />;
    return (
      <div className={SUPERFICIE_PANEL}>
        {buscar ? (
          <PanelEmpty
            size="pagina"
            title={`${conFiltros ? "Con estos filtros, ningún" : "Ningún"} órgano se llama «${buscar}»`}
            hint={
              conFiltros
                ? "Prueba con menos palabras, con el nombre de la ciudad o sin los filtros de arriba."
                : "Prueba con menos palabras o con el nombre de la ciudad."
            }
            action={
              <Button variant="outline" onClick={onQuitarBusqueda}>
                Quitar la búsqueda
              </Button>
            }
          />
        ) : (
          <PanelEmpty
            size="pagina"
            title="Ningún órgano publica con estos filtros"
            hint="Amplía las fechas o quita alguno de los filtros de arriba."
          />
        )}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div
        aria-busy={organos.isPlaceholderData || undefined}
        className={cn(
          SUPERFICIE_PANEL,
          "relative overflow-hidden transition-opacity",
          organos.isPlaceholderData && "opacity-60",
        )}
      >
        <table
          aria-label="Todos los órganos"
          className="text-tf-body w-full border-separate border-spacing-0 tabular-nums max-md:block md:table-fixed"
        >
          <thead className="max-md:hidden">
            <tr className="[&>th]:border-divider [&>th]:h-11 [&>th]:border-b [&>th]:px-3 [&>th]:first:pl-5">
              {COLUMNAS.map(({ clave, rotulo, ancho }) => (
                <CabeceraOrdenable
                  key={clave}
                  columnKey={clave}
                  label={rotulo}
                  numeric={clave !== "nombre"}
                  activeKey={orden.clave}
                  dir={orden.desc ? "desc" : "asc"}
                  // Las cifras, de más a menos; el nombre, por la A. Al repetir, al revés.
                  onSort={(pulsada) =>
                    setOrden((actual) => ({
                      clave: pulsada,
                      desc: actual.clave === pulsada ? !actual.desc : pulsada !== "nombre",
                    }))
                  }
                  className={cn(ancho, "[&>button]:text-inherit")}
                />
              ))}
              <Th className="w-36 lg:w-[12%]">
                <span className="sr-only">Seguimiento</span>
              </Th>
            </tr>
          </thead>
          <tbody className="max-md:block">
            {filas.map((fila) => (
              <Fila key={fila.organo_norm} fila={fila} cuenta={seguidos?.get(fila.organo_norm)} />
            ))}
          </tbody>
        </table>
      </div>
      <div className="text-tf-meta text-muted-foreground flex flex-wrap items-center justify-center gap-x-4 gap-y-2">
        <span aria-live="polite">
          {organos.isFetchNextPageError
            ? "No se pudieron cargar más órganos"
            : filas.length < total
              ? `${formatNumber(filas.length)} de ${formatNumber(total)} órganos`
              : cuantas(total, "órgano", "órganos")}
        </span>
        {organos.hasNextPage && (
          <Button
            variant="outline"
            size="sm"
            className="diana-tactil"
            disabled={organos.isFetchingNextPage}
            onClick={() => void organos.fetchNextPage()}
          >
            {organos.isFetchingNextPage ? "Cargando…" : "Mostrar más"}
          </Button>
        )}
        <p className="w-full text-center text-pretty">
          {SIN_AGREGADAS}
          {/* En estrecho la lista no dice lo que vence. */}
          <span className="max-lg:hidden"> {FECHAS_ESTIMADAS}</span>
        </p>
      </div>
    </div>
  );
}
