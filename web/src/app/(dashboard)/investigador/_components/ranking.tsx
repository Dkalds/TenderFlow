"use client";

/**
 * Quién gana más, o quién contrata más: las columnas en la banda y, en el papel, la tabla y los
 * contratos del elegido. Un número que no se puede abrir no se puede comprobar.
 */

import { useMemo, useRef, useState } from "react";
import { Segmented, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, formatCompactCurrency, formatCurrency, formatNumber } from "@/lib/utils";
import { contratosDetras, tituloRanking } from "../_lib/ficha";
import { contratos, titularRanking, type Titular } from "../_lib/frases";
import { cortar, nombreCortoEmpresa } from "../_lib/nombres";
import { DibujoColumnas, MAX_COLUMNAS, type Columna } from "./dibujo-columnas";
import { OtraLista } from "./otra-lista";
import { Papel, SinCuenta, Titulo, useAncho, type PropsRespuesta } from "./respuesta-comun";
import { Banda } from "./sobre-banda";

const MEDIDAS = [
  { value: "contratos", label: "Por contratos" },
  { value: "importe", label: "Por importe" },
] as const;

type Salida = "ranking_empresas" | "ranking_organos";

/** Las letras que caben en una línea del titular a su talla. */
const LINEA_TITULAR = 30;

const nombreCorto = (salida: Salida, nombre: string) =>
  salida === "ranking_empresas" ? nombreCortoEmpresa(nombre) : cortar(nombreCortoOrgano(nombre), 30);

/** Sus contratos y, si alguno lo publica, lo que suman. */
const cuanto = (n: number, importe: number | null | undefined) =>
  importe == null ? contratos(n) : `${contratos(n)}, ${formatCompactCurrency(importe)} adjudicados`;

