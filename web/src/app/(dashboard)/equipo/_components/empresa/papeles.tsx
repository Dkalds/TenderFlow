"use client";

import * as React from "react";
import { FileText, Upload } from "lucide-react";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useBiblioteca, useDescargarDocumento } from "@/hooks/use-biblioteca";
import { medidas } from "@/lib/medidas";
import { cn } from "@/lib/utils";
import { useOrganizationCapabilities } from "../../_hooks/use-organization-capacidad";
import { usePapelNuevo } from "../../_hooks/use-papel-nuevo";
import type { Alcance } from "../../_lib/alcance";
import {
  type Certificacion,
  hastaCuando,
  loDemasGuardado,
  loQueLeQueda,
  mesesDelEje,
  pdfDe,
  titularDePapeles,
  type Vigencia,
} from "../../_lib/papeles";
import { ENLACE } from "../personas/ficha-persona";
import { SoltarPapel } from "./soltar-papel";

/** Los papeles de la empresa en un eje de un año: cuánto le queda a cada uno y dónde está su PDF. */
export function Papeles({
  organizationId,
  canManage,
  alcance,
  onCambiar,
  onBiblioteca,
}: {
  organizationId: number;
  canManage: boolean;
  alcance?: Alcance;
  onCambiar: () => void;
  onBiblioteca: () => void;
}) {
  const capacidad = useOrganizationCapabilities(organizationId);
  const biblioteca = useBiblioteca(organizationId);
  const descargar = useDescargarDocumento(organizationId);
  const nuevo = usePapelNuevo(organizationId);
  const selector = React.useRef<HTMLInputElement>(null);
  const [renueva, setRenueva] = React.useState<Certificacion>();
  const vigencias = capacidad.data?.vigencias ?? [];
  const avisos = alcance?.papeles ?? [];
  const demas = loDemasGuardado(biblioteca.data ?? []);

  const elegirPdf = (de?: Vigencia) => {
    setRenueva(
      de && capacidad.data?.certificaciones?.find(({ tipo, nombre }) => tipo === de.tipo && nombre === de.nombre),
    );
    selector.current?.click();
  };

  return (
    <section
      id="capacidad"
      tabIndex={-1}
      aria-labelledby="papeles"
      className="min-w-0 space-y-4 rounded-md outline-offset-8"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id="papeles" className="font-display text-tf-title md:text-tf-display font-semibold text-balance">
          {capacidad.data ? titularDePapeles(vigencias, avisos.length) : "Tus papeles"}
        </h2>
        {canManage && vigencias.length ? (
          <button type="button" className={cn(ENLACE, "diana-tactil cursor-pointer")} onClick={onCambiar}>
            Cambiar la lista
          </button>
        ) : null}
      </div>
      {capacidad.isPending ? (
        <Skeleton className="h-64 w-full rounded-md" />
      ) : capacidad.isError ? (
        <PanelError
          title="No se pudo cargar lo que acredita la empresa"
          error={capacidad.error}
          onRetry={() => void capacidad.refetch()}
        />
      ) : vigencias.length ? (
        <div>
          <Eje />
          <ul className="max-md:divide-divider max-md:divide-y">
            {vigencias.map((vigencia) => {
              const documento = pdfDe(biblioteca.data ?? [], vigencia.nombre);
              const aviso = avisos.find(({ nombre }) => nombre === vigencia.nombre);
              return (
                <li
                  key={`${vigencia.tipo}-${vigencia.nombre}`}
                  className="text-tf-body grid grid-cols-[minmax(0,1fr)_2.75rem] items-center gap-x-3 gap-y-1 py-2 md:min-h-12 md:grid-cols-[13rem_minmax(0,1fr)_2.75rem] md:gap-x-6 md:py-1"
                >
                  <span className="font-medium text-pretty max-md:col-start-1">{vigencia.nombre}</span>
                  <div className="min-w-0 max-md:col-start-1">
                    <Barra vigencia={vigencia} />
                    {aviso ? (
                      <p className="text-warning pt-0.5">
                        Caduca antes de que cierre {aviso.organo ?? `«${aviso.titulo}»`}.{" "}
                        {canManage ? (
                          <button
                            type="button"
                            className={cn(ENLACE, "cursor-pointer")}
                            onClick={() => elegirPdf(vigencia)}
                          >
                            Renovar
                          </button>
                        ) : null}
                      </p>
                    ) : null}
                  </div>
                  <span className="max-md:col-start-2 max-md:row-span-2 max-md:row-start-1">
                    {documento && nuevo.almacen ? (
                      <Button
                        size="icon"
                        variant="ghost"
                        className="text-primary size-11"
                        aria-label={`Descargar el PDF de ${vigencia.nombre}`}
                        disabled={descargar.isPending}
                        onClick={() => descargar.mutate(documento)}
                      >
                        <FileText aria-hidden="true" />
                      </Button>
                    ) : canManage ? (
                      <Button
                        size="icon"
                        variant="ghost"
                        className="text-warning size-11"
                        aria-label={
                          nuevo.almacen
                            ? `Subir el PDF de ${vigencia.nombre}`
                            : `Leer la caducidad de ${vigencia.nombre} de su PDF`
                        }
                        onClick={() => elegirPdf(vigencia)}
                      >
                        <Upload aria-hidden="true" />
                      </Button>
                    ) : null}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      ) : (
        <p className="text-tf-body text-muted-foreground max-w-prose text-pretty">
          Certificaciones como la ISO 27001 o el ENS, estar al corriente con Hacienda y con la Seguridad Social, el
          ROLECE… Con ellos sabemos a qué concursos llegas.
          {canManage ? null : " Los declara quien administra la organización."}
        </p>
      )}
      {canManage && capacidad.data ? (
        <SoltarPapel nuevo={nuevo} alcance={alcance} selector={selector} renueva={renueva} onElegir={elegirPdf} />
      ) : null}
      <p className="text-tf-body text-pretty">
        {demas ? `También guardas ${demas}, a mano para la próxima oferta. ` : null}
        <button type="button" className={cn(ENLACE, "diana-tactil cursor-pointer")} onClick={onBiblioteca}>
          {demas || !canManage ? "Abrir la biblioteca" : "Guardar currículos y memorias para la próxima oferta"}
        </button>
      </p>
    </section>
  );
}

function Eje() {
  // El cuerpo solo se monta en el navegador: la página espera a saber la organización.
  const [meses] = React.useState(() => mesesDelEje(new Date()));
  return (
    <div
      aria-hidden="true"
      className="text-tf-meta text-muted-foreground hidden justify-between pr-[4.25rem] pl-[14.5rem] md:flex"
    >
      <span>hoy</span>
      {meses.map((mes) => (
        <span key={mes}>{mes}</span>
      ))}
    </div>
  );
}

function Barra({ vigencia }: { vigencia: Vigencia }) {
  const texto = hastaCuando(vigencia);
  if (vigencia.estado === "sin_caducidad")
    return (
      <span className="border-input text-muted-foreground flex h-7 items-center rounded-sm border border-dashed px-2.5">
        {texto}
      </span>
    );
  const pct = loQueLeQueda(vigencia);
  // Hasta media barra, la fecha no cabe dentro.
  const dentro = pct >= 50;
  return (
    <span className="tf-tnum flex h-7 items-center gap-2 font-medium">
      <span
        ref={medidas({ width: `${Math.max(pct, 2)}%` })}
        className={cn(
          "flex h-full flex-none items-center justify-end rounded-sm px-2.5",
          vigencia.estado === "caducado"
            ? "bg-destructive"
            : vigencia.estado === "caduca_pronto"
              ? "bg-sol text-sol-foreground"
              : "bg-estrato-2",
          !dentro && "px-0",
        )}
      >
        {dentro ? texto : null}
      </span>
      {dentro ? null : (
        <span className={cn("whitespace-nowrap", vigencia.estado === "caducado" && "text-destructive")}>{texto}</span>
      )}
    </span>
  );
}
