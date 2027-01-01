"use client";

import { Fragment, useRef, useState } from "react";

import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { CabeceraOrdenable } from "@/components/ui/cabecera-ordenable";
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table";
import { useMediaQuery } from "@/hooks/use-media-query";
import { useSortToggle } from "@/hooks/use-sort-toggle";
import { cn, EMPTY } from "@/lib/utils";
import {
  cambio,
  comparable,
  corto,
  euros,
  mil,
  pctEntero,
  variacion,
  type Ambito,
  type Comunidad,
} from "../_lib/cifras";
import { comunidadesDe, METRICAS, resumenComunidad, titularTerritorio, type Metrica } from "../_lib/territorio";
import { Vista } from "./estados";
import { Mapa } from "./mapa";
import { Barra, BotonEnPlazo, CABECERA_ESTRECHA, Frase, Opciones, Pie, type PropsVista } from "./piezas";

type Columna = "ccaa" | "actual" | "cambio" | "presupuesto" | "ofertas" | "especialidad" | "plazo";

const VALOR: Readonly<Record<Columna, (c: Comunidad) => number | string>> = {
  ccaa: (c) => c.ccaa,
  actual: (c) => c.actual,
  cambio: (c) => (!c.incompleta && comparable(c) ? variacion(c.anterior, c.actual) : -Infinity),
  presupuesto: (c) => (c.incompleta ? -1 : (c.presupuesto_tipico ?? -1)),
  ofertas: (c) => (c.incompleta ? -1 : (c.una_oferta_pct ?? -1)),
  especialidad: (c) => c.especialidad?.nombre ?? "",
  plazo: (c) => c.en_plazo,
};
const sentido = (columna: Columna) => (columna === "ccaa" || columna === "especialidad" ? "asc" : "desc");

/** Las filas que se ven al entrar. */
const PRIMERAS = 10;
const ANCHA = "@max-3xl:hidden";
const ULTIMA_ESTRECHA = "@max-3xl:pr-4 md:@max-3xl:pr-6";
/** La columna que no cabe en una tableta. */
const MUY_ANCHA = "@max-5xl:hidden";

const unaOferta = (c: Comunidad): string =>
  c.incompleta || c.una_oferta_pct == null ? EMPTY : pctEntero(c.una_oferta_pct);

/** La especialidad con lo que pesa aquí y de media. */
function Especialidad({ de, className }: { de: Comunidad["especialidad"]; className?: string }) {
  if (!de) return EMPTY;
  return (
    <>
      {corto(de)}
      <span className={cn("text-tf-meta block font-normal", className)}>
        {pctEntero(de.pct)} de las suyas; de media, {pctEntero(de.pct_media)}
      </span>
    </>
  );
}

/** La comunidad elegida, al lado del mapa. */
function Ficha({ ambito, c }: { ambito: Ambito; c: Comunidad }) {
  const dato = (v: string) => (v === EMPTY && !c.incompleta ? "Muy pocos datos" : v);
  const datos: [string, React.ReactNode][] = [
    ["Presupuesto típico", dato(c.incompleta ? EMPTY : euros(c.presupuesto_tipico))],
    ["Oferta única", dato(unaOferta(c))],
    ...(c.especialidad
      ? [["Compra más que la media", <Especialidad key="e" de={c.especialidad} />] as [string, React.ReactNode]]
      : []),
    ["En plazo ahora", c.en_plazo ? mil(c.en_plazo) : "Ninguna"],
  ];
  return (
    <section aria-live="polite" aria-label="La comunidad elegida" className="bg-rail-hover rounded-xl p-5">
      <h3 className="font-display text-tf-title">{c.ccaa}</h3>
      <p className="text-tf-body text-rail-foreground mt-1 text-pretty">{resumenComunidad(c, ambito)}</p>
      <dl className="mt-4 grid grid-cols-2 gap-x-5 gap-y-4">
        {datos.map(([rotulo, valor]) => (
          <div key={rotulo}>
            <dt className="text-tf-meta text-rail-foreground">{rotulo}</dt>
            <dd className="font-display text-tf-title mt-0.5 [&_span]:font-sans [&_span]:tracking-normal">{valor}</dd>
          </div>
        ))}
      </dl>
      {c.en_plazo > 0 && (
        <div className="mt-5">
          <BotonEnPlazo ambito={ambito} ccaa={c.ccaa} cuantas={c.en_plazo} />
        </div>
      )}
    </section>
  );
}

