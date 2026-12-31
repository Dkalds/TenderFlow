"use client";

/**
 * Empresa: a cuántos concursos abiertos llegas con lo que acreditas y con qué te
 * presentas. Lo mira cualquiera del equipo; lo cambia quien administra.
 *
 * Cada tema se edita en su hoja, y la hoja abierta está en el fragmento de la URL:
 * el resto de la consola enlaza a la que toca (`#nif`, `#datos-oferta`…).
 */

import * as React from "react";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { Plus } from "lucide-react";
import { PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import type { Organization } from "@/hooks/use-organization";
import { useOrganizationSettings } from "@/hooks/use-organization-settings";
import { useMediaQuery } from "@/hooks/use-media-query";
import { cn, formatCurrency } from "@/lib/utils";
import { useAlcance, useOrganizationCapabilities } from "../../_hooks/use-organization-capacidad";
import { useSaltoAlPanel } from "../../_hooks/use-salto-al-panel";
import { ponerAncla } from "../../_lib/ancla";
import { type Alcance, estadoCon, titularDeAlcance } from "../../_lib/alcance";
import { ANCLA_NUEVA, anclaDe, type Editor, editorDe } from "../../_lib/editores";
import { CrearOrganizacion } from "../crear-organizacion";
import { ENLACE } from "../personas/ficha-persona";
import { Acredita } from "./acredita";
import { Ciudad, Leyenda, type Mirada } from "./ciudad";
import { Papeles } from "./papeles";
import { PrimerasLicitaciones } from "./primeras-licitaciones";
import { Tarjeta } from "./tarjeta";
import { YSiTuvieras } from "./y-si-tuvieras";

const Hoja = dynamic(() => import("./hoja").then((modulo) => modulo.Hoja), { ssr: false });

export function EmpresaView({ organizacion, canManage }: { organizacion: Organization; canManage: boolean }) {
  // Next estrena objeto con cada URL, también si solo cambia el fragmento.
  useSearchParams();
  const ancla = window.location.hash.slice(1);
  const editor = editorDe(ancla, canManage, organizacion.is_personal);
  const abrir = (cual: Editor) => ponerAncla(anclaDe(cual));
  return (
    <>
      {organizacion.is_personal || ancla === ANCLA_NUEVA ? (
        <SinEmpresa organizacion={organizacion} canManage={canManage} onAbrir={abrir} />
      ) : (
        <Empresa organizacion={organizacion} canManage={canManage} onAbrir={abrir} />
      )}
      {editor ? (
        <Hoja
          key={editor}
          editor={editor}
          organizationId={organizacion.id}
          canManage={canManage}
          onCerrar={() => ponerAncla("")}
        />
      ) : null}
    </>
  );
}

function Empresa({
  organizacion,
  canManage,
  onAbrir,
}: {
  organizacion: Organization;
  canManage: boolean;
  onAbrir: (editor: Editor) => void;
}) {
  const contenido = React.useRef<HTMLDivElement>(null);
  useSaltoAlPanel(contenido, organizacion.id);
  const alcance = useAlcance(organizacion.id);
  const capacidad = useOrganizationCapabilities(organizacion.id);
  const [marcadas, setMarcadas] = React.useState<ReadonlySet<string>>(new Set());
  const [elegida, setElegida] = React.useState<Mirada | null>(null);
  const ancha = useMediaQuery("(min-width: 48rem)");
  const { data } = alcance;
  const mirada = elegida ?? (data ? loPrimeroQueMirar(data, ancha) : null);
  const titular = data ? titularDeAlcance(data, marcadas) : null;

  const marcar = (opcion: string) => {
    const nuevas = new Set(marcadas);
    if (!nuevas.delete(opcion)) nuevas.add(opcion);
    setMarcadas(nuevas);
  };

  return (
    <div className="h-full overflow-y-auto">
      <div ref={contenido}>
        <div className="bg-rail xl:grid xl:grid-cols-[minmax(0,1fr)_26rem]">
          <div className={cn(MARCO, "relative flex min-w-0 flex-col")}>
            {/* El suelo, de lado a lado: también por debajo de la ficha de la derecha. */}
            <div
              aria-hidden="true"
              className="bg-cumbre-meses absolute bottom-0 left-0 h-14 w-full xl:w-[calc(100%+26rem)]"
            />
            <div className="relative space-y-4 px-4 pt-3 pb-6 md:px-7">
              {titular ? (
                <FraseBanda {...titular} />
              ) : alcance.isError ? null : (
                <Skeleton className="h-20 w-full max-w-lg rounded-md" />
              )}
              <Ambito organizationId={organizacion.id} onCambiar={canManage ? () => onAbrir("ambito") : null} />
              {data?.total ? <Leyenda alcance={data} marcadas={marcadas} /> : null}
            </div>
            {alcance.isError ? (
              <div className="px-4 pb-6 md:px-7">
                <PanelError
                  title="No se pudo calcular a qué concursos llegas"
                  error={alcance.error}
                  onRetry={() => void alcance.refetch()}
                />
              </div>
            ) : data ? (
              <div className="relative mt-auto overflow-x-auto px-4 pt-1 md:px-7">
                <div className="flex min-w-max items-end gap-3 md:gap-6">
                  <Ciudad alcance={data} marcadas={marcadas} mirada={mirada} onMirar={setElegida} />
                  {canManage ? (
                    <OtraTecnologia
                      primera={!data.tecnologias?.length}
                      onClick={() => onAbrir("ambito")}
                      className="mb-14 h-32 w-24 flex-col rounded-t-md border-b-0 max-md:hidden"
                    />
                  ) : null}
                </div>
              </div>
            ) : (
              <div aria-hidden="true" className="flex items-end gap-6 px-4 pb-14 md:px-7">
                {["h-52 w-44", "h-64 w-32", "h-40 w-32"].map((talla) => (
                  <Skeleton key={talla} className={cn("rounded-t-md", talla)} />
                ))}
              </div>
            )}
          </div>
          <div className="space-y-3 px-3 pt-3 pb-4 xl:relative xl:z-10 xl:py-2 xl:pr-6 xl:pl-0">
            {data && canManage ? (
              <div className={cn(MARCO, "md:hidden")}>
                <OtraTecnologia
                  primera={!data.tecnologias?.length}
                  onClick={() => onAbrir("ambito")}
                  className="h-11 w-full rounded-md"
                />
              </div>
            ) : null}
            {data?.total ? (
              <YSiTuvieras
                alcance={data}
                marcadas={marcadas}
                onMarcar={marcar}
                mirada={mirada}
                yaDeclarados={(capacidad.data?.certificaciones ?? []).map(({ nombre }) => nombre)}
                sugerida={capacidad.data?.referencias_sugeridas?.[0]}
                onAnadirReferencia={canManage ? () => onAbrir("referencias") : undefined}
              />
            ) : alcance.isPending ? (
              <div className={cn(SUPERFICIE_PANEL, "space-y-3 p-5.5")}>
                <Skeleton className="h-7 w-48" />
                <Skeleton className="h-52 w-full" />
              </div>
            ) : null}
          </div>
        </div>
        {data?.truncado ? (
          <p className="text-tf-meta text-muted-foreground px-4 pt-3 md:px-7">
            Son los {data.total} que cierran antes: hay más abiertos.
          </p>
        ) : null}
        {/* Encima de lo que rellena: importar una empresa declara su NIF y sus contratos. */}
        <PrimerasLicitaciones canManage={canManage} />
        <div className="grid gap-x-16 gap-y-10 px-4 py-8 md:px-7 xl:grid-cols-[minmax(0,1fr)_29.5rem]">
          <Papeles
            organizationId={organizacion.id}
            canManage={canManage}
            alcance={data}
            onCambiar={() => onAbrir("certificaciones")}
            onBiblioteca={() => onAbrir("biblioteca")}
          />
          <Tarjeta
            organizacion={organizacion}
            canManage={canManage}
            documentos={data?.documentos ?? []}
            onCambiarDatos={() => onAbrir("datos")}
            onCambiarNif={() => onAbrir("nif")}
          />
        </div>
        {capacidad.isError ? null : (
          <Acredita
            capacidad={capacidad.data}
            pideFacturacion={data?.opciones?.find(({ id }) => id === "facturacion")}
            onCambiar={canManage ? onAbrir : null}
          />
        )}
      </div>
    </div>
  );
}

/** El solar vacío: la tecnología que falta por levantar. */
function OtraTecnologia({ primera, onClick, className }: { primera: boolean; onClick: () => void; className: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "border-rail-muted/60 hover:border-rail-foreground text-tf-body flex flex-none cursor-pointer items-center justify-center gap-2 border-2 border-dashed px-2 text-center font-medium transition-colors",
        className,
      )}
    >
      <Plus className="size-5" aria-hidden="true" />
      {primera ? "Elegir tecnologías" : "Otra tecnología"}
    </button>
  );
}

