"use client";

import * as React from "react";
import { Check, FileText } from "lucide-react";
import { MARCO } from "@/components/layout/marco";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrganizationSettings, useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import type { Organization } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { MARCA_SIMBOLO, MARCA_VIEWBOX } from "@/lib/marca";
import { cn } from "@/lib/utils";
import { useOrganizationNifs } from "../../_hooks/use-organization-capacidad";
import type { Alcance } from "../../_lib/alcance";
import { ENLACE } from "../personas/ficha-persona";

type Datos = Schemas["DatosLicitador"];
type CampoTexto = Exclude<keyof Datos, "pyme">;

/** Lo que se ve en la tarjeta. El teléfono y la persona de contacto van en su formulario. */
const CAMPOS: readonly { campo: CampoTexto; rotulo: string; ejemplo: string }[] = [
  { campo: "domicilio", rotulo: "Domicilio", ejemplo: "Calle Mayor, 1" },
  { campo: "email", rotulo: "Correo", ejemplo: "ofertas@empresa.es" },
  { campo: "firmante_nombre", rotulo: "Quien firma", ejemplo: "Nombre y apellidos" },
  { campo: "firmante_cargo", rotulo: "Cargo de quien firma", ejemplo: "Gerencia" },
  { campo: "persona_contacto", rotulo: "Persona de contacto", ejemplo: "Nombre y apellidos" },
  { campo: "telefono", rotulo: "Teléfono", ejemplo: "976 000 000" },
];

/** La tarjeta de la empresa: con ella los documentos de cada oferta se rellenan solos. */
export function Tarjeta({
  organizacion,
  canManage,
  documentos,
  onCambiarDatos,
  onCambiarNif,
}: {
  organizacion: Organization;
  canManage: boolean;
  /** Qué documentos rellena y qué dato de la empresa le falta a cada uno. */
  documentos: NonNullable<Alcance["documentos"]>;
  onCambiarDatos: () => void;
  onCambiarNif: () => void;
}) {
  const ajustes = useOrganizationSettings(organizacion.id);
  const identidad = useOrganizationNifs(organizacion.id, canManage);
  const nifs = identidad.data?.nifs ?? [];
  const principal = nifs.find((fila) => fila.principal) ?? nifs[0];
  const datos = ajustes.data?.datos_licitador;
  const faltan = new Set(documentos.flatMap((documento) => documento.faltan));
  const vacio = CAMPOS.find(({ campo }) => !datos?.[campo]);

  return (
    <section aria-labelledby="tarjeta" className="min-w-0 space-y-4">
      <h2 id="tarjeta" className="font-display text-tf-title md:text-tf-display font-semibold text-balance">
        {!documentos.length
          ? "Tu tarjeta"
          : faltan.size === 0
            ? "Tu tarjeta está completa"
            : faltan.size === 1
              ? "A tu tarjeta le falta un dato"
              : `A tu tarjeta le faltan ${faltan.size} datos`}
      </h2>
      {ajustes.isPending ? (
        <Skeleton className="h-60 w-full rounded-xl" />
      ) : ajustes.isError ? (
        <PanelError
          title="No se pudieron cargar los datos de tu empresa"
          error={ajustes.error}
          onRetry={() => void ajustes.refetch()}
        />
      ) : (
        <div className={cn(MARCO, "text-tf-body space-y-5 rounded-xl p-5.5")}>
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <h3 className="font-display text-tf-title font-semibold text-balance">
                {principal?.razon_social || organizacion.name}
              </h3>
              {!canManage ? (
                <p className="text-rail-muted">El NIF solo lo ve quien administra la organización.</p>
              ) : identidad.isPending ? (
                <Skeleton className="mt-1 h-5 w-32" />
              ) : identidad.isError ? (
                <p role="alert">
                  No se pudo leer el NIF.{" "}
                  <button type="button" className={cn(ENLACE, "cursor-pointer")} onClick={() => identidad.refetch()}>
                    Reintentar
                  </button>
                </p>
              ) : (
                <p className="text-rail-muted">
                  {principal ? <span className="font-mono">{principal.nif} </span> : null}
                  <button type="button" className={cn(ENLACE, "cursor-pointer")} onClick={onCambiarNif}>
                    {!principal
                      ? "Pon el NIF de tu empresa"
                      : nifs.length === 1
                        ? "Cambiar"
                        : nifs.length === 2
                          ? "y otro NIF"
                          : `y otros ${nifs.length - 1} NIF`}
                  </button>
                </p>
              )}
            </div>
            <svg viewBox={MARCA_VIEWBOX} aria-hidden="true" className="text-cumbre-cima size-8 flex-none">
              <path d={MARCA_SIMBOLO} fill="currentColor" />
            </svg>
          </div>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-4">
            {CAMPOS.filter(({ campo }) => datos?.[campo] || campo === vacio?.campo).map((campo) => (
              <div key={campo.campo} className="min-w-0">
                <dt className="text-rail-muted">{campo.rotulo}</dt>
                <dd className="font-medium break-words">
                  {datos?.[campo.campo] ||
                    (canManage ? (
                      <DatoQueFalta key={campo.campo} organizationId={organizacion.id} {...campo} />
                    ) : (
                      "Sin poner"
                    ))}
                </dd>
              </div>
            ))}
          </dl>
          {canManage ? (
            <button type="button" className={cn(ENLACE, "diana-tactil cursor-pointer")} onClick={onCambiarDatos}>
              {datos ? "Cambiar los datos" : "Ponerlos todos"}
            </button>
          ) : null}
        </div>
      )}
      {documentos.length ? (
        <div className="text-tf-body space-y-3">
          <p className="font-medium">
            {faltan.size === 0
              ? "En cada oferta se rellenan solos:"
              : `Con ${faltan.size === 1 ? "él" : "ellos"}, en cada oferta se rellenan solos:`}
          </p>
          <ul className="flex flex-wrap gap-2">
            {documentos.map(({ plantilla, nombre, faltan: suyos }) => (
              <Pista key={plantilla} contenido={suyos.length ? `Falta: ${suyos.join(", ")}` : null}>
                <li
                  className={cn(
                    "flex min-h-10 items-center gap-2 rounded-md px-3 py-1.5 font-medium",
                    suyos.length ? "bg-sol/30 text-warning" : "bg-accent text-success",
                  )}
                >
                  <FileText className="size-4 flex-none" aria-hidden="true" />
                  {plantilla === "deuc" ? "DEUC" : nombre}
                  <span className="sr-only">{suyos.length ? `, falta ${suyos.join(", ")}` : ", completo"}</span>
                </li>
              </Pista>
            ))}
          </ul>
          <p className="text-muted-foreground">El DNI no se guarda: se escribe al firmar.</p>
        </div>
      ) : null}
    </section>
  );
}

