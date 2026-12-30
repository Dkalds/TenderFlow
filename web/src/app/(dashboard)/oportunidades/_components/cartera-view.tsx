"use client";

/**
 * Cartera — contratos ganados que siguen en ejecución (F4.3).
 *
 * Vista `?vista=cartera` de Oportunidades. Hasta 2026-09-20 vivía en Mi
 * Pipeline; está aquí porque es la continuación de una oportunidad ganada, y
 * las oportunidades propias se trabajan en este espacio. El `?vista=cartera`
 * viejo de `/mi-pipeline` reenvía aquí con su ámbito.
 *
 * `won` dejaba de existir para el producto justo cuando empieza lo que decide
 * si se renueva. Esta vista enseña, por contrato, la fecha de fin efectiva
 * (con **de dónde sale**: publicada, estimada por duración o movida por una
 * prórroga), las prórrogas aplicadas y la ventana en que se espera la
 * relicitación — que es una estimación de dominio y se presenta como
 * intervalo, no como fecha.
 *
 * Tres planos, de fuera adentro:
 *
 * 1. **La franja de KPIs** (`GET /pursuits/cartera/resumen`) habla de la
 *    cartera entera: no se suma en cliente y no la recortan los filtros. Es el
 *    universo del que la tabla enseña un trozo (ADR-014).
 * 2. **La tabla** es el trabajo: qué se acaba, cuánto vale y qué renovación
 *    falta. Sus filtros declaran cuántas filas quedan de cuántas.
 * 3. **El inspector** —el reparto del Radar y de la Agenda— es el contrato
 *    seleccionado con su cronología. Lo accionable sigue en la fila; lo que el
 *    inspector añade es lectura.
 *
 * «Preparar renovación» crea la oportunidad de la relicitación enlazada al
 * contrato (`POST /pursuits/cartera/{id}/renovacion`). Pide el expediente de
 * la relicitación porque la oportunidad es sobre **ese** expediente: el del
 * contrato vigente ya tiene la suya, la ganada. Cuando un contrato ya tiene
 * oportunidad de renovación, se enlaza en vez de ofrecer el botón.
 */
import * as React from "react";
import { useSearchParams } from "next/navigation";
import { Table, TableBody, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Panel, PanelEmpty, PanelError, PanelLoading, PanelTitle, SUPERFICIE_PANEL } from "@/components/console/panel";
import { useCartera, useCarteraResumen } from "@/hooks/use-cartera";
import { registrarEvento } from "@/lib/analytics";
import { filtrarCartera, opcionesCartera } from "@/lib/cartera";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { cn } from "@/lib/utils";
import { CarteraFila } from "./cartera/cartera-fila";
import { CarteraFiltros, TODOS } from "./cartera/cartera-filtros";
import { CarteraInspector } from "./cartera/cartera-inspector";
import { CarteraKpis } from "./cartera/cartera-kpis";
import { ObligacionesHoja } from "./cartera/obligaciones-hoja";

/** Las columnas de la tabla, para el vacío: los mismos títulos que su cabecera. */
const COLUMNAS = [
  { titulo: "Contrato", descripcion: "Con su órgano, su tecnología y sus obligaciones." },
  { titulo: "Fin efectivo", descripcion: "Cuándo termina y de dónde sale esa fecha." },
  { titulo: "Prórrogas", descripcion: "Cuántas se han aplicado." },
  { titulo: "Relicitación esperada", descripcion: "Entre qué fechas saldría de nuevo. Es una estimación." },
  { titulo: "Adjudicado", descripcion: "El importe de la adjudicación." },
];

/** Abre la hoja de obligaciones de un contrato, o la cierra con `null`. */
function abrirObligaciones(pursuitId: number | null) {
  const query = queryActual();
  if (pursuitId == null) query.delete("obligaciones");
  else query.set("obligaciones", String(pursuitId));
  reemplazarQuery(query);
}

