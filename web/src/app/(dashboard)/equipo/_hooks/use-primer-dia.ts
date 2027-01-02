"use client";

import * as React from "react";
import { type Organization, useCreateOrganization } from "@/hooks/use-organization";
import { usePropuestaPorNif } from "../../mi-perfil/_hooks/use-propuesta";
import { ponerAncla } from "../_lib/ancla";
import type { Invitadas } from "./use-invitations";
import { deLaPropuesta, type PropuestaImportacion, useImportarEmpresa } from "./use-importar-empresa";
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

  const busqueda = usePropuestaPorNif(nif);
  const propuesta = busqueda.data ?? null;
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
        : propuesta
          ? "empresa"
          : busqueda.data === null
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
    const suyo = propuesta ? deLaPropuesta(propuesta) : { nif, razon_social: nombre, tecnologias: [], referencias: [] };
    const entro = suyo.nif === null || (await traer(id, suyo));
    setEstado((antes) => (antes.creada === id ? { ...antes, ocupada: false, porTraer: entro ? null : suyo } : antes));
  };

  return {
    paso,
    nif,
    propuesta,
    alcance,
    buscando: nif !== null && busqueda.isPending,
    noSePudoBuscar: busqueda.isError,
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
