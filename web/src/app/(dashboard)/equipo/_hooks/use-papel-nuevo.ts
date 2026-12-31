"use client";

import * as React from "react";
import { useSubirDocumento } from "@/hooks/use-biblioteca";
import { usePoliticaAdjuntos } from "@/hooks/use-pursuit-adjuntos";
import { validarFichero } from "@/lib/adjuntos";
import { type Certificacion, mismoNombre, ponerPapel } from "../_lib/papeles";
import { useLeerCertificado, useSaveOrganizationCapabilities } from "./use-organization-capacidad";

interface Leido {
  fichero: File;
  papel: Certificacion;
  renueva?: Certificacion;
  /** Sin poder leerlo, o a petición: se escribe a mano. */
  aMano: boolean;
  /** Por qué hay que escribirlo, si no fue a petición. */
  aviso?: string;
}

/**
 * Un papel desde que se suelta su PDF hasta que queda declarado: se lee qué es y
 * hasta cuándo vale, se confirma y se guarda en el perfil y, si el entorno guarda
 * ficheros, también en la biblioteca.
 */
export function usePapelNuevo(organizationId: number) {
  const politica = usePoliticaAdjuntos();
  const leer = useLeerCertificado(organizationId);
  const declarar = useSaveOrganizationCapabilities(organizationId);
  const subir = useSubirDocumento(organizationId);
  const [leido, setLeido] = React.useState<Leido | null>(null);
  const [rechazo, setRechazo] = React.useState<string | null>(null);
  const [guardado, setGuardado] = React.useState<{ nombre: string; cumplia?: number } | null>(null);
  const almacen = politica.data?.almacen_disponible ?? false;

  const soltar = async (fichero: File, renueva?: Certificacion) => {
    setLeido(null);
    setGuardado(null);
    const cabe = politica.data ? validarFichero(fichero, politica.data) : null;
    const esPdf = fichero.type === "application/pdf" || /\.pdf$/i.test(fichero.name);
    if (!esPdf) return setRechazo("Tiene que ser un PDF.");
    if (cabe && !cabe.ok) return setRechazo(cabe.motivo);
    setRechazo(null);
    const vacio: Certificacion = { nombre: "", tipo: "certificacion_tecnica", ambito: "company", vigente_hasta: null };
    try {
      const { tipo, nombre, vigente_hasta: hasta } = await leer.mutateAsync(fichero);
      const papel = {
        ...(renueva ?? { ...vacio, ...(tipo ? { tipo } : {}), nombre: nombre ?? "" }),
        vigente_hasta: hasta ?? null,
      };
      const esOtro =
        renueva &&
        tipo &&
        nombre &&
        (tipo !== renueva.tipo || (tipo === "certificacion_tecnica" && !mismoNombre(nombre, renueva.nombre)));
      const falta = esOtro
        ? `Este PDF parece «${nombre}», no «${renueva.nombre}». Revísalo antes de guardar.`
        : !papel.nombre
          ? "No hemos sabido qué certifica. Escríbelo tú."
          : hasta
            ? undefined
            : "No hemos encontrado hasta cuándo vale. Ponlo tú, o déjalo sin fecha si no caduca.";
      setLeido({ fichero, renueva, papel, aMano: Boolean(falta), aviso: falta });
    } catch {
      setLeido({
        fichero,
        renueva,
        papel: renueva ? { ...renueva, vigente_hasta: null } : vacio,
        aMano: true,
        aviso: "No hemos podido leer este PDF. Escribe qué es y hasta cuándo vale.",
      });
    }
  };

  /**
   * `cumplia` es a cuántos concursos se llegaba antes, para decir después cuántas ventanas
   * se encienden; `undefined` si aún no se sabía.
   */
  const guardar = async (cumplia?: number) => {
    if (!leido) return;
    const papel = { ...leido.papel, nombre: leido.papel.nombre.trim() };
    try {
      await declarar.mutateAsync(({ certificaciones = [] }) => ({
        certificaciones: ponerPapel(certificaciones, papel, leido.renueva),
      }));
    } catch {
      return; // El aviso lo da el global de mutaciones, con el `errorTitle` del hook.
    }
    setLeido(null);
    setGuardado({ nombre: papel.nombre, cumplia });
    if (almacen)
      subir.mutate({
        fichero: leido.fichero,
        contentType: "application/pdf",
        datos: { titulo: papel.nombre, tipo: "certificado", vigente_hasta: papel.vigente_hasta ?? null },
      });
  };

  return {
    almacen,
    leido,
    rechazo,
    guardado,
    leyendo: leer.isPending,
    guardando: declarar.isPending,
    soltar,
    guardar,
    corregir: (cambio: Partial<Certificacion>) =>
      setLeido((actual) => actual && { ...actual, aMano: true, papel: { ...actual.papel, ...cambio } }),
    descartar: () => setLeido(null),
  };
}