export default function CarteraView() {
  const { data, isPending, error, refetch } = useCartera();
  const resumen = useCarteraResumen();
  const params = useSearchParams();
  const [tecnologia, setTecnologia] = React.useState<string>(TODOS);
  const [organo, setOrgano] = React.useState<string>(TODOS);
  // El contrato del inspector se guarda por id y no por objeto: así un refetch
  // de la cartera —o un filtro que esconda su fila— no deja el panel pintando
  // una copia vieja. Se resuelve contra la lista en cada render y, si ya no
  // está, el inspector se cierra.
  const [seleccionId, setSeleccionId] = React.useState<number | null>(null);

  const registrado = React.useRef(false);
  React.useEffect(() => {
    if (registrado.current) return;
    registrado.current = true;
    const origen = params.get("origen");
    registrarEvento("cartera_abierta", {
      origen: origen === "alerta" || origen === "rail" ? origen : "conmutador",
    });
  }, [params]);

  if (error) {
    return (
      <PanelError title="No se pudo cargar la cartera" error={error} onRetry={() => void refetch()} height={320} />
    );
  }
  if (isPending) return <PanelLoading height={320} />;

  const contratos = data ?? [];
  if (contratos.length === 0) {
    return (
      <div className={SUPERFICIE_PANEL}>
        <PanelEmpty
          size="pagina"
          title="Todavía no hay contratos en cartera"
          hint="Cuando una oportunidad se cierra como ganada, su contrato pasa aquí."
          muestra={COLUMNAS}
        />
      </div>
    );
  }

  const opciones = opcionesCartera(contratos);
  const visibles = filtrarCartera(contratos, {
    tecnologia: tecnologia === TODOS ? null : tecnologia,
    organo: organo === TODOS ? null : organo,
  });
  const seleccionado = visibles.find((contrato) => contrato.id === seleccionId) ?? null;
  // Contra todos y no contra los visibles: a la hoja también se llega desde la
  // agenda, y un filtro puesto antes no puede dejar el enlace sin efecto.
  const abierto = params.get("obligaciones");
  const conObligaciones = contratos.find((contrato) => String(contrato.pursuit_id) === abierto);

  return (
    <div className="space-y-4">
      <CarteraKpis resumen={resumen.data} cargando={resumen.isPending} />

      {/* Sin contrato elegido no hay inspector: la tabla se queda con el ancho
          en vez de compartirlo con un panel que solo pedía elegir uno. */}
      <div className={cn("grid grid-cols-1 items-start gap-4", seleccionado && "xl:grid-cols-[minmax(0,1fr)_320px]")}>
        <Panel className="min-w-0">
          <PanelTitle
            // En móvil los dos filtros no caben en una fila: se apilan a todo el ancho.
            className="max-sm:[&>div]:w-full max-sm:[&>div]:flex-col"
            title="Contratos en ejecución"
            hint={`${visibles.length} de ${contratos.length} contratos ganados`}
            actions={
              <CarteraFiltros
                opciones={opciones}
                tecnologia={tecnologia}
                organo={organo}
                onTecnologia={setTecnologia}
                onOrgano={setOrgano}
              />
            }
          />
          {visibles.length === 0 ? (
            <PanelEmpty size="sm" hint="Ningún contrato con esos filtros. Quita el de tecnología u órgano." />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Contrato</TableHead>
                  <TableHead>Fin efectivo</TableHead>
                  <TableHead className="text-right">Prórrogas</TableHead>
                  <TableHead>Relicitación esperada</TableHead>
                  <TableHead className="text-right">Adjudicado</TableHead>
                  {/* La columna de selección sólo existe donde existe el
                      inspector (≥ xl); ver `cartera-fila.tsx`. */}
                  <TableHead className="hidden w-16 xl:table-cell">
                    <span className="sr-only">Detalle del contrato</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {visibles.map((contrato) => (
                  <CarteraFila
                    key={contrato.id}
                    contrato={contrato}
                    activo={contrato.id === seleccionId}
                    onSeleccionar={() => setSeleccionId((id) => (id === contrato.id ? null : contrato.id))}
                    onObligaciones={() => abrirObligaciones(contrato.pursuit_id)}
                  />
                ))}
              </TableBody>
            </Table>
          )}
        </Panel>

        {seleccionado && <CarteraInspector contrato={seleccionado} />}
      </div>

      {conObligaciones && (
        <ObligacionesHoja
          key={conObligaciones.id}
          carteraId={conObligaciones.id}
          titulo={conObligaciones.titulo ?? conObligaciones.licitacion_id}
          onCerrar={() => abrirObligaciones(null)}
        />
      )}
    </div>
  );
}
