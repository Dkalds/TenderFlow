"use client";

/**
 * Las puntuaciones que el acta de la mesa da a cada licitador, por lote, y los
 * puntos que separan a la empresa de la ganadora.
 *
 * Es el post-mortem que antes exigía abrir el PDF del acta y buscar la tabla:
 * «perdimos» no dice por cuánto ni en qué criterio. Todo lo que se pinta sale
 * de la API —filas, totales, ganadora, fila propia y diferencia—; aquí solo se
 * elige cómo leerlo. Cada cifra de la diferencia abre su página del acta en el
 * mismo visor que las citas de la ficha, porque una diferencia sin la página
 * de la que sale es una cifra que hay que creerse.
 *
 * La fila propia la propone la API por el nombre y la confirma una persona: la
 * tarjeta pregunta, no afirma. Confirmada, deja de ofrecer cambiarla.
 *
 * La ficha de una licitación adjudicada pinta la misma tabla sin fila propia
 * (`FichaLicitadores`, CU-63). Ahí un portal puede dar solo los nombres: las
 * columnas de puntos y de oferta salen si alguna empresa los tiene.
 */
import { Fragment, useState } from "react";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { EvidenceRef, Schemas } from "@/lib/api-types";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";
import { columnasDe, paginasDe, textoDiferencia, type Fila } from "./puntuaciones-acta-datos";

export type Puntuaciones = Schemas["PuntuacionesActa"];
export type FilaActaRef = Schemas["FilaActaRef"];
type Lote = Schemas["PuntuacionesLote"];

/** Los estados sin tabla. */
const TEXTO_ESTADO: Record<Exclude<Puntuaciones["estado"], "ok">, string> = {
  pendiente: "Todavía no hemos leído el acta de la mesa de este expediente",
  sin_acta: "No hemos encontrado el acta de la mesa de este expediente",
  sin_tabla: "El acta de la mesa no dice quién se presentó",
  error: "No se pudo leer el acta de la mesa; puedes consultarla en el portal del organismo",
};