function Tabla({
  ambito,
  filas,
  elegida,
  onElegir,
}: {
  ambito: Ambito;
  filas: readonly Comunidad[];
  elegida: string | undefined;
  onElegir: (ccaa: string) => void;
}) {
  const { sortKey, sortDir, toggleSort } = useSortToggle<Columna>("actual", "desc", sentido);
  const [todas, setTodas] = useState(false);
  // En el móvil la ficha queda lejos, arriba: los datos se abren en la propia fila.
  const [abierta, setAbierta] = useState<string | null>(null);
  // Los 48rem en que la tabla enseña todas las columnas, más los 92px del menú lateral.
  const ancha = useMediaQuery("(min-width: 53.75rem)");
  const todo = ambito.grupo === "todo";
  const signo = sortDir === "asc" ? 1 : -1;
  const orden = [...filas].sort((a, b) => {
    const [x, y] = [VALOR[sortKey](a), VALOR[sortKey](b)];
    // Sin especialidad van al final, no delante de la A.
    if (typeof x === "string") return (!x || !y ? (x ? -1 : 1) : signo * x.localeCompare(String(y), "es")) || 0;
    return signo * (x - Number(y)) || b.actual - a.actual;
  });
  const tope = Math.max(...filas.map((c) => c.actual));
  const cabecera = (columnKey: Columna, label: string, className?: string, numeric = false) => (
    <CabeceraOrdenable
      {...{ columnKey, label, numeric }}
      className={cn(CABECERA_ESTRECHA, className)}
      activeKey={sortKey}
      dir={sortDir}
      onSort={toggleSort}
    />
  );
  return (
    <section className={cn(SUPERFICIE_PANEL, "overflow-hidden")}>
      <Table aria-label="Comunidades y ciudades autónomas" className="table-fixed">
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            {cabecera("ccaa", "Comunidad", cn("h-11 w-[42%] pl-4 md:pl-6", todo ? "@3xl:w-[20%]" : "@3xl:w-[28%]"))}
            {cabecera("actual", "Licitaciones", "@max-3xl:text-right @3xl:w-[20%]")}
            {cabecera("cambio", "Cambio en un año", ANCHA, true)}
            {cabecera("presupuesto", "Presupuesto típico", ULTIMA_ESTRECHA, true)}
            {cabecera("ofertas", "Oferta única", ANCHA, true)}
            {todo && cabecera("especialidad", "Compra más que la media", cn(MUY_ANCHA, "w-[24%] pl-8"))}
            {cabecera("plazo", "En plazo", cn(ANCHA, "pr-6"), true)}
          </TableRow>
        </TableHeader>
        <TableBody>
          {(todas ? orden : orden.slice(0, PRIMERAS)).map((c) => (
            <Fragment key={c.ccaa}>
              <TableRow
                data-state={c.ccaa === elegida ? "selected" : undefined}
                className={cn("group relative h-13", abierta === c.ccaa && "@max-3xl:border-0")}
              >
                <th scope="row" className="py-1.5 pr-2 pl-4 text-left font-medium md:pl-6">
                  <button
                    type="button"
                    aria-pressed={c.ccaa === elegida}
                    aria-expanded={ancha ? undefined : abierta === c.ccaa}
                    onClick={() => {
                      setAbierta(abierta === c.ccaa ? null : c.ccaa);
                      onElegir(c.ccaa);
                    }}
                    className="group-hover:text-primary cursor-pointer text-left underline-offset-4 transition-colors duration-110 group-hover:underline after:absolute after:inset-0"
                  >
                    {c.ccaa}
                  </button>
                </th>
                <TableCell className="@max-3xl:text-right">
                  <span className="flex items-center gap-2 @max-3xl:justify-end">
                    <Barra valor={c.actual} tope={tope} className={cn(ANCHA, "w-1/2")} />
                    {mil(c.actual)}
                  </span>
                  {c.incompleta && todo && (
                    <span className="text-tf-meta text-muted-foreground block">
                      y {mil(c.otras_plataformas)} en su plataforma
                    </span>
                  )}
                </TableCell>
                <TableCell numeric className={cn(ANCHA, (c.incompleta || !comparable(c)) && "text-muted-foreground")}>
                  {c.incompleta ? "incompleto" : cambio(c)}
                </TableCell>
                <TableCell numeric className={ULTIMA_ESTRECHA}>
                  {c.incompleta ? EMPTY : euros(c.presupuesto_tipico)}
                </TableCell>
                <TableCell numeric className={ANCHA}>
                  {unaOferta(c)}
                </TableCell>
                {todo && (
                  <TableCell className={cn(MUY_ANCHA, "pl-8")}>
                    <Especialidad de={c.especialidad} className="text-muted-foreground" />
                  </TableCell>
                )}
                <TableCell numeric className={cn(ANCHA, "pr-6")}>
                  {mil(c.en_plazo)}
                </TableCell>
              </TableRow>
              {abierta === c.ccaa && (
                <TableRow data-state="selected" className="@3xl:hidden">
                  <td colSpan={3} className="px-4 pb-4">
                    <p className="text-pretty">{resumenComunidad(c, ambito)}</p>
                    <dl className="my-3 grid grid-cols-2 gap-4">
                      <div>
                        <dt className="text-tf-meta text-muted-foreground">Oferta única</dt>
                        <dd className="font-medium">{unaOferta(c)}</dd>
                      </div>
                      {todo && (
                        <div>
                          <dt className="text-tf-meta text-muted-foreground">Compra más que la media</dt>
                          <dd className="font-medium">
                            <Especialidad de={c.especialidad} className="text-muted-foreground" />
                          </dd>
                        </div>
                      )}
                    </dl>
                    {c.en_plazo > 0 && <BotonEnPlazo ambito={ambito} ccaa={c.ccaa} cuantas={c.en_plazo} />}
                  </td>
                </TableRow>
              )}
            </Fragment>
          ))}
        </TableBody>
      </Table>
      {!todas && orden.length > PRIMERAS && (
        <div className="border-divider border-t px-4 py-2.5 md:px-6">
          <Button variant="link" className="h-11 px-0 md:h-7" onClick={() => setTodas(true)}>
            Ver todas las comunidades
          </Button>
        </div>
      )}
    </section>
  );
}

