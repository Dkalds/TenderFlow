"use client";

/**
 * Las organizaciones que usan Outvey: en qué paso está cada una, qué señal da y
 * cómo va el piloto.
 *
 * El paso, las señales y el orden de salida (las que dan señales, primero) los
 * decide la API. Aquí se busca, se reordena y se despliega una fila para ver a
 * sus miembros, sus oportunidades y por qué retiró las que retiró.
 */

import { useMemo, useState } from "react";
import { Panel, PanelError, PanelTitle, SectionTitle, StatCell, StatStrip } from "@/components/console/panel";
import { DataTable } from "@/components/ui/data-table";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { foldText, formatNumber } from "@/lib/utils";
import { useOrganizaciones, type PanelClientes } from "../../_hooks/use-organizaciones";
import { NombrePersona, OrganizacionDetalle, contar, type AbrirFicha } from "./organizacion-detalle";
import { COLUMNAS, FilaDesplegada } from "./organizaciones-columnas";

function Tira({ panel }: { panel?: PanelClientes }) {
  const { resumen, piloto } = panel ?? {};
  const loading = !panel;
  return (
    <StatStrip columns={4}>
      <StatCell
        loading={loading}
        label="Organizaciones"
        value={formatNumber(resumen?.total)}
        hint="Sin contar las del administrador"
      />
      <StatCell
        loading={loading}
        label="Activas"
        value={formatNumber(resumen?.activas)}
        hint={resumen && `Alguien entró en los últimos ${resumen.dias_activa} días`}
      />
      <StatCell
        loading={loading}
        label="Paradas"
        value={formatNumber(resumen?.paradas)}
        tono={resumen?.paradas ? "warning" : undefined}
        hint={resumen && `${resumen.dias_parada} días o más sin que entre nadie`}
      />
      <StatCell
        loading={loading}
        label="Piloto, esta semana"
        value={piloto && `${formatNumber(piloto.esta_semana)} de ${formatNumber(piloto.organizaciones_objetivo)}`}
        hint={piloto && `Racha: ${piloto.racha} de ${piloto.semanas_objetivo} semanas seguidas`}
      />
    </StatStrip>
  );
}

function Notas({ panel: { piloto, resumen, omitidas } }: { panel: PanelClientes }) {
  return (
    <div className="text-tf-meta text-muted-foreground mt-6 max-w-prose space-y-2">
      <p>
        El piloto cumple cuando al menos {piloto.organizaciones_objetivo} organizaciones, las mismas, usan Outvey{" "}
        {piloto.semanas_objetivo} semanas seguidas. Cuenta abrir una oportunidad, moverla o trabajar en ella. Abrir una
        ficha desde el resumen también debería contar, pero no queda registrado: la cifra puede quedarse corta.
        Organizaciones que cumplieron en cada una de las {piloto.semanas.length} últimas semanas, hasta esta:{" "}
        <span className="tf-tnum">{piloto.semanas.map((semana) => semana.organizaciones).join(", ")}</span>.
      </p>
      <p>
        Lo que hace un administrador de Outvey en la organización de un cliente no cuenta, ni como último uso ni para el
        piloto. De quien cierra la sesión solo queda el día en que entró, así que su último uso pudo ser posterior. «Sin
        registro» es que no queda ningún acceso guardado: los antiguos se borran.
      </p>
      <p>
        Los avisos son licitaciones distintas que las alertas de la organización dejaron en la campana en los últimos{" "}
        {resumen.dias_avisos} días. La que alguien ya tenía por otra de sus organizaciones cuenta solo en esa. Usado es
        que alguien la abrió como oportunidad o la descartó.
      </p>
      {omitidas > 0 && (
        <p>
          {contar(omitidas, "organización no sale", "organizaciones no salen")} en la lista: son cuentas cerradas o
          espacios personales sin oportunidades de quien ya está en un equipo.
        </p>
      )}
    </div>
  );
}

export function OrganizacionesCard({ onAbrirFicha }: { onAbrirFicha: AbrirFicha }) {
  const { data, error, refetch } = useOrganizaciones();
  const [busqueda, setBusqueda] = useState("");
  const [abierta, setAbierta] = useState<number | null>(null);
  const fila = useMemo(
    () => ({ abierta, alternar: (id: number) => setAbierta((previa) => (previa === id ? null : id)) }),
    [abierta],
  );

  const visibles = useMemo(() => {
    const buscado = foldText(busqueda.trim());
    const todas = data?.organizaciones ?? [];
    if (!buscado) return todas;
    return todas.filter((org) =>
      foldText([org.nombre, ...org.miembros.map((miembro) => miembro.nombre)].join(" ")).includes(buscado),
    );
  }, [data, busqueda]);

  if (error) {
    return <PanelError title="No se pudieron cargar las organizaciones" error={error} onRetry={() => void refetch()} />;
  }

  return (
    <div className="space-y-6">
      <Tira panel={data} />
      <Panel>
        <PanelTitle as="h2" title="Organizaciones" hint="Las que dan alguna señal, primero" />
        {!data ? (
          <div className="space-y-3">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : (
          <>
            <Input
              type="search"
              data-search-input
              aria-label="Buscar por organización o persona"
              placeholder="Buscar por organización o persona"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              className="mb-3 w-full sm:w-72"
            />
            <FilaDesplegada.Provider value={fila}>
              <DataTable
                columns={COLUMNAS}
                data={visibles}
                rowNoun="organizaciones"
                emptyMessage={
                  data.organizaciones.length === 0
                    ? "Aún no hay ninguna organización con cuentas activas."
                    : "Ninguna organización coincide con la búsqueda."
                }
                renderDetail={(org) =>
                  abierta === org.id && (
                    <OrganizacionDetalle org={org} diasAvisos={data.resumen.dias_avisos} onAbrirFicha={onAbrirFicha} />
                  )
                }
              />
            </FilaDesplegada.Provider>
            {data.truncado && (
              <p className="text-tf-meta text-warning mt-3">
                Se listan {formatNumber(data.limite)} organizaciones como mucho y hay más: las cifras de arriba cuentan
                todas, pero la búsqueda solo mira estas.
              </p>
            )}
            {data.sin_abrir.length > 0 && (
              <div className="mt-6">
                <SectionTitle as="h3" hint={formatNumber(data.sin_abrir.length)}>
                  Tienen cuenta y aún no han abierto la consola
                </SectionTitle>
                <ul className="text-tf-meta flex flex-wrap gap-x-4 gap-y-1">
                  {data.sin_abrir.map((persona) => (
                    <li key={persona.user_id}>
                      <NombrePersona persona={persona} onAbrirFicha={onAbrirFicha} />
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <Notas panel={data} />
          </>
        )}
      </Panel>
    </div>
  );
}