/** El primer hueco se rellena ahí mismo. */
function DatoQueFalta({
  organizationId,
  campo,
  rotulo,
  ejemplo,
}: {
  organizationId: number;
  campo: CampoTexto;
  rotulo: string;
  ejemplo: string;
}) {
  const guardar = useUpdateOrganizationSettings(organizationId);
  const [valor, setValor] = React.useState("");
  return (
    <form
      className="flex gap-1.5 pt-1"
      onSubmit={(evento) => {
        evento.preventDefault();
        const escrito = valor.trim();
        // El error lo da el aviso global de mutaciones, con el `errorTitle` del hook.
        if (escrito)
          guardar.mutate(({ datos_licitador: guardados }) => ({ datos_licitador: { ...guardados, [campo]: escrito } }));
      }}
    >
      <Input
        type={campo === "email" ? "email" : campo === "telefono" ? "tel" : "text"}
        aria-label={rotulo}
        placeholder={ejemplo}
        value={valor}
        maxLength={200}
        autoComplete="off"
        className="border-sol h-11 min-w-0 border-2"
        onChange={({ target }) => setValor(target.value)}
      />
      <Button
        type="submit"
        size="icon"
        className="bg-sol text-sol-foreground hover:bg-sol/90 size-11 flex-none"
        aria-label={`Guardar ${rotulo.toLowerCase()}`}
        disabled={guardar.isPending || !valor.trim()}
      >
        <Check aria-hidden="true" />
      </Button>
    </form>
  );
}
