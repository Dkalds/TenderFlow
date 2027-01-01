"use client";

/**
 * Pestaña «Identidad» del dossier: quién es la empresa en el maestro.
 *
 * Es lo que la ficha del maestro (Competencia › Empresas, hasta 2026-10 el
 * espacio `/empresas`) enseñaba y el dossier no: NIF canónico,
 * grupo, alias vistos en fuente y relaciones de UTE. No depende del ámbito ni
 * del periodo —es el registro, no la actividad—, así que no los lee.
 *
 * Cuando la ficha suma varias identidades del maestro, dice cuáles. Competencia
 * agrupa como un solo competidor las que comparten NIF o nombre normalizado
 * (`_prepare_company_identity` en `services/analytics/competitors.py`), sin
 * fusionarlas en el maestro, que las conserva por separado. Sin esta pestaña,
 * las cifras del dossier y las de cada fila del maestro no cuadraban y nada
 * explicaba por qué.
 *
 * La consulta es la misma que usa el maestro (`empresasKeys.detail`), así que
 * las dos pantallas comparten caché.
 */

import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";

import { EnlaceIr, PanelError, SUPERFICIE_PANEL, SectionTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useIdentidadesEmpresa } from "@/hooks/use-empresa-competencia";
import type { Schemas } from "@/lib/api-types";
import { cn, formatNumber } from "@/lib/utils";

import { titularIdentidad } from "@/app/(dashboard)/competencia/_lib/analisis";

import { CompanyBanda } from "./company-banda";

type EmpresaDetalle = Schemas["EmpresaDetail"];

/** Alias que se pintan antes de resumir el resto en «+N más». */
const ALIAS_VISIBLES = 12;

export function CompanyIdentidad({ empresaIds }: { empresaIds: number[] }) {
  // Cada fallo se dice en su tarjeta (PanelError).
  const consultas = useIdentidadesEmpresa(empresaIds);
  const nombres = new Set(consultas.flatMap((c) => c.data?.aliases.map((a) => a.alias_normalizado) ?? []));

  return (
    <>
      <CompanyBanda
        titular={
          consultas.some((c) => c.isLoading)
            ? null
            : // Con una sin cargar, la cuenta de nombres se quedaría corta.
              consultas.every((c) => c.data)
              ? titularIdentidad(nombres.size, empresaIds.length)
              : ["Quién es en el registro", null]
        }
      >
        {empresaIds.length > 1 && (
          <p className="text-tf-body text-rail-foreground max-w-3xl">
            Esta ficha suma {formatNumber(empresaIds.length)} identidades del maestro. Competencia las cuenta como un
            solo competidor porque comparten NIF o nombre normalizado; el maestro las conserva por separado.
          </p>
        )}
      </CompanyBanda>
      <div className="grid items-start gap-4 px-4 pt-6 pb-14 md:px-6 xl:grid-cols-2">
        {consultas.map((consulta, indice) => (
          <IdentidadTarjeta key={empresaIds[indice]} consulta={consulta} />
        ))}
      </div>
    </>
  );
}

function IdentidadTarjeta({ consulta }: { consulta: UseQueryResult<EmpresaDetalle> }) {
  if (consulta.isLoading) return <Skeleton className="h-44 w-full rounded-xl" />;
  if (consulta.isError || !consulta.data) {
    // La ruta de la petición va en el «Detalle técnico» plegado (la trae el
    // error de la API), no en el texto visible.
    return (
      <PanelError
        title="No se pudo cargar esta identidad"
        error={consulta.error ?? undefined}
        onRetry={() => void consulta.refetch()}
      />
    );
  }

  const empresa = consulta.data;
  // Los NIF con los que la empresa aparece en fuente además del canónico: son
  // los que explican que Competencia la junte con otra identidad.
  const otrosNif = [
    ...new Set(
      empresa.aliases
        .map((alias) => alias.nif_variante)
        .filter((nif): nif is string => Boolean(nif) && nif !== empresa.nif_canonico),
    ),
  ];
  const aliasOcultos = empresa.aliases.length - ALIAS_VISIBLES;
  const tituloId = `identidad-${empresa.empresa_id}`;

  return (
    <section aria-labelledby={tituloId} className={cn(SUPERFICIE_PANEL, "space-y-4 p-5")}>
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h3 id={tituloId} className="font-display text-tf-title font-semibold">
            {empresa.nombre_canonico}
          </h3>
          {empresa.es_ute ? <Badge variant="info">UTE</Badge> : null}
          {empresa.es_pyme ? <Badge variant="secondary">PYME</Badge> : null}
        </div>
        <dl className="text-tf-body mt-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5">
          <dt className="text-muted-foreground">NIF</dt>
          <dd className={cn(empresa.nif_canonico && "font-mono")}>{empresa.nif_canonico ?? "Sin NIF canónico"}</dd>
          {otrosNif.length > 0 && (
            <>
              <dt className="text-muted-foreground">Otros NIF en fuente</dt>
              <dd className="font-mono">{otrosNif.join(", ")}</dd>
            </>
          )}
          {empresa.grupo && (
            <>
              <dt className="text-muted-foreground">Grupo</dt>
              <dd>{empresa.grupo}</dd>
            </>
          )}
          <dt className="text-muted-foreground">Id del maestro</dt>
          <dd className="font-mono">{empresa.empresa_id}</dd>
        </dl>
      </div>

      {empresa.aliases.length > 0 && (
        <div>
          <SectionTitle hint={formatNumber(empresa.aliases.length)} className="mb-2">
            Alias vistos en fuente
          </SectionTitle>
          <ul className="flex flex-wrap gap-1.5">
            {empresa.aliases.slice(0, ALIAS_VISIBLES).map((alias, indice) => (
              <li
                key={`${alias.alias_normalizado}-${indice}`}
                className="bg-muted text-tf-meta text-muted-foreground rounded-md px-2 py-0.5"
              >
                {alias.alias_normalizado}
              </li>
            ))}
            {aliasOcultos > 0 && (
              <li className="text-tf-meta text-muted-foreground self-center">+{formatNumber(aliasOcultos)} más</li>
            )}
          </ul>
        </div>
      )}

      <Relacionadas titulo="Miembros de la UTE" empresas={empresa.ute_miembros} />
      <Relacionadas titulo="Participa en UTEs" empresas={empresa.participa_en_utes} />

      <EnlaceIr
        href={`/competencia?vista=empresas&q=${encodeURIComponent(empresa.nif_canonico ?? empresa.nombre_canonico)}`}
      >
        Ver en el maestro
      </EnlaceIr>
    </section>
  );
}

/** Empresas enlazadas por una UTE, cada una hacia su propia ficha. */
function Relacionadas({ titulo, empresas }: { titulo: string; empresas: Schemas["EmpresaRef"][] }) {
  if (!empresas.length) return null;
  return (
    <div>
      <SectionTitle className="mb-2">{titulo}</SectionTitle>
      <ul className="text-tf-body flex flex-wrap gap-x-4 gap-y-1.5">
        {empresas.map((relacionada) => (
          <li key={relacionada.empresa_id}>
            <Link
              href={`/competencia/empresa/${relacionada.empresa_id}`}
              className="text-primary hover:text-foreground transition-colors"
            >
              {relacionada.nombre_canonico}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
