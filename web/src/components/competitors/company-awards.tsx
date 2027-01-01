"use client";

/** Todo lo que ha ganado la empresa en el periodo: buscar, filtrar por organismo, ordenar y llevárselo. */

import { useMemo, useState } from "react";
import { Download, Search } from "lucide-react";

import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useDebounce } from "@/hooks/use-debounce";
import { todasLasAdjudicaciones, useAdjudicacionesEmpresa } from "@/hooks/use-empresa-competencia";
import { csvBlob, descargarBlob } from "@/lib/export";
import { getErrorMessage } from "@/lib/query-feedback";
import { toast } from "@/lib/toast";
import { cn, formatNumber } from "@/lib/utils";

import { PAPEL, Seccion } from "@/app/(dashboard)/competencia/_components/competidores/piezas";

import { TablaContratos } from "./company-awards-tabla";

const PRIMEROS = 9;
const POR_PAGINA = 25;

interface CompanyAwardsProps {
  empresaId: number;
  scopeQuery: string;
  titulo: string;
  /** El filtro por organismo es de la ficha: también se pone desde el mapa. */
  organo: string;
  onOrgano: (organo: string) => void;
}

export function CompanyAwards({ empresaId, scopeQuery, titulo, organo, onOrgano }: CompanyAwardsProps) {
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("fecha_desc");
  const [todos, setTodos] = useState(false);
  const [pagina, setPagina] = useState({ filtros: "", offset: 0 });
  const [isExporting, setIsExporting] = useState(false);
  const debouncedSearch = useDebounce(search, 300);
  const debouncedOrgan = useDebounce(organo, 300);

  // Filtros y orden, sin la página: lo que comparten la tabla y la exportación.
  const filtros = useMemo(() => {
    const next = new URLSearchParams(scopeQuery);
    if (debouncedSearch) next.set("q", debouncedSearch);
    if (debouncedOrgan) next.set("organo", debouncedOrgan);
    next.set("sort", sort);
    return next.toString();
  }, [debouncedOrgan, debouncedSearch, scopeQuery, sort]);
  // La página es de una lista: con otros filtros, otro orden u otro periodo se vuelve a la primera.
  const offset = pagina.filtros === filtros ? pagina.offset : 0;
  const irA = (siguiente: number) => setPagina({ filtros, offset: siguiente });
  const params = useMemo(() => {
    const next = new URLSearchParams(filtros);
    next.set("limit", String(POR_PAGINA));
    next.set("offset", String(offset));
    return next.toString();
  }, [filtros, offset]);

  const { data, isPlaceholderData, error, refetch } = useAdjudicacionesEmpresa(empresaId, params);
  const total = data?.total ?? 0;
  const abierta = todos || Boolean(debouncedSearch || debouncedOrgan);

  async function exportAwards() {
    setIsExporting(true);
    try {
      const rows = await todasLasAdjudicaciones(empresaId, filtros);

      const header = [
        "Fecha",
        "Licitación",
        "Órgano de contratación",
        "CPV",
        "CCAA",
        "Presupuesto",
        "Presupuesto del expediente",
        "Importe adjudicado",
        "Baja %",
        "Ofertas",
      ];
      const filas = [
        header,
        ...rows.map((row) => [
          row.fecha_adjudicacion,
          row.titulo ?? row.licitacion_id,
          row.organo_contratacion,
          row.cpv,
          row.ccaa,
          row.presupuesto_comparable,
          row.presupuesto_licitacion,
          row.importe_adjudicado,
          row.baja_pct,
          row.n_ofertas_recibidas,
        ]),
      ];
      // `descargarBlob` en vez de un ancla propia: el fichero se compone en el
      // cliente y no pasa por `/exports/download`, que es el único sitio donde
      // se emitía el evento de exportación. `empresaId` no viaja a la métrica.
      descargarBlob(`adjudicaciones-empresa-${empresaId}.csv`, csvBlob(filas), "adjudicaciones-empresa");
    } catch (fallo) {
      toast.error("No se pudo exportar el CSV", {
        description: getErrorMessage(fallo, "accion"),
      });
    } finally {
      setIsExporting(false);
    }
  }

  return (
    <Seccion
      titulo={titulo}
      extra={
        <Button
          variant="outline"
          className="h-11 md:h-9"
          onClick={() => void exportAwards()}
          disabled={isExporting || !total}
        >
          <Download aria-hidden="true" />
          {isExporting ? "Preparando CSV…" : "Exportar CSV"}
        </Button>
      }
    >
      <div className="mb-3 grid gap-2 md:grid-cols-[1fr_1fr_13rem]">
        <label className="relative" htmlFor="company-awards-search">
          <span className="sr-only">Buscar en sus contratos</span>
          <Search
            className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2"
            aria-hidden="true"
          />
          <Input
            id="company-awards-search"
            data-search-input
            className="h-11 pl-9 md:h-9"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Título o identificador"
          />
        </label>
        <label htmlFor="company-awards-organ">
          <span className="sr-only">Filtrar por organismo</span>
          <Input
            id="company-awards-organ"
            className="h-11 md:h-9"
            value={organo}
            onChange={(event) => onOrgano(event.target.value)}
            placeholder="Organismo"
          />
        </label>
        <Select value={sort} onValueChange={setSort}>
          <SelectTrigger aria-label="Ordenar sus contratos" className="h-11 w-full md:h-9">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="fecha_desc">Más recientes</SelectItem>
            <SelectItem value="fecha_asc">Más antiguos</SelectItem>
            <SelectItem value="importe_desc">Mayor importe</SelectItem>
            <SelectItem value="importe_asc">Menor importe</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div className={PAPEL}>
        {error ? (
          <PanelError
            variant="inline"
            title="No se pudieron cargar sus contratos"
            error={error}
            onRetry={() => void refetch()}
            className="p-4"
          />
        ) : (
          <div
            aria-busy={isPlaceholderData}
            className={cn("transition-opacity duration-150", isPlaceholderData && "opacity-60")}
          >
            <TablaContratos contratos={data && (data.items ?? []).slice(0, abierta ? undefined : PRIMEROS)} />
          </div>
        )}
      </div>

      {total ? (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-tf-body text-muted-foreground tf-tnum">
            {total <= (abierta ? POR_PAGINA : PRIMEROS)
              ? total === 1
                ? "1 contrato"
                : `${formatNumber(total)} contratos`
              : abierta
                ? `Del ${formatNumber(offset + 1)} al ${formatNumber(Math.min(offset + POR_PAGINA, total))} de ${formatNumber(total)}`
                : `${PRIMEROS} de ${formatNumber(total)} contratos`}
          </p>
          <div className="flex gap-2">
            {abierta && total > POR_PAGINA ? (
              <>
                <Button
                  variant="outline"
                  className="h-11 md:h-9"
                  disabled={!offset}
                  onClick={() => irA(offset - POR_PAGINA)}
                >
                  Anterior
                </Button>
                <Button
                  variant="outline"
                  className="h-11 md:h-9"
                  disabled={offset + POR_PAGINA >= total}
                  onClick={() => irA(offset + POR_PAGINA)}
                >
                  Siguiente
                </Button>
              </>
            ) : null}
            {total > PRIMEROS && (todos || !abierta) ? (
              <Button
                variant="outline"
                className="h-11 md:h-9"
                aria-expanded={todos}
                onClick={() => {
                  setTodos(!todos);
                  irA(0);
                }}
              >
                {todos ? "Ver menos" : `Ver los ${formatNumber(total)} contratos`}
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </Seccion>
  );
}