/** Dónde se compra, a qué precio y con qué competencia en cada comunidad. */
export function Territorio({ mercado, ambito, ccaa, onComunidad }: PropsVista) {
  const [metrica, setMetrica] = useState<Metrica>("licitaciones");
  const vista = useRef<HTMLDivElement>(null);
  const todo = mercado.ambitos[0];
  const comunidades = comunidadesDe(ambito, todo);
  const conAlgo = comunidades.filter((c) => c.anterior + c.actual + c.en_plazo + c.otras_plataformas > 0);
  const elegida =
    comunidades.find((c) => c.ccaa === ccaa) ??
    comunidades.find((c) => !c.incompleta && c.actual > 0) ??
    comunidades[0];

  const desdeLaTabla = (nombre: string) => {
    onComunidad(nombre);
    const caja = vista.current;
    // Con sitio para el mapa al lado, lo que cambia está arriba: se sube a verlo.
    if (!caja || caja.clientWidth < 768 || caja.scrollTop < 300) return;
    const quieto = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    caja.scrollTo({ top: 0, behavior: quieto ? "auto" : "smooth" });
  };

  return (
    <Vista
      ref={vista}
      eligeComunidad
      banda={
        <div className="grid gap-x-8 gap-y-5 px-4 pt-5 pb-6 md:px-6 md:pt-8 @5xl:grid-cols-[minmax(0,26rem)_minmax(0,1fr)] @5xl:grid-rows-[auto_1fr]">
          <Frase titular={titularTerritorio(ambito, comunidades, metrica)} />
          <div className="space-y-2 @5xl:row-span-2">
            <div className="flex md:justify-end">
              <Opciones nombre="Qué pinta el mapa" opciones={METRICAS} valor={metrica} onCambio={setMetrica} />
            </div>
            <Mapa comunidades={comunidades} metrica={metrica} elegida={elegida?.ccaa ?? null} onElegir={onComunidad} />
          </div>
          {elegida && <Ficha ambito={ambito} c={elegida} />}
        </div>
      }
    >
      {conAlgo.length > 0 && (
        <Tabla key={ambito.codigo} ambito={ambito} filas={conAlgo} elegida={elegida?.ccaa} onElegir={desdeLaTabla} />
      )}
      <Pie mercado={mercado} ambito={ambito} vista="territorio" />
    </Vista>
  );
}
