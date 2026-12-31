"use client";

/**
 * Las columnas de la tabla de organizaciones.
 *
 * Son constantes, y la fila desplegada llega por contexto: con columnas creadas
 * en cada render, la tabla vuelve a montar las celdas y el botón que se acaba de
 * pulsar pierde el foco del teclado.
 */

import { createContext, useContext } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { DataTableColumnDef } from "@/components/ui/data-table";
import { foldText, formatNumber } from "@/lib/utils";
import type { OrganizacionCliente } from "../../_hooks/use-organizaciones";
import { UltimoUso, contar, totalOportunidades } from "./organizacion-detalle";

/** Qué organización está desplegada y cómo cambiarla. */
export const FilaDesplegada = createContext<{ abierta: number | null; alternar: (id: number) => void }>({
  abierta: null,
  alternar: () => {},
});

/** En el orden en que se recorren: es también el de la columna. */
const PASOS: Record<OrganizacionCliente["paso"], string> = {
  // No «nadie ha entrado»: los accesos antiguos se borran.
  sin_entrar: "Sin accesos",
  sin_tecnologias: "Sin tecnologías",
  sin_avisos: "Sin alertas",
  sin_oportunidades: "Sin oportunidades",
  en_uso: "En uso",
};
const ORDEN_PASOS = Object.keys(PASOS);

function CeldaOrganizacion({ org }: { org: OrganizacionCliente }) {
  const { abierta, alternar } = useContext(FilaDesplegada);
  const desplegada = abierta === org.id;
  const Chevron = desplegada ? ChevronDown : ChevronRight;
  return (
    <div className="min-w-44">
      <Button
        variant="ghost"
        size="sm"
        className="text-tf-body -ml-2.5 h-auto min-h-7 py-1 text-left whitespace-normal md:h-auto"
        aria-expanded={desplegada}
        onClick={() => alternar(org.id)}
      >
        <Chevron aria-hidden="true" />
        {org.nombre}
      </Button>
      <div className="text-tf-meta text-muted-foreground flex flex-wrap items-center gap-1.5">
        {org.propietario && org.propietario !== org.nombre && <span>{org.propietario}</span>}
        {org.personal && (
          <Badge variant="secondary" size="sm">
            Personal
          </Badge>
        )}
        {org.interna && (
          <Badge variant="outline" size="sm">
            Del administrador
          </Badge>
        )}
      </div>
    </div>
  );
}

/** Un recuento y, si lo hay, el matiz que lo explica. */
function Recuento({ valor, matiz }: { valor: number; matiz?: string | false }) {
  return (
    <span className="tf-tnum whitespace-nowrap">
      {formatNumber(valor)}
      {matiz && <span className="text-muted-foreground"> · {matiz}</span>}
    </span>
  );
}

export const COLUMNAS: DataTableColumnDef<OrganizacionCliente>[] = [
  {
    id: "organizacion",
    accessorFn: (org) => foldText(org.nombre),
    header: "Organización",
    cell: ({ row }) => <CeldaOrganizacion org={row.original} />,
  },
  {
    id: "senales",
    accessorFn: (org) => org.senales.length,
    header: "Señales",
    cell: ({ row: { original: org } }) =>
      org.senales.length === 0 ? (
        <span className="text-muted-foreground">—</span>
      ) : (
        <ul className="text-tf-meta text-warning min-w-52 space-y-0.5">
          {org.senales.map((senal) => (
            <li key={senal} className="first-letter:uppercase">
              {senal}
            </li>
          ))}
        </ul>
      ),
  },
  {
    id: "paso",
    accessorFn: (org) => ORDEN_PASOS.indexOf(org.paso),
    header: "Paso",
    cell: ({ row: { original: org } }) => (
      <Badge variant={org.paso === "en_uso" ? "success" : "neutral"} size="sm">
        {PASOS[org.paso]}
      </Badge>
    ),
  },
  {
    id: "ultimo_uso",
    accessorFn: (org) => org.ultima_actividad ?? "",
    header: "Último uso",
    cell: ({ row: { original: org } }) => <UltimoUso valor={org.ultima_actividad} />,
  },
  {
    id: "miembros",
    accessorFn: (org) => org.miembros.length,
    header: "Miembros",
    cell: ({ getValue }) => <Recuento valor={getValue<number>()} />,
  },
  {
    accessorKey: "avisos",
    header: "Avisos",
    cell: ({ row: { original: org } }) => (
      <Recuento valor={org.avisos} matiz={org.avisos > 0 && contar(org.avisos_usados, "usado", "usados")} />
    ),
  },
  {
    id: "oportunidades",
    accessorFn: totalOportunidades,
    header: "Oportunidades",
    cell: ({ row: { original: org } }) => (
      <Recuento
        valor={totalOportunidades(org)}
        matiz={org.oportunidades.retiradas > 0 && contar(org.oportunidades.retiradas, "retirada", "retiradas")}
      />
    ),
  },
];
