"use client";

/**
 * Identidad fiscal de la organización (S2.1).
 *
 * Es la pantalla que hace que el cierre de una oportunidad deje de teclearse:
 * con los NIFs declarados, la ficha propone `won`/`lost` preseleccionado y
 * «contra quién» excluye a la propia casa de su ranking de competidores.
 *
 * Edita la lista entera y la manda entera, igual que el PUT del backend: no
 * hay alta ni borrado por fila. El botón «Guardar» aparece solo cuando hay un
 * cambio real, para que nadie escriba sin querer sobre lo que ya estaba bien.
 */

import * as React from "react";
import { Plus, Trash2 } from "lucide-react";
import { ApiError } from "@/lib/api-client";
import { idError } from "@/lib/forms/campo";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { AvisoCambiosSinGuardar, type Guardia } from "@/components/aviso-cambios-sin-guardar";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { ariaDeField, ERROR_CAMPO, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  type OrganizationNifIn,
  useOrganizationNifs,
  useSaveOrganizationNifs,
} from "../../_hooks/use-organization-capacidad";
import { claveNif, conLoGuardadoDespues } from "../../_lib/borrador";

function aBorrador(nifs: OrganizationNifIn[]): OrganizationNifIn[] {
  return nifs.map((fila) => ({
    nif: fila.nif,
    razon_social: fila.razon_social ?? "",
    principal: fila.principal,
  }));
}

const VACIA: OrganizationNifIn = { nif: "", razon_social: "", principal: false };

const enfocarNif = (indice: number) => document.getElementById(`nif-${indice}`)?.focus();

