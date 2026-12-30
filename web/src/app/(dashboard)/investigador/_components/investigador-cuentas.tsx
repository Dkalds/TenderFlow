"use client";

/**
 * Rankings y cifras. Cada fila, y cada cifra, lleva a sus contratos: un número
 * que no se puede abrir no se puede comprobar. Donde la lista trae más que los
 * de la cuenta, se dice.
 */

import type { ReactNode } from "react";
import { Panel, PanelEmpty } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatCurrency, formatNumber } from "@/lib/utils";
import type { Respuesta } from "../_hooks/use-preguntas";
import { CIFRA, contratosDetras, tituloListado, tituloRanking, type Aviso, type Ficha } from "../_lib/ficha";
import { Titular, Vacio } from "./respuesta-comun";

interface Props {
  ficha: Ficha;
  corregir: (ficha: Ficha) => void;
}

function AContratos({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="decoration-divider hover:text-primary hover:decoration-primary focus-visible:ring-ring cursor-pointer rounded-sm text-left font-medium underline underline-offset-2 focus-visible:ring-2 focus-visible:outline-none"
    >
      {children}
    </button>
  );
}

/** Lo apartado de una cuenta que sí sale en el listado; a lo demás le falta un dato que la lista exige. */
const EN_LA_LISTA: Aviso["tipo"][] = ["tecnologia_posible", "baja_dudosa", "avisos_agregados", "sin_fecha"];

/** Sin nada que contar puede haber contratos que cumplen y se apartaron: no se dice que no hay. */
function SinCuenta({ ficha, corregir }: Props) {
  // Como listado: los que entraron en la cuenta son justo los que no hay.
  const detras = () => corregir(contratosDetras({ ...ficha, salida: "listado" }));
  return (
    <>
      <Titular>No hay ningún contrato con el que calcularlo</Titular>
      <PanelEmpty
        title="Puede que los que cumplen no publiquen el dato"
        action={
          <Button type="button" variant="outline" size="sm" onClick={detras}>
            Ver los contratos
          </Button>
        }
      />
    </>
  );
}

function RecuentoACero({ ficha, avisos, corregir }: Props & { avisos: Aviso[] }) {
  return (
    <>
      <Titular>{tituloListado(0, avisos.length)}</Titular>
      {avisos.some((a) => EN_LA_LISTA.includes(a.tipo)) ? (
        <PanelEmpty
          title="Los que podrían cumplir se han apartado"
          action={
            <Button type="button" variant="outline" size="sm" onClick={() => corregir(contratosDetras(ficha))}>
              Ver los contratos
            </Button>
          }
        />
      ) : (
        <Vacio />
      )}
    </>
  );
}

export function Ranking({ ficha, filas, corregir }: Props & { filas: NonNullable<Respuesta["ranking"]> }) {
  if (filas.length === 0) return <SinCuenta ficha={ficha} corregir={corregir} />;
  const deEmpresas = ficha.salida === "ranking_empresas";
  return (
    <>
      <Titular>{tituloRanking(ficha)}</Titular>
      <Panel className="py-2">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{deEmpresas ? "Empresa" : "Organismo"}</TableHead>
              <TableHead className="text-right">Contratos</TableHead>
              <TableHead className="text-right">Importe adjudicado</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filas.map(({ clave, nombre, contratos, importe }) => (
              <TableRow key={clave}>
                <TableCell>
                  <AContratos
                    onClick={() =>
                      corregir(contratosDetras(ficha, deEmpresas ? { empresa: nombre } : { organo: nombre }))
                    }
                  >
                    {nombre}
                  </AContratos>
                </TableCell>
                <TableCell numeric>{formatNumber(contratos)}</TableCell>
                <TableCell numeric>{formatCurrency(importe)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Panel>
      {/* Se abre por el nombre, y la cuenta va por su identificador: la lista puede traer más. */}
      <p className="text-tf-meta text-muted-foreground">
        {deEmpresas
          ? "Al abrir una empresa se busca por su nombre: pueden salir también otras con un nombre parecido."
          : "Al abrir un organismo salen también los contratos de los que dependen de él."}
      </p>
    </>
  );
}

export function Cifras({
  ficha,
  salida,
  cifras,
  avisos,
  corregir,
}: Props & { salida: keyof typeof CIFRA; cifras: NonNullable<Respuesta["cifras"]>; avisos: Aviso[] }) {
  const { titulo, dice } = CIFRA[salida];
  const valor = (n: number | null) => (n == null ? "—" : dice(n));
  // En un recuento, la cifra ya es el número de contratos.
  const conBase = salida !== "recuento";

  if (!cifras.some((c) => c.contratos > 0)) {
    if (conBase) return <SinCuenta ficha={ficha} corregir={corregir} />;
    return <RecuentoACero ficha={ficha} avisos={avisos} corregir={corregir} />;
  }

  if (!ficha.por_anio) {
    const [unica] = cifras;
    return (
      <>
        <Titular>{titulo}</Titular>
        <Panel className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="tf-tnum font-display text-tf-hero font-semibold">{valor(unica.valor)}</p>
            {conBase && (
              <p className="text-tf-meta text-muted-foreground mt-1">
                {unica.contratos === 1 ? "De 1 contrato" : `De ${formatNumber(unica.contratos)} contratos`}
              </p>
            )}
          </div>
          <Button type="button" variant="outline" size="sm" onClick={() => corregir(contratosDetras(ficha))}>
            Ver los contratos
          </Button>
        </Panel>
      </>
    );
  }
  return (
    <>
      <Titular>{titulo} por año</Titular>
      <Panel className="max-w-2xl py-2">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Año</TableHead>
              <TableHead className="text-right">{titulo}</TableHead>
              {conBase && <TableHead className="text-right">Contratos</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {cifras.map(({ anio, valor: n, contratos }) => (
              <TableRow key={anio}>
                <TableCell>
                  <AContratos onClick={() => corregir(contratosDetras(ficha, { anio }))}>{anio}</AContratos>
                </TableCell>
                <TableCell numeric>{valor(n)}</TableCell>
                {conBase && <TableCell numeric>{formatNumber(contratos)}</TableCell>}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Panel>
    </>
  );
}
