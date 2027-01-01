"use client";

import { useMetaFilters } from "@/hooks/use-meta-filters";
import { resolverCodigo } from "@/lib/procedimientos";
import type { Ficha } from "../_lib/ficha";

/** El nombre de un procedimiento por su código. El catálogo solo se pide si la ficha trae alguno. */
export function useNombreProcedimiento({ procedimiento }: Ficha): (codigo: string) => string {
  const { data: meta } = useMetaFilters(Boolean(procedimiento?.length));
  return (codigo) => resolverCodigo(meta, "procedimiento", codigo)?.etiqueta ?? codigo;
}
