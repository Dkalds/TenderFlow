"use client";

/**
 * La ficha de un órgano, se siga o no: sus cifras, lo que cierra y vence en doce meses,
 * lo que apunta el equipo y cómo contrata.
 *
 * `?organo=` lleva el nombre completo y `?cuenta=` el cliente que el equipo sigue. Es la
 * misma ficha: un órgano que ya es de un cliente la abre con todos los suyos.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ChevronLeft } from "lucide-react";

import { EnlaceIr, PanelEmpty, PanelError } from "@/components/console/panel";
import { CUERPO_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { BotonSeguirOrgano } from "@/components/organos/boton-seguir-organo";
import { useFichaOrgano, useOrganosSeguidos, type FichaOrgano } from "@/hooks/use-organos";
import { useTituloPestana } from "@/hooks/use-titulo-pestana";
import { ApiError } from "@/lib/api-client";
import { hrefBuscarOrgano, hrefFichaOrgano } from "@/lib/organos";
import { hrefTodas } from "@/lib/plazo-licitaciones";
import { cn, formatNumber } from "@/lib/utils";

import { FECHAS_ESTIMADAS } from "../_lib/meses";
import { Cifras } from "./_components/cifras";
import { ComoContrata } from "./_components/como-contrata";
import { CuantoTardaEnPagar } from "./_components/cuanto-tarda-en-pagar";
import { CABECERA, COLUMNAS, CuerpoEsqueleto } from "./_components/esqueleto";
import { OrganosCliente } from "./_components/organos-cliente";
import { ProximosMeses } from "./_components/proximos-meses";
import { TuEquipo } from "./_components/tu-equipo";

/** «2 órganos, Madrid»; con uno solo, su nombre si el equipo llama al cliente de otra forma. */
function subtitulo({ nombre, organos }: FichaOrgano): string {
  const sitios = [...new Set(organos.flatMap(({ ccaa }) => ccaa ?? []))];
  const quien = organos.length > 1 ? `${formatNumber(organos.length)} órganos` : organos[0].organo;
  return [...(quien === nombre ? [] : [quien]), ...sitios].join(", ");
}

/** Lo que hace falta saber para leer las cifras: qué es estimado, o por qué son todas cero. */
function notaDeCifras({ organos }: FichaOrgano): string | null {
  if (organos.every(({ licitaciones }) => licitaciones === 0)) {
    return "Sin licitaciones que contar: las listas de contratos ya celebrados no entran en estas cifras.";
  }
  return organos.some(({ vencen }) => vencen > 0) ? FECHAS_ESTIMADAS : null;
}

/** No hay ficha que enseñar: por qué, y a dónde ir. */
function SinFicha({ organo, error, onRetry }: { organo: string | null; error: unknown; onRetry: () => void }) {
  if (error && !(error instanceof ApiError && error.status === 404)) {
    return (
      <PanelError
        title="No se pudo abrir la ficha"
        error={error}
        onRetry={onRetry}
        action={<EnlaceIr href="/organos">Ir a Órganos</EnlaceIr>}
      />
    );
  }
  if (organo) {
    return (
      <PanelEmpty
        size="pagina"
        title={`Ningún órgano se llama «${organo}»`}
        hint="Puede que sea solo una parte de su nombre."
        action={<EnlaceIr href={hrefBuscarOrgano(organo)}>{`Buscar «${organo}» en todos los órganos`}</EnlaceIr>}
      />
    );
  }
  return (
    <PanelEmpty
      size="pagina"
      title={error ? "Tu equipo ya no sigue a este cliente" : "Falta decir de qué órgano"}
      hint="Sus órganos siguen en la lista de todos, y desde ahí se abre la ficha de cada uno."
      action={<EnlaceIr href="/organos?vista=todos">Ver todos los órganos</EnlaceIr>}
    />
  );
}