function TablaLote({
  lote,
  confirmando,
  onConfirmarFila,
  onVerPagina,
}: {
  lote: Lote;
  confirmando: boolean;
  onConfirmarFila?: (fila: FilaActaRef) => void;
  onVerPagina: (cita: EvidenceRef) => void;
}) {
  const columnas = columnasDe(lote.filas);
  const conPuntos = lote.filas.some((fila) => fila.total != null);
  const conOferta = lote.filas.some((fila) => fila.oferta != null);
  const paginas = paginasDe(lote.filas);
  const preguntar = onConfirmarFila && !lote.fila_propia_confirmada;
  // Sin adjudicatario publicado que case con una fila, la de más puntos no es
  // «la ganadora»: es lo único que se sabe, y se dice así.
  const ganadora = lote.ganadora_es_mayor_puntuacion ? "la de mayor puntuación" : "la ganadora";
  const confirmar = (fila: Fila) =>
    onConfirmarFila?.({ lote_numero: lote.lote_numero, licitador_normalizado: fila.licitador_normalizado });

  return (
    <div>
      {/* `Table` ya va dentro de un contenedor con scroll propio: la tabla se
          desplaza en su caja y la página no gana scroll lateral en móvil. */}
      <Table>
        <TableCaption className="text-foreground mt-0 mb-1.5 caption-top text-left font-medium">
          {conPuntos || columnas.length > 0 ? "Puntuaciones del acta de la mesa" : "Empresas presentadas"}
          {lote.lote_numero ? ` · Lote ${lote.lote_numero}` : ""}
        </TableCaption>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead scope="col">Licitador</TableHead>
            {/* Total y oferta van antes que los criterios: en móvil es lo que se
                ve sin desplazar la tabla. */}
            {conPuntos && (
              <TableHead scope="col" className="text-right">
                Total
              </TableHead>
            )}
            {conOferta && (
              <TableHead scope="col" className="h-auto py-1 text-right">
                Oferta <span className="block font-normal tracking-normal normal-case">sin IVA</span>
              </TableHead>
            )}
            {columnas.map((columna, indice) => (
              <TableHead key={`${indice}-${columna.nombre}`} scope="col" className="h-auto py-1 text-right">
                {columna.nombre}
                {columna.maximo != null && (
                  <>
                    {" "}
                    <span className="block font-normal tracking-normal normal-case">
                      sobre {formatNumber(columna.maximo)}
                    </span>
                  </>
                )}
              </TableHead>
            ))}
            {preguntar && (
              <TableHead scope="col">
                <span className="sr-only">Tu empresa</span>
              </TableHead>
            )}
          </TableRow>
        </TableHeader>
        <TableBody>
          {lote.filas.map((fila, indice) => {
            const esGanadora = indice === lote.fila_ganadora;
            const esPropia = indice === lote.fila_propia;
            const puntos = new Map(fila.criterios.map((criterio) => [criterio.nombre, criterio.puntos]));
            return (
              <TableRow
                key={fila.licitador_normalizado}
                // El tinte acompaña al rótulo «Tu empresa», nunca va solo.
                className={cn(
                  esPropia && lote.fila_propia_confirmada && "bg-primary-selected hover:bg-primary-selected",
                  fila.excluida && "text-muted-foreground",
                )}
              >
                <TableCell className="min-w-40">
                  <span className={cn("mr-1.5", esGanadora && "font-semibold")}>{fila.licitador}</span>
                  {(esGanadora || (esPropia && lote.fila_propia_confirmada) || fila.excluida) && (
                    <span className="inline-flex flex-wrap gap-1 align-middle">
                      {esGanadora && (
                        <Badge size="sm" variant="outline">
                          {lote.ganadora_es_mayor_puntuacion ? "Mayor puntuación" : "Ganadora"}
                        </Badge>
                      )}
                      {esPropia && lote.fila_propia_confirmada && (
                        <Badge size="sm" variant="info">
                          Tu empresa
                        </Badge>
                      )}
                      {fila.excluida && (
                        <Badge size="sm" variant="neutral">
                          Excluida
                        </Badge>
                      )}
                    </span>
                  )}
                </TableCell>
                {conPuntos && (
                  <TableCell numeric className="font-semibold whitespace-nowrap">
                    {formatNumber(fila.total)}
                  </TableCell>
                )}
                {conOferta && (
                  <TableCell numeric className="whitespace-nowrap">
                    {formatCurrency(fila.oferta)}
                  </TableCell>
                )}
                {columnas.map((columna, indiceColumna) => (
                  <TableCell key={`${indiceColumna}-${columna.nombre}`} numeric className="whitespace-nowrap">
                    {formatNumber(puntos.get(columna.nombre))}
                  </TableCell>
                ))}
                {preguntar && (
                  <TableCell className="text-right whitespace-nowrap">
                    {esPropia ? (
                      <span className="inline-flex items-center gap-2">
                        <span className="text-tf-meta text-muted-foreground">¿Es esta tu empresa?</span>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={confirmando}
                          onClick={() => confirmar(fila)}
                          aria-label={`Confirmar que ${fila.licitador} es tu empresa`}
                        >
                          Confirmar
                        </Button>
                      </span>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={confirmando}
                        onClick={() => confirmar(fila)}
                        // Una por fila: el nombre accesible dice de cuál, y
                        // empieza por el texto visible (WCAG 2.5.3).
                        aria-label={`Esta es mi empresa: ${fila.licitador}`}
                      >
                        Esta es mi empresa
                      </Button>
                    )}
                  </TableCell>
                )}
              </TableRow>
            );
          })}
        </TableBody>
      </Table>

      {lote.diferencia.length > 0 ? (
        <p className="text-tf-meta mt-1.5">
          <span className="text-muted-foreground">Frente a {ganadora}: </span>
          {lote.diferencia.map((diferencia, indice) => {
            const texto = textoDiferencia(diferencia);
            const { documento_id, pagina } = diferencia;
            return (
              <Fragment key={`${indice}-${diferencia.criterio ?? "total"}`}>
                {indice > 0 && " · "}
                {documento_id != null && pagina != null ? (
                  <Button
                    variant="link"
                    size="sm"
                    // `inline` y `whitespace-normal`: el párrafo va fuera del
                    // contenedor con scroll de la tabla, y un criterio largo en
                    // una caja `inline-flex nowrap` empujaría la página en móvil.
                    className="inline h-auto px-0 text-left align-baseline font-semibold whitespace-normal md:h-auto"
                    aria-label={`${texto}, página ${pagina} del acta`}
                    onClick={() => onVerPagina({ documento_id, page_number: pagina, quote: "", ocr: false })}
                  >
                    {texto}
                  </Button>
                ) : (
                  <span className="font-semibold">{texto}</span>
                )}
              </Fragment>
            );
          })}
        </p>
      ) : preguntar && lote.fila_propia == null && lote.fila_ganadora != null ? (
        <p className="text-tf-meta text-muted-foreground mt-1.5">
          Marca tu empresa para ver qué puntos te separan de {ganadora}.
        </p>
      ) : paginas.length > 0 ? (
        <p className="text-tf-meta mt-1.5">
          <span className="text-muted-foreground">Sale de </span>
          {paginas.map((cita, indice) => (
            <Fragment key={`${cita.documento_id}-${cita.page_number}`}>
              {indice > 0 && ", "}
              <Button
                variant="link"
                size="sm"
                className="inline h-auto px-0 align-baseline md:h-auto"
                onClick={() => onVerPagina(cita)}
              >
                la página {cita.page_number}
              </Button>
            </Fragment>
          ))}
        </p>
      ) : null}
    </div>
  );
}

export function PuntuacionesActa({
  licitacionId,
  puntuaciones,
  onConfirmarFila,
  confirmando = false,
}: {
  licitacionId: string;
  puntuaciones: Puntuaciones;
  /** Sin ella, las puntuaciones solo se leen. */
  onConfirmarFila?: (fila: FilaActaRef) => void;
  confirmando?: boolean;
}) {
  const [paginaAbierta, setPaginaAbierta] = useState<EvidenceRef | null>(null);

  // `ok` sin lotes no debería llegar; si llega, es un acta sin tabla que leer.
  if (puntuaciones.estado !== "ok" || puntuaciones.lotes.length === 0) {
    const estado = puntuaciones.estado === "ok" ? "sin_tabla" : puntuaciones.estado;
    return <p className="text-tf-meta text-muted-foreground">{TEXTO_ESTADO[estado]}</p>;
  }

  return (
    <div className="space-y-4">
      {puntuaciones.lotes.map((lote) => (
        <TablaLote
          key={lote.lote_numero ?? "expediente"}
          lote={lote}
          confirmando={confirmando}
          onConfirmarFila={onConfirmarFila}
          onVerPagina={setPaginaAbierta}
        />
      ))}
      {/* El visor de las citas de la ficha, montado solo con una página abierta. */}
      {paginaAbierta && (
        <PaginaPliegoDialog
          licitacionId={licitacionId}
          cita={paginaAbierta}
          nombreDocumento="Acta de la mesa"
          onClose={() => setPaginaAbierta(null)}
        />
      )}
    </div>
  );
}
