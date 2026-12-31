"use client";

import * as React from "react";
import Link from "next/link";

import { PanelEmpty, PanelError, ROTULO_DATO, SUPERFICIE_PANEL } from "@/components/console/panel";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { BotonSeguirOrgano } from "@/components/organos/boton-seguir-organo";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import { Th } from "@/components/ui/table";
import { useCuentas, useCuentasResumen, type Cuenta, type CuentaResumen } from "@/hooks/use-cuentas";
import { useEtiquetasDe, type EtiquetaAplicada } from "@/hooks/use-etiquetas";
import { useRolActivo } from "@/hooks/use-organization";
import { hrefFichaCuenta, hrefFichaOrgano } from "@/lib/organos";
import { cn, EMPTY, formatDate, formatNumber } from "@/lib/utils";

import { FECHAS_ESTIMADAS } from "../_lib/meses";
import { EjeMeses, FranjaMeses, LeyendaFranja } from "./franja-meses";
import { ListaEsqueleto } from "./lista-esqueleto";

const CELDA = "border-divider-subtle border-b px-3 max-md:border-0 max-md:p-0";

/** El cero va en gris: lo que se busca con la vista es el cliente que se mueve. */
function Cifra({ rotulo, valor }: { rotulo: string; valor: number | undefined }) {
  return (
    <td className={cn(CELDA, "text-right max-md:order-1 max-md:text-left")}>
      <span className={cn("font-display text-tf-display font-semibold", !valor && "text-muted-foreground font-normal")}>
        {formatNumber(valor)}
      </span>
      <span aria-hidden="true" className={cn(ROTULO_DATO, "block md:hidden")}>
        {rotulo}
      </span>
    </td>
  );
}

/** Qué órganos junta: ninguno que decir si es uno y se llama como el cliente. */
function subtitulo({ nombre, organos = [] }: Cuenta): string | null {
  if (organos.length > 1) return `${formatNumber(organos.length)} órganos`;
  const unico = organos[0]?.organo_nombre;
  return unico && unico !== nombre ? unico : null;
}

function Fila({
  cuenta,
  resumen,
  etiquetas,
}: {
  cuenta: Cuenta;
  /** Falta en un cliente recién añadido, o si las cifras no cargan: «—», que no es un cero. */
  resumen: CuentaResumen | undefined;
  etiquetas: readonly EtiquetaAplicada[] | undefined;
}) {
  const sub = subtitulo(cuenta);
  const ultima = resumen?.ultima;
  return (
    <tr className="max-md:border-divider-subtle max-md:grid max-md:grid-cols-[3.75rem_3.75rem_1fr_auto] max-md:items-end max-md:gap-x-4 max-md:gap-y-3 max-md:border-b max-md:px-4 max-md:py-3.5 max-md:last:border-b-0 md:h-[86px]">
      <th scope="row" className={cn(CELDA, "text-left font-normal max-md:col-span-3 max-md:self-start md:pl-5")}>
        <Link
          // Un id negativo es un alta que el servidor aún no ha contestado: su ficha es la del órgano.
          href={cuenta.id > 0 ? hrefFichaCuenta(cuenta.id) : hrefFichaOrgano(cuenta.organo_nombre)}
          className="diana-tactil font-display text-tf-lede hover:text-primary line-clamp-2 font-semibold hover:underline"
        >
          {cuenta.nombre}
        </Link>
        <span className="mt-0.5 flex min-w-0 items-center gap-1.5">
          {sub && <span className="text-tf-meta text-muted-foreground truncate">{sub}</span>}
          <EtiquetaChips etiquetas={etiquetas} className="flex-none max-md:hidden" />
        </span>
      </th>
      <Cifra rotulo="Abiertas" valor={resumen?.abiertas} />
      <Cifra rotulo="Vencen" valor={resumen?.vencen} />
      <td className={cn(CELDA, "max-md:order-1 max-md:col-span-2 md:pl-7")}>
        {resumen ? <FranjaMeses plazos={resumen.plazos ?? []} fechasFin={resumen.fechas_fin ?? []} /> : EMPTY}
      </td>
      <td className={cn(CELDA, "max-md:hidden md:pl-5")}>
        {ultima ? (
          <>
            <EnlaceFicha idExterno={ultima.id_externo} className="hover:text-primary line-clamp-2">
              <TituloLicitacion titulo={ultima.titulo ?? "Sin título publicado"} />
            </EnlaceFicha>
            <span className="text-tf-meta text-muted-foreground">{formatDate(ultima.fecha)}</span>
          </>
        ) : (
          <span className="text-muted-foreground">{resumen ? "Nada todavía" : EMPTY}</span>
        )}
      </td>
      <td className={cn(CELDA, "text-right max-md:self-start md:pr-5")}>
        <BotonSeguirOrgano organo={cuenta.organo_nombre} organoNorm={cuenta.organo_norm} alcance="cliente" />
      </td>
    </tr>
  );
}