export function EditorNifs({
  organizationId,
  canManage,
  onGuardado,
  guardia,
}: {
  organizationId: number;
  canManage: boolean;
  onGuardado: () => void;
  guardia?: Guardia;
}) {
  const nifs = useOrganizationNifs(organizationId, canManage);
  const guardar = useSaveOrganizationNifs(organizationId);
  const [edicion, setEdicion] = React.useState<Record<"filas" | "base", OrganizationNifIn[]> | null>(null);

  const persistidos = React.useMemo(() => aBorrador(nifs.data?.nifs ?? []), [nifs.data]);
  const filas = edicion
    ? conLoGuardadoDespues(edicion.filas, edicion.base, persistidos, claveNif)
    : persistidos.length > 0
      ? persistidos
      : [VACIA];
  const [fallo, setFallo] = React.useState<{ indice: number; texto: string } | null>(null);
  const setBorrador = (nuevas: OrganizationNifIn[]) => {
    setEdicion({ filas: nuevas, base: persistidos });
    setFallo(null);
  };
  const senalar = (indice: number, texto: string) => {
    if (indice < 0) return;
    setFallo({ indice, texto });
    enfocarNif(indice);
  };
  const sucio =
    JSON.stringify(filas.filter(({ nif, razon_social }) => nif || razon_social)) !== JSON.stringify(persistidos);

  // Sin ninguno declarado, la hoja se abre para escribir el primero.
  const estrena = nifs.data !== undefined && persistidos.length === 0;
  React.useEffect(() => {
    if (estrena) enfocarNif(0);
  }, [estrena]);

  const actualizar = (indice: number, cambio: Partial<OrganizationNifIn>) => {
    setBorrador(filas.map((fila, i) => (i === indice ? { ...fila, ...cambio } : fila)));
  };

  const marcarPrincipal = (indice: number) => {
    // Uno solo: el backend rechaza dos principales con un 422, así que la UI
    // no ofrece siquiera ese estado.
    setBorrador(filas.map((fila, i) => ({ ...fila, principal: i === indice })));
  };

  const submit = async () => {
    // Las filas sin NIF no se mandan: la que lleve razón social se perdería al guardar. Y de uno
    // de menos de 4 caracteres la API no dice cuál es.
    const aMedias = filas.findIndex(({ nif, razon_social }) => (nif.trim() ? nif.trim().length < 4 : razon_social));
    if (aMedias >= 0) return senalar(aMedias, "Escribe el NIF completo de esta empresa o quita la fila.");
    try {
      await guardar.mutateAsync(
        filas
          .filter((fila) => fila.nif.trim())
          .map((fila) => ({
            nif: fila.nif.trim(),
            razon_social: fila.razon_social?.trim() || null,
            principal: fila.principal,
          })),
      );
      setEdicion(null);
      toast.success("Identidad fiscal guardada");
      onGuardado();
    } catch (error) {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6). La API
      // dice cuál rechaza: entre comillas, el que no vale; tras dos puntos, el repetido.
      const motivo = error instanceof ApiError && error.status === 422 ? error.message : "";
      senalar(
        filas.findLastIndex(
          (fila) =>
            fila.nif.trim() && (motivo.includes(`'${fila.nif.trim()}'`) || motivo.includes(`: ${claveNif(fila)}.`)),
        ),
        motivo,
      );
    }
  };

  if (!canManage) {
    return (
      <p className="text-tf-body text-muted-foreground">
        Solo el propietario o un administrador pueden ver y editar los NIF con los que la organización concurre.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      {nifs.isLoading ? (
        <Skeleton className="h-10 w-full" />
      ) : nifs.error ? (
        // Sin esto, un fallo al leer se pintaba como «ningún NIF declarado» y
        // el formulario invitaba a declarar de nuevo lo que ya estaba.
        <PanelError
          variant="inline"
          title="No se pudo cargar la identidad fiscal"
          error={nifs.error}
          onRetry={() => void nifs.refetch()}
        />
      ) : (
        <>
          {persistidos.length === 0 && (
            <p className="text-tf-meta text-muted-foreground">
              Todavía no hay ningún NIF declarado: el cierre de las oportunidades se seguirá marcando a mano.
            </p>
          )}
          {filas.map((fila, indice) => (
            <div key={indice} className="flex flex-wrap items-end gap-2">
              <Field label="NIF / CIF" htmlFor={`nif-${indice}`} className="min-w-36 flex-1">
                <Input
                  id={`nif-${indice}`}
                  value={fila.nif}
                  maxLength={32}
                  className="font-mono"
                  // Formato de ejemplo de un CIF español, no una credencial:
                  // detect-secrets lo lee como cadena hexadecimal.
                  placeholder="B12345678" // pragma: allowlist secret
                  {...ariaDeField(`nif-${indice}`, { error: fallo?.indice === indice ? fallo.texto : null })}
                  onChange={(event) => actualizar(indice, { nif: event.target.value })}
                />
              </Field>
              <Field label="Razón social" htmlFor={`razon-social-${indice}`} className="min-w-44 flex-[2]">
                <Input
                  id={`razon-social-${indice}`}
                  value={fila.razon_social ?? ""}
                  placeholder="Acme Consulting SL"
                  onChange={(event) => actualizar(indice, { razon_social: event.target.value })}
                />
              </Field>
              <Button
                type="button"
                variant={fila.principal ? "default" : "outline"}
                aria-pressed={fila.principal}
                onClick={() => marcarPrincipal(indice)}
              >
                Principal
              </Button>
              <Button
                type="button"
                size="icon"
                variant="ghost"
                aria-label={`Quitar ${fila.nif || "el NIF"}`}
                onClick={() => setBorrador(filas.filter((_, i) => i !== indice))}
              >
                <Trash2 aria-hidden="true" />
              </Button>
              {/* Bajo la fila y no dentro del campo: ahí lo subiría por encima de los demás. */}
              {fallo?.indice === indice && (
                <p id={idError(`nif-${indice}`)} className={cn(ERROR_CAMPO, "basis-full")}>
                  {fallo.texto}
                </p>
              )}
            </div>
          ))}
          {(nifs.data?.nifs ?? []).some((fila) => fila.empresa_id != null) && (
            <p className="text-tf-meta text-muted-foreground">
              Enlazado con el maestro de empresas: tu organización ya no sale como competidora en «contra quién».
            </p>
          )}
          {(nifs.data?.nifs ?? []).some((fila) => !fila.razon_social) && (
            <p className="text-tf-meta text-muted-foreground">
              Añade la razón social: con ella se reconocen como tuyos también los contratos publicados sin tu NIF.
            </p>
          )}
          <div className="flex gap-2 pt-1">
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => {
                setBorrador([...filas, VACIA]);
                setTimeout(() => enfocarNif(filas.length));
              }}
            >
              <Plus aria-hidden="true" />
              Añadir NIF
            </Button>
            {sucio && (
              <Button type="button" size="sm" onClick={submit} disabled={guardar.isPending}>
                {guardar.isPending ? "Guardando…" : "Guardar"}
              </Button>
            )}
          </div>
          <AvisoCambiosSinGuardar activo={sucio} guardia={guardia} />
        </>
      )}
    </div>
  );
}