export function Ranking(props: PropsRespuesta & { salida: Salida }) {
  const { preguntas, respuesta, ficha, vigente, salida, arriba, pie, ...marcado } = props;
  const { corregir } = preguntas;
  const filas = useMemo(() => respuesta.ranking ?? [], [respuesta.ranking]);
  const resumen = respuesta.resumen_ranking ?? null;
  const medida = ficha.medida ?? "contratos";
  const ancho = useAncho();
  const [elegida, setElegida] = useState<string | null>(null);
  const detalle = useRef<HTMLDivElement>(null);

  const columnas = useMemo<Columna[]>(
    () =>
      filas.slice(0, MAX_COLUMNAS).map(({ clave, nombre, contratos: n, importe }) => ({
        clave,
        nombre: nombreCorto(salida, nombre),
        cifra: medida === "importe" ? formatCompactCurrency(importe) : formatNumber(n),
        dice: `${nombre}: ${cuanto(n, importe)}`,
        contratos: n,
        importe,
      })),
    [filas, medida, salida],
  );
  /** Por importe no se sabe lo que suman los demás: no se dibujan. */
  const resto = useMemo(() => {
    if (!resumen || medida === "importe" || resumen.nombres <= columnas.length) return null;
    const n = resumen.nombres - columnas.length;
    const otros = resumen.participaciones - columnas.reduce((suma, c) => suma + c.contratos, 0);
    const [una, varias] =
      salida === "ranking_empresas" ? ["Otra empresa", "empresas"] : ["Otro organismo", "organismos"];
    return {
      nombre: n === 1 ? una : `${salida === "ranking_empresas" ? "Otras" : "Otros"} ${formatNumber(n)} ${varias}`,
      cifra: formatNumber(otros),
      contratos: otros,
    };
  }, [resumen, medida, columnas, salida]);

  if (filas.length === 0) return <SinCuenta {...props} />;
  const fila = filas.find((f) => f.clave === elegida) ?? filas[0];
  const deEmpresas = salida === "ranking_empresas";

  const elegir = (clave: string) => {
    setElegida(clave);
    // En estrecho sus contratos quedan debajo de la tabla.
    requestAnimationFrame(() => detalle.current?.scrollIntoView({ block: "nearest" }));
  };
  const titular = titularDe(props, medida);
  // Con dos nombres largos, a su talla no cabría encima de las columnas.
  const largo = [titular.primera, titular.segunda ?? ""].some((linea) => linea.length > LINEA_TITULAR);
  const texto = (
    <div className={cn(largo && "[&_h2]:max-md:text-tf-display [&_h2]:md:text-tf-hero")}>
      <Titulo titular={titular} />
    </div>
  );
  const suya = deEmpresas ? { empresa: fila.nombre } : { organo: fila.nombre };

  return (
    <>
      <Banda className={cn(ancho && "pb-1")}>
        {ancho ? (
          <DibujoColumnas
            columnas={columnas}
            enDinero={medida === "importe"}
            resto={resto}
            titular="derecha"
            elegida={fila.clave}
            onElegir={setElegida}
          >
            {texto}
          </DibujoColumnas>
        ) : (
          texto
        )}
      </Banda>
      <Papel arriba={arriba} pie={pie}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Segmented
            aria-label="Ordenar el ranking"
            value={vigente.medida ?? "contratos"}
            onChange={(nueva) => corregir({ ...vigente, medida: nueva })}
            options={MEDIDAS}
          />
          {resumen && (
            <p className="text-tf-body">
              {deEmpresas
                ? `De ${contratos(resumen.contratos)}, ${formatNumber(resumen.con_nombre)} ${resumen.con_nombre === 1 ? "tiene" : "tienen"} ganador publicado.`
                : `${contratos(resumen.contratos)} de ${formatNumber(resumen.nombres)} ${resumen.nombres === 1 ? "organismo" : "organismos"}.`}
            </p>
          )}
        </div>
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
          <div className={cn(SUPERFICIE_PANEL, "relative overflow-x-auto p-0")}>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-4">{deEmpresas ? "Empresa" : "Organismo"}</TableHead>
                  <TableHead className="text-right">Contratos</TableHead>
                  <TableHead className="pr-4 text-right">
                    Importe<span className="max-sm:sr-only"> adjudicado</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filas.map(({ clave, nombre, contratos: n, importe }) => {
                  const activa = clave === fila.clave;
                  return (
                    <TableRow key={clave} data-state={activa ? "selected" : undefined}>
                      <TableCell className="p-0">
                        <button
                          type="button"
                          aria-pressed={activa}
                          onClick={() => elegir(clave)}
                          className={cn(
                            "focus-visible:ring-ring hover:text-primary max-sm:text-tf-meta min-h-11 w-full cursor-pointer rounded-sm py-2 pr-2 pl-4 text-left focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset",
                            activa && "font-semibold",
                          )}
                        >
                          {nombre}
                        </button>
                      </TableCell>
                      <TableCell numeric className={cn(medida === "contratos" && "font-semibold")}>
                        {formatNumber(n)}
                      </TableCell>
                      <TableCell numeric className={cn("pr-4 pl-0", medida === "importe" && "font-semibold")}>
                        {formatCurrency(importe)}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
          <div ref={detalle} className="min-w-0 scroll-mt-4 space-y-2">
            <OtraLista
              key={fila.clave}
              ficha={{ ...contratosDetras(ficha, suya), orden: "importe" }}
              titulo={fila.nombre}
              detalle={cuanto(fila.contratos, fila.importe)}
              accion={
                <Button
                  type="button"
                  variant="outline"
                  className="px-3 max-md:h-11"
                  onClick={() => corregir(contratosDetras(vigente, suya))}
                >
                  Ver los contratos
                </Button>
              }
              {...marcado}
            />
            {/* Se abre por el nombre, y la cuenta va por su identificador: la lista puede traer más. */}
            <p className="text-tf-meta text-muted-foreground">
              {deEmpresas
                ? "Sus contratos se buscan por su nombre: pueden salir también los de otras con un nombre parecido."
                : "Salen también los contratos de los organismos que dependen de él."}
            </p>
          </div>
        </div>
      </Papel>
    </>
  );
}

function titularDe(
  { respuesta, ficha, salida }: PropsRespuesta & { salida: Salida },
  medida: "contratos" | "importe",
): Titular {
  const [primero, segundo] = respuesta.ranking ?? [];
  // Con un empate en cabeza no gana nadie.
  if (segundo && primero[medida] === segundo[medida]) {
    return { primera: `${tituloRanking(ficha)}.`, segunda: null, espera: false };
  }
  const otro = respuesta.resumen_ranking?.primero_por_la_otra;
  const laOtra = medida === "contratos" ? "importe" : "contratos";
  return titularRanking({
    primero: nombreCorto(salida, primero.nombre),
    otro: otro && (otro[laOtra] ?? 0) > (primero[laOtra] ?? 0) ? nombreCorto(salida, otro.nombre) : null,
    medida,
    verbo: salida === "ranking_empresas" ? "gana" : "contrata",
  });
}
