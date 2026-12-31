"use client";

import { useState } from "react";
import { origenFechaFin } from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-texto";
import { PanelError, PanelTitle, SUPERFICIE_PANEL } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import { cn, formatCompactCurrency, formatDate, formatNumber } from "@/lib/utils";
import { useVencimientos, type Vencimiento } from "../_hooks/use-vencimientos";

const A_LA_VISTA = 4;

/** Lo que tus reglas verán volver: contratos que encajan, se acaban y tiene otro. Sin ninguno, no ocupa sitio. */
export function Horizonte() {
  const { data, error, refetch } = useVencimientos();
  const [todos, setTodos] = useState(false);
  if (error)
    return (
      <PanelError
        variant="inline"
        title="No se pudo cargar qué contratos vencen"
        error={error}
        onRetry={() => void refetch()}
      />
    );
  if (!data?.items.length) return null;
  const { items, total } = data;
  return (
    <section aria-label="Contratos que vencen">
      <PanelTitle
        as="h2"
        title="En el horizonte"
        hint={`${total === 1 ? "1 contrato de tus reglas vence" : `${formatNumber(total)} contratos de tus reglas vencen`} en doce meses y ${total === 1 ? "puede" : "pueden"} volver a salir.`}
        actions={
          items.length > A_LA_VISTA && (
            <Button variant="outline" size="sm" aria-expanded={todos} onClick={() => setTodos((t) => !t)}>
              {todos ? "Ver menos" : total > items.length ? `Ver ${items.length}` : `Ver los ${total}`}
            </Button>
          )
        }
      />
      <ul className={cn(SUPERFICIE_PANEL, "grid sm:grid-cols-2 xl:grid-cols-4")}>
        {(todos ? items : items.slice(0, A_LA_VISTA)).map((item) => (
          <Contrato key={item.licitacion_id} contrato={item} />
        ))}
      </ul>
    </section>
  );
}

function Contrato({ contrato }: { contrato: Vencimiento }) {
  const { empresas = [], importe_adjudicado: importe } = contrato;
  const origen = origenFechaFin(contrato.fecha_fin_origen);
  return (
    <li className="min-w-0 p-4">
      <p className="font-display text-tf-title font-semibold">{formatDate(contrato.fecha_fin)}</p>
      {/* Una fecha calculada no se lee como publicada. */}
      {origen && origen !== "fecha publicada" && <p className="text-tf-micro text-muted-foreground">{origen}</p>}
      <EnlaceFicha
        idExterno={contrato.licitacion_id}
        className="text-tf-body mt-2 line-clamp-2 leading-snug font-semibold hover:underline"
      >
        <TituloLicitacion titulo={contrato.titulo ?? contrato.licitacion_id} />
      </EnlaceFicha>
      {contrato.organo && <p className="text-tf-meta text-muted-foreground mt-1 truncate">{contrato.organo}</p>}
      <p className="text-tf-meta mt-2">
        {empresas.length > 0
          ? `Lo ${empresas.length > 1 ? "tienen" : "tiene"} ${empresas.join(", ")}`
          : "Sin adjudicatario publicado"}
        {importe != null && <span className="tf-tnum">, por {formatCompactCurrency(importe)} sin IVA</span>}
      </p>
    </li>
  );
}
