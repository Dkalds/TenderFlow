"use client";

/**
 * Editor de una familia de lo que acredita la empresa (S2.2): papeles, facturación,
 * contratos de referencia o perfiles. Se guarda esa familia y las demás se quedan
 * como estén.
 *
 * Es dato corporativo: pertenece a la organización, no a quien lo teclea. Ni
 * viaja en el export GDPR de un usuario ni se borra con su cuenta.
 */

import * as React from "react";
import { AvisoCambiosSinGuardar, type Guardia } from "@/components/aviso-cambios-sin-guardar";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { toast } from "@/lib/toast";
import {
  type OrganizationCapabilities,
  type OrganizationCapabilitiesIn,
  useOrganizationCapabilities,
  useSaveOrganizationCapabilities,
} from "../../_hooks/use-organization-capacidad";
import { claveReferencia, conLoGuardadoDespues } from "../../_lib/borrador";
import type { Familia } from "./acredita";
import { filaDocumento } from "./capacidad-documento";
import { Filas, filaFacturacion, filaPerfil, filaReferencia, type Referencia } from "./capacidad-filas";
import { ReferenciasSugeridas } from "./referencias-sugeridas";

interface Props {
  organizationId: number;
  familia: Familia;
  onGuardado: () => void;
  guardia?: Guardia;
}

export function EditorCapacidad(props: Props) {
  const capacidad = useOrganizationCapabilities(props.organizationId);
  if (capacidad.isError)
    return (
      <PanelError
        variant="inline"
        title="No se pudo cargar lo que acredita la empresa"
        error={capacidad.error}
        onRetry={() => void capacidad.refetch()}
      />
    );
  return capacidad.data ? (
    <Formulario {...props} guardado={capacidad.data} />
  ) : (
    <Skeleton className="h-40 w-full rounded-md" />
  );
}

function Formulario({
  organizationId,
  familia,
  onGuardado,
  guardia,
  guardado,
}: Props & { guardado: OrganizationCapabilities }) {
  const guardar = useSaveOrganizationCapabilities(organizationId);
  const enElServidor = guardado.referencias ?? [];
  const [edicion, setEdicion] = React.useState<{ filas: OrganizationCapabilitiesIn[Familia]; base: Referencia[] }>();
  const setBorrador = (filas: OrganizationCapabilitiesIn[Familia]) => setEdicion({ filas, base: enElServidor });
  // De las cuatro familias, los contratos son la que también escribe la importación de una empresa.
  const borrador =
    edicion && familia === "referencias"
      ? conLoGuardadoDespues(edicion.filas as Referencia[], edicion.base, enElServidor, claveReferencia)
      : edicion?.filas;
  const formulario = React.useRef<HTMLFormElement>(null);
  // eslint-disable-next-line react-hooks/purity -- el año en curso
  const ultimoEjercicio = new Date().getFullYear() - 1;

  /** El borrador de una familia, con el tipo de la suya. */
  const de = <F extends Familia>(cual: F) => ({
    filas: (borrador ?? guardado[cual] ?? []) as NonNullable<OrganizationCapabilitiesIn[F]>,
    onChange: (filas: NonNullable<OrganizationCapabilitiesIn[F]>) => setBorrador(filas),
  });
  const referencias = de("referencias");

  const enviar = async (evento: React.FormEvent) => {
    evento.preventDefault();
    // Un importe que no se entiende llega como vacío: guardarlo borraría el que había.
    const ilegible = formulario.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    if (ilegible) {
      ilegible.focus();
      toast.error("Hay un importe que no se entiende. Escribe solo cifras, por ejemplo 450.000.");
      return;
    }
    try {
      await guardar.mutateAsync(() => ({ [familia]: borrador }));
      toast.success("Guardado. Ya cuenta para saber a qué concursos llegas.");
      onGuardado();
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  };

  return (
    <form ref={formulario} className="space-y-5" noValidate onSubmit={enviar}>
      <AvisoCambiosSinGuardar activo={borrador !== undefined} guardia={guardia} />
      {familia === "certificaciones" ? (
        <Filas
          de="papeles"
          {...de("certificaciones")}
          nueva={() => ({
            nombre: "",
            tipo: "certificacion_tecnica" as const,
            ambito: "company" as const,
            vigente_hasta: null,
          })}
          render={filaDocumento}
        />
      ) : familia === "facturacion" ? (
        <Filas
          de="facturación"
          {...de("facturacion")}
          nueva={() => ({ ejercicio: ultimoEjercicio, importe_eur: 0 })}
          render={filaFacturacion}
        />
      ) : familia === "referencias" ? (
        <>
          <ReferenciasSugeridas
            sugeridas={guardado.referencias_sugeridas ?? []}
            declaradas={referencias.filas}
            onAnadir={(nuevas) => referencias.onChange([...referencias.filas, ...nuevas])}
          />
          <Filas
            de="contratos"
            {...referencias}
            nueva={() => ({
              organo: "",
              anio: ultimoEjercicio,
              importe_eur: null,
              tecnologia: null,
              expediente_id: null,
            })}
            render={filaReferencia}
          />
        </>
      ) : (
        <Filas
          de="perfiles"
          {...de("perfiles_equipo")}
          nueva={() => ({ rol: "", anios: 0, cantidad: 1 })}
          render={filaPerfil}
        />
      )}
      <Button type="submit" disabled={guardar.isPending || !borrador}>
        {guardar.isPending ? "Guardando…" : "Guardar"}
      </Button>
    </form>
  );
}