/**
 * Los clientes que sigue el equipo, con lo que pasa en cada uno: qué tienen abierto, qué
 * les vence en doce meses y lo último que han publicado. Delante, el que publicó hace menos.
 */
export default function Seguidos({ onVerTodos }: { onVerTodos: () => void }) {
  const soloLee = useRolActivo() === "viewer";
  const cuentas = useCuentas();
  const resumen = useCuentasResumen();
  const etiquetas = useEtiquetasDe(
    "cuenta",
    (cuentas.data ?? []).filter(({ id }) => id > 0).map(({ id }) => String(id)),
  ).data;
  const filas = React.useMemo(() => {
    const suyo = new Map((resumen.data?.filas ?? []).map((fila) => [fila.cuenta_id, fila]));
    // Sin resumen es que se acaba de seguir: va delante, para que se vea llegar.
    const fecha = (id: number) => (suyo.has(id) ? (suyo.get(id)?.ultima?.fecha ?? "") : "9999");
    return (cuentas.data ?? [])
      .toSorted((a, b) => fecha(b.id).localeCompare(fecha(a.id)))
      .map((cuenta) => ({ cuenta, resumen: suyo.get(cuenta.id) }));
  }, [cuentas.data, resumen.data]);

  if (cuentas.isError) {
    return (
      <PanelError
        title="No se pudieron cargar los órganos que sigues"
        error={cuentas.error}
        onRetry={() => void cuentas.refetch()}
      />
    );
  }
  // El orden sale del resumen: pintar antes la lista la haría saltar al llegar.
  if (cuentas.isPending || resumen.isPending) return <ListaEsqueleto alta />;
  if (filas.length === 0) {
    return (
      <div className={SUPERFICIE_PANEL}>
        <PanelEmpty
          size="pagina"
          title={soloLee ? "Tu equipo todavía no sigue ningún órgano" : "Todavía no sigues ningún órgano"}
          hint={`${soloLee ? "Cuando siga a uno," : "Sigue a uno y"} aquí verás sus plazos, los contratos que le vencen y lo último que ha publicado.`}
          action={<Button onClick={onVerTodos}>Ver todos los órganos</Button>}
        />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {resumen.isError && (
        <PanelError
          title="No se pudieron cargar las cifras"
          error={resumen.error}
          onRetry={() => void resumen.refetch()}
        />
      )}
      <div className={cn(SUPERFICIE_PANEL, "relative overflow-hidden")}>
        <table
          aria-label="Órganos que sigue tu equipo"
          className="text-tf-body w-full border-separate border-spacing-0 tabular-nums max-md:block md:table-fixed"
        >
          <thead className="max-md:sr-only">
            <tr className="[&>th]:border-divider [&>th]:border-b [&>th]:py-3">
              <Th className="w-[28%] pr-3 pl-5 text-left">Órgano o cliente</Th>
              <Th className="w-[8%] px-3 text-right">Abiertas</Th>
              <Th className="w-[9%] px-3 text-right">Vencen en 12 meses</Th>
              <Th className="pr-3 pl-7 text-left">
                <EjeMeses />
              </Th>
              <Th className="w-[21%] pr-3 pl-5 text-left">Lo último que ha publicado</Th>
              <Th className="w-[12%] pr-5 pl-3">
                <span className="sr-only">Seguimiento</span>
              </Th>
            </tr>
          </thead>
          <tbody className="max-md:block">
            {filas.map(({ cuenta, resumen: suyo }) => (
              <Fila key={cuenta.id} cuenta={cuenta} resumen={suyo} etiquetas={etiquetas?.[String(cuenta.id)]} />
            ))}
          </tbody>
        </table>
      </div>
      <div className="text-tf-meta text-muted-foreground flex flex-wrap items-center gap-x-5 gap-y-1.5">
        <LeyendaFranja />
        <p>{FECHAS_ESTIMADAS}</p>
        <p className="2xl:ml-auto">
          Tu equipo recibe un aviso cuando publican y cuando a un contrato le quedan seis meses.
        </p>
      </div>
    </div>
  );
}
