"use client";

/**
 * Lo que la caja dice cuando la frase la lee la IA: quién la lee y cómo
 * evitarlo, de qué pregunta se parte y qué filtros salieron de ella, con cuántos
 * contratos deja cada uno. Quitar uno repite la consulta sin volver a la IA.
 */

import { Aviso } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import { useCriba } from "../_hooks/use-criba";
import { useNombreProcedimiento } from "../_hooks/use-nombre-procedimiento";
import { chipsDeFicha, quitarDeFicha, type Ficha } from "../_lib/ficha";
import { recuentos } from "../_lib/pasos";
import { ChipBanda, ENLACE_BANDA, EnlaceBanda, FilaFiltros } from "./sobre-banda";

/** Por qué se acabó buscando por palabras. Un atajo («SAP», un expediente) no se explica. */
const CAIDA: Record<string, string> = {
  ia_no_disponible: "La IA no ha respondido: se han buscado tus palabras.",
  presupuesto: "La lectura con IA ha llegado a su límite de uso: se han buscado tus palabras.",
};

interface Props {
  preguntas: PreguntasInvestigador;
  /** No hay nada escrito que buscar. */
  sinTexto: boolean;
  /** La barra tiene un ámbito puesto. */
  hayAmbito: boolean;
  /** Todavía no se ha preguntado nada. */
  enBlanco: boolean;
  onNueva: () => void;
}

export function InvestigadorLectura({ preguntas, sinTexto, hayAmbito, enBlanco, onNueva }: Props) {
  const { modo, caida, comoPalabras, reintentar, ficha, anteriores, leyendo } = preguntas;
  const enPregunta = modo === "pregunta";
  const motivo = caida && CAIDA[caida];
  const buscarComoPalabras = (
    // Va dentro de un párrafo: la diana crece sin abrir la línea.
    <EnlaceBanda onClick={comoPalabras} disabled={sinTexto} className="diana-tactil min-h-0 max-md:min-h-0">
      Buscar como palabras
    </EnlaceBanda>
  );
  return (
    <>
      {enPregunta && ficha ? (
        <Entendido ficha={ficha} preguntas={preguntas} salida={buscarComoPalabras} onNueva={onNueva} />
      ) : (
        // Con la pregunta ya hecha y sin filtros, lo que pasa y su salida lo dice la banda.
        (enBlanco || !enPregunta) && (
          <p className="text-tf-body text-rail-muted mt-3 max-w-[61rem] text-pretty">
            <span className="mr-4">
              {enPregunta
                ? "La IA lee tu frase y la convierte en filtros. Puedes preguntar por tecnología, organismo, empresa, lugar, importe, baja, tarifa y fechas, y seguir afinando con otra frase."
                : "Estás viendo una búsqueda por palabras. Con «Preguntar», la IA lee la frase."}
            </span>
            {buscarComoPalabras}
          </p>
        )
      )}
      {motivo && (
        <Aviso
          className="mt-3"
          action={
            <Button type="button" variant="ghost" size="sm" onClick={reintentar}>
              Volver a preguntar
            </Button>
          }
        >
          {motivo}
        </Aviso>
      )}
      {enPregunta && (
        <div className="text-tf-meta text-rail-muted mt-2 space-y-0.5 empty:hidden">
          {!leyendo && anteriores.length > 0 && (
            <p>
              <span>Sigue a</span> <span>{anteriores.map((frase) => `«${frase}»`).join(", ")}</span>
            </p>
          )}
          {hayAmbito && (
            <p>El ámbito de la barra no se aplica a las preguntas: escribe el lugar o las fechas en la frase.</p>
          )}
          {ficha && <p>«¿Y en Madrid?» afina estos filtros; «contratos de Oracle» empieza de cero.</p>}
        </div>
      )}
    </>
  );
}

function Entendido({
  ficha,
  preguntas,
  salida,
  onNueva,
}: { ficha: Ficha; salida: React.ReactNode } & Pick<Props, "preguntas" | "onNueva">) {
  const chips = chipsDeFicha(ficha, useNombreProcedimiento(ficha));
  const { respuesta, error, actualizando } = preguntas;
  const { criba, actual } = useCriba(respuesta);
  const organismos = respuesta?.organismos ?? [];
  // Un fallo o un «eso no se publica» no salen de estos filtros: son los de la pregunta anterior.
  const deAntes = respuesta ? respuesta.salida !== "resultado" : error != null;
  // Mientras llega otra respuesta, los números son de otros filtros.
  const quedan =
    respuesta?.ficha && !deAntes && !actualizando && criba && actual
      ? recuentos(respuesta.ficha, respuesta.total, criba.pasos ?? [])
      : [];
  return (
    <FilaFiltros
      rotulo={deAntes ? "Siguen puestos" : "He entendido"}
      chips={
        chips.length === 0 ? (
          <span className="text-tf-body">Todos los contratos, sin filtros</span>
        ) : (
          chips.map((chip, i) => (
            <ChipBanda
              key={chip.campos.join()}
              texto={chip.texto}
              quedan={quedan[i]}
              onQuitar={() => preguntas.corregir(quitarDeFicha(ficha, chip))}
            />
          ))
        )
      }
      salidas={
        <>
          {salida}
          <EnlaceBanda onClick={onNueva}>Nueva pregunta</EnlaceBanda>
        </>
      }
    >
      {organismos.length > 0 && (
        <details className="text-tf-meta open:order-last open:basis-full">
          <summary className={ENLACE_BANDA}>
            {organismos.length === 1 ? "1 organismo incluido" : `${organismos.length} organismos incluidos`}
          </summary>
          <ul className="relative mt-1.5 max-h-60 gap-x-6 overflow-y-auto sm:columns-2 xl:columns-3">
            {organismos.map((organismo) => (
              <li key={organismo} className="py-0.5">
                {organismo}
              </li>
            ))}
          </ul>
        </details>
      )}
    </FilaFiltros>
  );
}
