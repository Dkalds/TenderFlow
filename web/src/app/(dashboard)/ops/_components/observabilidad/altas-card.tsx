"use client";

/**
 * Si ha entrado el dato de hoy y si es lo normal, fuente a fuente.
 *
 * Que una pasada termine bien no dice cuánto trajo: PLACSP estuvo ocho días sin
 * una licitación nueva con todo en verde. El día flojo lo decide la API; aquí se
 * escribe, además de pintarse, para que no dependa del color.
 */

import { Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { TablaDensa } from "@/components/console/tabla-densa";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatDiaSemana, formatNumber } from "@/lib/utils";
import { useAltas, type AltasFuente } from "../../_hooks/use-altas";

const CELDA = "px-3 py-2 align-top";

const SIN_DIAS: Record<AltasFuente["estado"], string> = {
  activa: "",
  apagada: "Apagada: no se consulta",
  sin_registro: "Aún no ha corrido",
};

function FilaFuente({ fuente, columnas }: { fuente: AltasFuente; columnas: number }) {
  // Con lo normal a cero no hay nada por debajo: el día se señala porque la fuente sigue parada.
  const bajos = fuente.dias.filter((dia) => dia.por_debajo && dia.normal > 0).length;
  const parados = fuente.dias.filter((dia) => dia.por_debajo && dia.normal === 0).length;
  const senalados = [
    bajos > 0 && (bajos === 1 ? "1 día por debajo de lo normal" : `${bajos} días por debajo de lo normal`),
    parados > 0 && (parados === 1 ? "1 día sigue a cero" : `${parados} días siguen a cero`),
  ].filter(Boolean);

  return (
    <tr className="border-divider border-b last:border-0">
      <th scope="row" className={cn(CELDA, "min-w-40 font-medium")}>
        {fuente.nombre}
        {senalados.length > 0 && (
          <span className="text-tf-meta text-warning block font-normal">{senalados.join(" · ")}</span>
        )}
      </th>
      {fuente.dias.length === 0 ? (
        <td colSpan={columnas} className={cn(CELDA, "text-muted-foreground")}>
          {SIN_DIAS[fuente.estado]}
        </td>
      ) : (
        fuente.dias.toReversed().map((dia) => (
          <td key={dia.dia} className={cn(CELDA, "tf-tnum text-right whitespace-nowrap")}>
            <span className={cn("block font-medium", dia.por_debajo && "text-warning")}>{formatNumber(dia.altas)}</span>
            {dia.por_debajo && (
              <span className="text-tf-meta text-warning block">{dia.normal > 0 ? "por debajo" : "sigue a cero"}</span>
            )}
            <span className="text-tf-meta text-muted-foreground block">normal {formatNumber(dia.normal)}</span>
          </td>
        ))
      )}
    </tr>
  );
}

export function AltasCard() {
  const { data, isLoading, error, refetch } = useAltas();

  const fuentes = data?.fuentes ?? [];
  // Lo último primero: en el móvil solo caben las primeras columnas.
  const [, ...anteriores] = (data?.dias ?? []).toReversed();
  const dias = ["Hoy, de momento", ...anteriores.map((dia) => formatDiaSemana(new Date(`${dia}T00:00:00`)))];

  return (
    <Panel>
      <PanelTitle as="h2" title="Licitaciones nuevas" hint="Las que ha traído cada fuente en los últimos ocho días" />
      {isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar las licitaciones nuevas"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : fuentes.length === 0 ? (
        <PanelEmpty size="linea" title="No hay ninguna fuente dada de alta" />
      ) : (
        <>
          <TablaDensa
            rotulo="Licitaciones nuevas por fuente y día"
            columnas={["Fuente", ...dias]}
            derecha={dias}
            className="min-w-[860px] [&_:is(td,th):first-child]:pl-0"
          >
            {fuentes.map((fuente) => (
              <FilaFuente key={fuente.fuente} fuente={fuente} columnas={dias.length} />
            ))}
          </TablaDensa>
          <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">
            Lo normal es la mediana del mismo día de la semana en las cuatro semanas anteriores. Solo se señalan los
            días terminados de las fuentes con volumen:{" "}
            {fuentes
              .filter((f) => f.con_volumen)
              .map((f) => f.nombre)
              .join(", ")}
            . En las demás, un día a cero es corriente. Un festivo también puede salir por debajo. Si la fuente sigue a
            cero al día siguiente, ese día también se señala, aunque lo normal sea cero.
          </p>
        </>
      )}
    </Panel>
  );
}
