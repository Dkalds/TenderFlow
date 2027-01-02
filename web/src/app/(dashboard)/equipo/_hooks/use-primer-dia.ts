"use client";

import * as React from "react";
import { nifDejado, olvidarNif } from "@/components/onboarding/nif-de-entrada";
import { type Organization, useCreateOrganization } from "@/hooks/use-organization";
import { useOrganizationSettings } from "@/hooks/use-organization-settings";
import { type EventosProducto, registrarEvento } from "@/lib/analytics";
import { usePropuestaPorNif } from "../../mi-perfil/_hooks/use-propuesta";
import { ponerAncla } from "../_lib/ancla";
import { loConfirmado, type Marcas, reconocidaPor } from "../_lib/confirmar";
import type { Invitadas } from "./use-invitations";
import { type PropuestaImportacion, useImportarEmpresa } from "./use-importar-empresa";
import { useAlcance } from "./use-organization-capacidad";

export type Paso = "nif" | "empresa" | "nombre" | "equipo" | "hecho";
/** La empresa que se está dando de alta: desde que se pide y, ya creada, su id. */
export type EnMarcha = "creando" | number | null;

interface Estado {
  /** El que se busca en los contratos públicos. */
  nif: string | null;
  /** El último buscado: al volver atrás se corrige, no se escribe entero otra vez. */
  escrito: string;
  /** Sigue solo con el nombre: no quiso dar el NIF o, si lo hay, no se pudo buscar. */
  sinBuscar: boolean;
  ocupada: boolean;
  creada: number | null;
  /** Lo suyo que no se pudo guardar al crearla. */
  porTraer: PropuestaImportacion | null;
  /** Dejó marcada alguna tecnología. */
  vende: boolean;
  invitadas: Invitadas | null;
  /** Dónde se le preguntó el NIF. */
  desde: EventosProducto["perfil_configurado"]["alta_desde"];
}

const INICIO: Estado = {
  desde: "equipo",
  nif: null,
  escrito: "",
  sinBuscar: false,
  ocupada: false,
  creada: null,
  porTraer: null,
  vende: false,
  invitadas: null,
};

/**
 * De un NIF a una empresa creada, con su ámbito, sus contratos y su gente. Lo que se
 * lleva hecho sobrevive a que cambie la organización activa: crearla la cambia.
 */
export function usePrimerDia(organizacion: Organization, onMarcha: (nueva: EnMarcha) => void) {
  const [estado, setEstado] = React.useState((): Estado => {
    const nif = nifDejado();
    return nif ? { ...INICIO, nif, escrito: nif, desde: "resumen" } : INICIO;
  });
  // En un efecto y no al leerlo: StrictMode llama dos veces al inicializador.
  React.useEffect(olvidarNif, []);
  const cambiar = (nuevo: Partial<Estado>) => setEstado((antes) => ({ ...antes, ...nuevo }));
  const { nif, sinBuscar, ocupada, creada, porTraer, invitadas } = estado;

  // Ya con el nombre, una búsqueda que se repite sola al volver la red no le cambia el paso.
  const busqueda = usePropuestaPorNif(sinBuscar ? null : nif);
  const propuesta = busqueda.data ?? null;
  // La lista de tecnologías es la misma en todas: con la de entrada no se vacía al crear la nueva.
  const [deEntrada] = React.useState(organizacion.id);
  const disponibles = useOrganizationSettings(deEntrada);
  const alcance = useAlcance(ocupada ? null : creada);
  const crear = useCreateOrganization();
  const importar = useImportarEmpresa();

  const paso: Paso =
    creada !== null && !ocupada
      ? invitadas
        ? "hecho"
        : "equipo"
      : sinBuscar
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

  /** Guarda lo que quedó marcado, y nada más. */
  const empezar = async (nombre: string, marcas: Marcas) => {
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
    registrarEvento("perfil_configurado", {
      primera_vez: "si",
      nivel: "organizacion",
      // Si no se pudo buscar no se sabe: contarla como «nada» hincharía lo que no vemos.
      ...(!(sinBuscar && nif) && { alta: reconocidaPor(nif, propuesta) }),
      alta_desde: estado.desde,
    });
    onMarcha(id);
    // Desde ya: elegir otra mientras se guarda lo suyo también es empezar de cero.
    cambiar({ creada: id });
    // Ya existe: recargar aquí no puede volver a ofrecer crearla.
    ponerAncla("");
    const suyo = loConfirmado(nif, nombre, propuesta, marcas);
    const hayAlgo = suyo.nif !== null || suyo.tecnologias.length > 0;
    const entro = !hayAlgo || (await traer(id, suyo));
    setEstado((antes) =>
      antes.creada === id
        ? { ...antes, ocupada: false, porTraer: entro ? null : suyo, vende: suyo.tecnologias.length > 0 }
        : antes,
    );
  };

  return {
    paso,
    nif,
    propuesta,
    disponibles,
    alcance,
    buscando: nif !== null && busqueda.isPending,
    noSePudoBuscar: busqueda.isError,
    ocupada,
    creada,
    invitadas,
    faltaTraer: porTraer !== null,
    vende: estado.vende,
    trayendo: importar.isPending,
    buscar: (otro: string) => {
      if (otro === nif) void busqueda.refetch();
      else cambiar({ nif: otro, escrito: otro });
    },
    escrito: estado.escrito,
    sinBuscar,
    seguirSinBuscar: () => cambiar({ sinBuscar: true }),
    volver: () => cambiar({ nif: null, sinBuscar: false }),
    empezar,
    reintentar: async () => {
      if (creada !== null && porTraer && (await traer(creada, porTraer))) cambiar({ porTraer: null });
    },
    terminar: (invitadas: Estado["invitadas"]) => cambiar({ invitadas }),
  };
}

export type PrimerDiaEnCurso = ReturnType<typeof usePrimerDia>;