export default function FichaOrganoPage() {
  const router = useRouter();
  const params = useSearchParams();
  // `organo_q` es lo que llevaban los enlaces de Mercado, y así llega su redirección.
  const organo = (params.get("organo") ?? params.get("organo_q"))?.trim() || null;
  const cuenta = Number(params.get("cuenta"));
  const cuentaId = Number.isInteger(cuenta) && cuenta > 0 ? cuenta : null;
  const cual = cuentaId != null ? { cuentaId } : organo ? { organo } : null;

  const { data: ficha, isPending, error, refetch } = useFichaOrgano(cual);
  const { data: seguidos } = useOrganosSeguidos();
  useTituloPestana(ficha?.nombre);

  // Al dejar de seguir a un cliente su cuenta desaparece: la ficha sigue por el nombre.
  const primero = ficha?.organos[0];
  const sinCuenta = cuentaId != null && seguidos && ![...seguidos.values()].some(({ id }) => id === cuentaId);
  const destino = primero && sinCuenta ? hrefFichaOrgano(primero.organo) : null;
  React.useEffect(() => {
    if (destino) router.replace(destino);
  }, [destino, router]);
  // El botón habla del cliente. Al quitarle un órgano, la ficha tarda en releerse: vale
  // cualquiera de los que siguen siendo suyos.
  const delBoton = ficha?.organos.find((o) => seguidos?.get(o.organo_norm)?.id === ficha.cuenta?.id) ?? primero;
  const conCifras = ficha?.organos.filter(({ licitaciones }) => licitaciones > 0) ?? [];

  const cargando = cual !== null && isPending;
  const nombre = ficha?.nombre ?? (cargando ? organo : null);

  return (
    // La cabecera se desplaza con el resto: el nombre de un órgano ocupa tres líneas en
    // un móvil. `relative` para que los `sr-only` cuelguen de esta caja.
    <div className="relative h-full overflow-y-auto">
      <header className={CABECERA}>
        <Link
          href="/organos"
          className="diana-tactil text-tf-meta text-muted-foreground hover:text-foreground inline-flex items-center gap-1 font-medium transition-colors"
        >
          <ChevronLeft aria-hidden="true" className="size-3.5" />
          Órganos
        </Link>
        <div className="mt-1 flex items-start gap-x-6 gap-y-3 max-md:flex-col">
          <div className="min-w-0 flex-1">
            <h1
              className={cn(
                "font-display text-tf-title md:text-tf-display max-w-[56ch] font-semibold text-balance",
                !nombre && "sr-only",
              )}
            >
              {nombre ?? "Ficha de un órgano"}
            </h1>
            {ficha && <p className="text-tf-body text-muted-foreground mt-1">{subtitulo(ficha)}</p>}
          </div>
          {delBoton && (
            <BotonSeguirOrgano organo={delBoton.organo} organoNorm={delBoton.organo_norm} alcance="cliente" principal />
          )}
        </div>
      </header>

      {ficha ? (
        <div className={cn("space-y-4", CUERPO_ESPACIO, "pt-0 md:pt-0")}>
          <div className="space-y-2">
            {ficha.organos.length > 1 ? (
              <OrganosCliente organos={ficha.organos} />
            ) : (
              <Cifras cifras={ficha.organos[0]} />
            )}
            <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
              <p className="text-tf-meta text-muted-foreground">{notaDeCifras(ficha)}</p>
              {ficha.organos.length === 1 && conCifras.length > 0 && (
                <EnlaceIr href={hrefTodas({ q: ficha.organos[0].organo })}>Buscar sus licitaciones</EnlaceIr>
              )}
            </div>
          </div>
          <div className={COLUMNAS}>
            <div className="min-w-0 space-y-4">
              <ProximosMeses ficha={ficha} />
            </div>
            <div className="min-w-0 space-y-4">
              <TuEquipo ficha={ficha} />
              <CuantoTardaEnPagar pagos={ficha.pagos} />
              {conCifras.length > 0 && <ComoContrata cliente={ficha.nombre} organos={conCifras} />}
            </div>
          </div>
        </div>
      ) : cargando ? (
        <CuerpoEsqueleto />
      ) : (
        <div className={cn(CUERPO_ESPACIO, "pt-0 md:pt-0")}>
          <SinFicha organo={cuentaId == null ? organo : null} error={error} onRetry={() => void refetch()} />
        </div>
      )}
    </div>
  );
}
