"use client";

/** Los contratos de una respuesta, en panel: los que cumplen, los dudosos o los que menos se alejan. */

import { useId, useTransition, type ReactNode } from "react";
import { Download } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { getErrorMessage } from "@/lib/query-feedback";
import { toast } from "@/lib/toast";
import { cn, formatNumber } from "@/lib/utils";
import type { ExpedienteMarcado } from "../_hooks/use-asistente";
import { descargarCsv, TOPE_CSV } from "../_hooks/use-preguntas";
import { DUDA } from "../_lib/avisos";
import { acotaBaja, type Contrato, type Ficha } from "../_lib/ficha";
import { ContratoEncontrado, type Grupo } from "./contrato-encontrado";

export interface Marcado {
  seleccion: ExpedienteMarcado[];
  seleccionLlena: boolean;
  onAlternar: (contrato: Contrato) => void;
}

const ORDENES = [
  { value: "recientes", label: "Más recientes" },
  { value: "importe", label: "Mayor importe" },
  { value: "baja", label: "Mayor baja" },
  { value: "plazo", label: "Cierran antes" },
  { value: "vencimiento", label: "Vencen antes" },
] as const satisfies readonly { value: NonNullable<Ficha["orden"]>; label: string }[];

export const CLASE_SELECT =
  "border-input bg-card text-foreground text-tf-body focus-visible:ring-ring h-9 rounded-md border px-2 font-medium focus-visible:ring-2 focus-visible:outline-none max-md:h-11";

/** Ordenar y llevarse los contratos. */
export function Herramientas({
  ficha,
  corregir,
  ordenable,
  respondida,
  encontrados,
  alerta,
}: {
  ficha: Ficha;
  corregir: (ficha: Ficha) => void;
  /** Hay más de uno que ordenar. */
  ordenable: boolean;
  /** La ficha de lo que se ve, que es lo que se exporta: `ficha` puede ir ya por otra corrección. */
  respondida: Ficha;
  /** Cuántos tiene, con los dudosos. */
  encontrados: number;
  /** «Crear alerta», si la pregunta da para una. */
  alerta?: ReactNode;
}) {
  const id = useId();
  const orden = ficha.orden ?? "recientes";
  return (
    <div className="ml-auto flex flex-wrap items-center gap-2">
      {(ordenable || orden !== "recientes") && (
        <>
          <label htmlFor={id} className="text-tf-meta text-muted-foreground">
            Ordenar por
          </label>
          <select
            id={id}
            value={orden}
            onChange={(e) => corregir({ ...ficha, orden: e.target.value as Ficha["orden"] })}
            className={CLASE_SELECT}
          >
            {/* Ordenar por la baja aparta los contratos con una dudosa: solo si ya se pregunta por ella. */}
            {ORDENES.filter((o) => o.value !== "baja" || orden === "baja" || acotaBaja(ficha)).map(
              ({ value, label }) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ),
            )}
          </select>
        </>
      )}
      {alerta}
      {encontrados > 0 && <ExportarCsv ficha={respondida} encontrados={encontrados} />}
    </div>
  );
}

function ExportarCsv({ ficha, encontrados }: { ficha: Ficha; encontrados: number }) {
  const [preparando, empezar] = useTransition();
  const exportar = () =>
    empezar(async () => {
      try {
        await descargarCsv(ficha);
        if (encontrados > TOPE_CSV)
          toast.warning(
            `El CSV lleva los ${formatNumber(TOPE_CSV)} primeros de ${formatNumber(encontrados)} contratos. Añade un filtro para llevarte el resto.`,
          );
      } catch (fallo) {
        toast.error("No se pudo exportar", { description: getErrorMessage(fallo, "accion") });
      }
    });
  return (
    <Button type="button" variant="outline" className="px-3 max-md:h-11" disabled={preparando} onClick={exportar}>
      <Download aria-hidden="true" />
      {preparando ? "Preparando…" : "Exportar CSV"}
    </Button>
  );
}

export function MostrarMas({
  onClick,
  cargando = false,
  fallo = false,
}: {
  onClick: () => void;
  cargando?: boolean;
  /** La última vez no llegaron, y no se dice en otro sitio. */
  fallo?: boolean;
}) {
  return (
    <div className="border-divider flex flex-wrap items-center justify-center gap-x-4 gap-y-2 border-t p-3">
      {fallo && !cargando && (
        <p role="alert" className="text-tf-meta text-muted-foreground">
          No se pudieron cargar más contratos.
        </p>
      )}
      <Button
        type="button"
        variant="outline"
        className="max-md:h-11 max-md:w-full"
        onClick={onClick}
        disabled={cargando}
        aria-busy={cargando}
      >
        {cargando ? "Cargando…" : fallo ? "Reintentar" : "Mostrar más"}
      </Button>
    </div>
  );
}

export function ListaContratos({
  titulo,
  detalle,
  herramientas,
  pie,
  contratos,
  grupo,
  limite = null,
  callarDudas,
  className,
  seleccion,
  seleccionLlena,
  onAlternar,
}: {
  titulo: string;
  detalle?: ReactNode;
  herramientas?: ReactNode;
  /** «Mostrar más». */
  pie?: ReactNode;
  contratos: Contrato[];
  grupo: Grupo;
  limite?: number | null;
  callarDudas?: boolean;
  className?: string;
} & Marcado) {
  const id = useId();
  const marcados = new Set(seleccion.map((s) => s.id));
  return (
    <section aria-labelledby={id} className={cn(SUPERFICIE_PANEL, "@container overflow-clip p-0", className)}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <h3 id={id} className="font-display text-tf-title">
          {titulo}
        </h3>
        {detalle && <p className="text-tf-meta text-muted-foreground min-w-0 flex-1 basis-60">{detalle}</p>}
        {herramientas}
      </div>
      <ul className="divide-divider border-divider divide-y border-t">
        {contratos.map((c) => (
          <ContratoEncontrado
            key={c.id_externo}
            contrato={c}
            nivel="h4"
            grupo={grupo}
            limite={limite}
            callarDudas={callarDudas}
            marcado={marcados.has(c.id_externo)}
            sinHueco={seleccionLlena && !marcados.has(c.id_externo)}
            onAlternar={onAlternar}
          />
        ))}
      </ul>
      {pie}
    </section>
  );
}

/** Los que podrían cumplir: siempre aparte de los que cumplen, con lo que les falta. */
export function Dudosos({
  dudosos,
  total,
  de,
  ...lista
}: {
  dudosos: Contrato[];
  total: number;
  /** De qué parte de la respuesta son, si no va dicho encima. */
  de?: string;
  limite?: number | null;
  herramientas?: ReactNode;
} & Marcado) {
  // Si todos dudan de lo mismo se dice una vez, no en cada fila.
  const motivos = new Set(dudosos.map((c) => (c.dudas ?? []).map((d) => DUDA[d]).join(". ")));
  const comun = motivos.size === 1 ? [...motivos][0] : null;
  const parte = dudosos.length === 1 ? "Solo el primero." : `Solo los ${dudosos.length} primeros.`;
  return (
    <ListaContratos
      titulo={`${de ? `${de}: ` : ""}${total === 1 ? "1 dudoso" : `${formatNumber(total)} dudosos`}`}
      detalle={[
        comun ? `${comun}.` : "Cumplen lo que pides, pero falta un dato para asegurarlo.",
        total > dudosos.length && parte,
      ]
        .filter(Boolean)
        .join(" ")}
      contratos={dudosos}
      grupo="duda"
      callarDudas={comun !== null}
      {...lista}
    />
  );
}