/** El concurso más caro de los que abre la mejor opción; sin ella, el primer edificio. */
function loPrimeroQueMirar(alcance: Alcance, ancha: boolean): Mirada | null {
  const edificios = alcance.tecnologias ?? [];
  const mejor = new Set(alcance.opciones?.slice(0, 1).map(({ id }) => id));
  const candidatos = edificios
    .flatMap(({ tecnologia, licitaciones }) => (licitaciones ?? []).map((concurso) => ({ tecnologia, concurso })))
    .filter(({ concurso }) => estadoCon(concurso, mejor) === "encendida")
    .sort((a, b) => (b.concurso.importe ?? 0) - (a.concurso.importe ?? 0));
  const tecnologia = candidatos[0]?.tecnologia ?? edificios[0]?.tecnologia;
  if (!tecnologia) return null;
  return { tecnologia, concurso: ancha ? candidatos[0]?.concurso.id_externo : undefined };
}

/** Qué concursos se están contando. */
function Ambito({ organizationId, onCambiar }: { organizationId: number; onCambiar: (() => void) | null }) {
  const { data } = useOrganizationSettings(organizationId);
  if (!data?.tecnologias?.length) return null;
  const donde = data.ccaas?.length ? `en ${new Intl.ListFormat("es").format(data.ccaas)}` : "en toda España";
  const desde = data.importe_min == null ? "" : ` y desde ${formatCurrency(data.importe_min)}`;
  return (
    <p className="text-tf-body text-rail-muted text-pretty">
      Concursos abiertos de tus tecnologías, {donde}
      {desde}.{" "}
      {onCambiar ? (
        <button type="button" className={cn(ENLACE, "diana-tactil cursor-pointer")} onClick={onCambiar}>
          Cambiar
        </button>
      ) : null}
    </p>
  );
}

function SinEmpresa({
  organizacion,
  canManage,
  onAbrir,
}: {
  organizacion: Organization;
  canManage: boolean;
  onAbrir: (editor: Editor) => void;
}) {
  const contenido = React.useRef<HTMLDivElement>(null);
  useSaltoAlPanel(contenido, organizacion.id);
  return (
    <div className="h-full overflow-y-auto">
      <div ref={contenido}>
        <div className={cn(MARCO, "space-y-6 px-4 pt-3 pb-8 md:px-7")}>
          <FraseBanda primera="¿Con qué empresa te presentas?" segunda="Ponle nombre y trae a tu equipo." />
          <CrearOrganizacion />
        </div>
        {organizacion.is_personal ? (
          <>
            <PrimerasLicitaciones canManage={canManage} />
            <div className="text-tf-body flex flex-wrap gap-x-6 gap-y-3 px-4 py-6 md:px-7">
              <button type="button" className={cn(ENLACE, "cursor-pointer")} onClick={() => onAbrir("biblioteca")}>
                Abrir tu biblioteca
              </button>
              <button type="button" className={cn(ENLACE, "cursor-pointer")} onClick={() => onAbrir("ambito")}>
                Elegir tus tecnologías
              </button>
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}
