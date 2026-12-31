"use client";

import * as React from "react";
import { useAdjudicacionesEmpresa } from "@/hooks/use-empresa-competencia";
import { type Organization, useCreateOrganization } from "@/hooks/use-organization";
import { useEmpresasList } from "../../competencia/_hooks/use-maestro";
import { ponerAncla } from "../_lib/ancla";
import { nifLimpio, TOPE_CONTRATOS } from "../_lib/primer-dia";
import type { Invitadas } from "./use-invitations";
import { construirPropuestaEmpresa, type PropuestaImportacion, useImportarEmpresa } from "./use-importar-empresa";
import { useAlcance } from "./use-organization-capacidad";

export type Paso = "nif" | "empresa" | "nombre" | "equipo" | "hecho";
/** La empresa que se está dando de alta: desde que se pide y, ya creada, su id. */
export type EnMarcha = "creando" | number | null;

interface Estado {
  /** El que se busca en los contratos públicos. */
  nif: string | null;
  /** El último buscado: al volver atrás se corrige, no se escribe entero otra vez. */
  escrito: string;
  sinContratos: boolean;
  ocupada: boolean;
  creada: number | null;
  /** Lo suyo que no se pudo guardar al crearla. */
  porTraer: PropuestaImportacion | null;
  invitadas: Invitadas | null;
}

const INICIO: Estado = {
  nif: null,
  escrito: "",
  sinContratos: false,
  ocupada: false,
  creada: null,
  porTraer: null,
  invitadas: null,
};

/**
 * De un NIF a una empresa creada, con su ámbito, sus contratos y su gente. Lo que se
 * lleva hecho sobrevive a que cambie la organización activa: crearla la cambia.
 */
export function usePrimerDia(organizacion: Organization, onMarcha: (nueva: EnMarcha) => void) {
  const [estado, setEstado] = React.useState(INICIO);
  const cambiar = (nuevo: Partial<Estado>) => setEstado((antes) => ({ ...antes, ...nuevo }));
  const { nif, sinContratos, ocupada, creada, porTraer, invitadas } = estado;

  const busqueda = useEmpresasList({
    search: nif ?? "",
    page: 0,
    sort: "contratos",
    order: "desc",
    enabled: nif !== null,
  });
  const buscando = nif !== null && (busqueda.isPending || busqueda.isPlaceholderData);
  const empresa =
    nif && !buscando
      ? busqueda.data?.items.find(({ nif_canonico }) => nifLimpio(nif_canonico ?? "") === nif)
      : undefined;
  const historial = useAdjudicacionesEmpresa(empresa?.empresa_id ?? 0, `limit=${TOPE_CONTRATOS}&sort=fecha_desc`, {
    enabled: empresa !== undefined,
  });
  const contratos = empresa && !historial.isPlaceholderData ? historial.data : undefined;
  const alcance = useAlcance(ocupada ? null : creada);
  const crear = useCreateOrganization();
  const importar = useImportarEmpresa();

  const paso: Paso =
    creada !== null && !ocupada
      ? invitadas
        ? "hecho"
        : "equipo"
      : sinContratos
        ? "nombre"
        : empresa
          ? "empresa"
          : nif && !buscando && !busqueda.isLoadingError
            ? "nombre"
            : "nif";

  // Con la suya ya creada, elegir otra en el selector es empezar de cero.
  const [activa, setActiva] = React.useState(organizacion.id);
  if (activa !== organizacion.id) {
    setActiva(organizacion.id);
    if (creada !== null && creada !== organizacion.id) setEstado(INICIO);
  }

  /** Dice si entró. El aviso del fallo es del hook. */
  const traer = (organizationId: number, propuesta: PropuestaImportacion) =>
    importar.mutateAsync({ ...propuesta, organizationId }).then(
      () => true,
      () => false,
    );

  const empezar = async (nombre: string) => {
    onMarcha("creando");
    cambiar({ ocupada: true });
    let id: number;
    try {
      id = (await crear.mutateAsync(nombre)).id;
    } catch {
      onMarcha(null);
      cambiar({ ocupada: false });
      return;
    }
    onMarcha(id);
    // Desde ya: elegir otra mientras se guarda lo suyo también es empezar de cero.
    cambiar({ creada: id });
    // Ya existe: recargar aquí no puede volver a ofrecer crearla.
    ponerAncla("");
    const suyo = empresa
      ? construirPropuestaEmpresa(empresa, contratos?.items ?? [])
      : { nif, razon_social: nombre, tecnologias: [], cpvs: [], ccaas: [], referencias: [] };
    const entro = suyo.nif === null || (await traer(id, suyo));
    setEstado((antes) => (antes.creada === id ? { ...antes, ocupada: false, porTraer: entro ? null : suyo } : antes));
  };

  return {
    paso,
    nif,
    empresa,
    contratos,
    historial,
    alcance,
    buscando,
    noSePudoBuscar: nif !== null && busqueda.isLoadingError,
    ocupada,
    creada,
    invitadas,
    faltaTraer: porTraer !== null,
    trayendo: importar.isPending,
    buscar: (otro: string) => {
      if (otro === nif) void busqueda.refetch();
      else cambiar({ nif: otro, escrito: otro });
    },
    escrito: estado.escrito,
    sinContratos: () => cambiar({ sinContratos: true }),
    volver: () => cambiar({ nif: null, sinContratos: false }),
    empezar,
    reintentar: async () => {
      if (creada !== null && porTraer && (await traer(creada, porTraer))) cambiar({ porTraer: null });
    },
    terminar: (invitadas: Estado["invitadas"]) => cambiar({ invitadas }),
  };
}

export type PrimerDiaEnCurso = ReturnType<typeof usePrimerDia>;
