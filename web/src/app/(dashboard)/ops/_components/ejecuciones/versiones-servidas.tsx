"use client";

/**
 * Qué versión sirve cada pieza frente al último cambio integrado.
 *
 * Se comparan versiones y no estados: con una migración parada, la API de antes
 * sigue contestando que está bien. Que una pieza no lleve la última tampoco es
 * siempre un fallo —cada una se publica solo cuando cambia algo suyo—, y por eso
 * la frase mira además cómo acabó la última entrega.
 */

import { Aviso, ROTULO_DATO } from "@/components/console/panel";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { urlHttp } from "@/lib/url-http";
import { formatDateTime } from "@/lib/utils";
import type { Versiones } from "../../_hooks/use-tareas";
import { RESULTADO } from "./resultado-tarea";

const LISTA = new Intl.ListFormat("es", { type: "conjunction" });

type Pieza = { nombre: string; conArticulo: string; commit: string | null | undefined };

/** «La API y la web sirven». */
function sujeto(piezas: Pieza[]): string {
  const lista = LISTA.format(piezas.map((p) => p.conArticulo));
  return `${lista[0].toUpperCase()}${lista.slice(1)} ${piezas.length === 1 ? "sirve" : "sirven"}`;
}

function veredicto(piezas: Pieza[], { integrado, entrega }: Versiones): { texto: string; alerta?: boolean } {
  if (!integrado) return { texto: "No se sabe cuál es el último cambio integrado, así que no hay con qué comparar." };
  const conocidas = piezas.filter((p) => p.commit);
  if (conocidas.length === 0) return { texto: "No se sabe qué versión sirve cada pieza." };
  const otras = conocidas.filter((p) => p.commit !== integrado);
  if (otras.length === 0) return { texto: `${sujeto(conocidas)} el último cambio integrado.` };

  const cuales = `${sujeto(otras)} otra versión.`;
  if (!entrega) return { texto: `${cuales} No se sabe cómo fue la última entrega.` };
  if (entrega.en_curso) return { texto: `${cuales} Hay una entrega en marcha.` };
  if (entrega.resultado === "fallo") {
    return {
      texto: `${cuales} La última entrega falló y no todo llegó a publicarse. Mira la ejecución.`,
      alerta: true,
    };
  }
  if (entrega.commit === integrado && entrega.resultado === "bien") {
    const normal = `${cuales} Cada pieza se publica solo cuando cambia algo suyo, así que puede ser normal.`;
    // Volver atrás a mano no deja otra entrega: la última sigue siendo la buena.
    const sinLaApi = otras.every((p) => p.nombre !== "API");
    return { texto: sinLaApi ? normal : `${normal} También puede que alguien haya vuelto a una versión anterior.` };
  }
  return { texto: `${cuales} El último cambio integrado todavía no se ha entregado.` };
}

function Dato({ rotulo, children }: { rotulo: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className={ROTULO_DATO}>{rotulo}</dt>
      <dd className="text-tf-body mt-0.5">{children}</dd>
    </div>
  );
}

function Commit({ valor }: { valor: string | null | undefined }) {
  return valor ? <span className="font-mono">{valor}</span> : <span className="text-muted-foreground">sin dato</span>;
}

export function VersionesServidas({ versiones }: { versiones: Versiones }) {
  const { integrado, entrega } = versiones;
  const piezas: Pieza[] = [
    { nombre: "API", conArticulo: "la API", commit: versiones.api },
    // Una pestaña abierta hace días sigue con la web que cargó, que ya no es la publicada.
    { nombre: "Web en esta pestaña", conArticulo: "la web", commit: process.env.NEXT_PUBLIC_COMMIT },
    { nombre: "MCP", conArticulo: "el MCP", commit: versiones.mcp },
  ];
  const { texto, alerta } = veredicto(piezas, versiones);

  return (
    <section aria-label="Versiones en producción" className="border-divider mb-4 border-b pb-4">
      <dl className="flex flex-wrap gap-x-8 gap-y-3">
        {piezas.map((pieza) => (
          <Dato key={pieza.nombre} rotulo={pieza.nombre}>
            <Commit valor={pieza.commit} />
          </Dato>
        ))}
        <Dato rotulo="Último cambio integrado">
          <Commit valor={integrado} />
        </Dato>
        <Dato rotulo="Última entrega">
          {entrega ? (
            <a
              href={urlHttp(entrega.url) ?? undefined}
              target="_blank"
              rel="noopener noreferrer"
              className="tf-tnum hover:underline"
            >
              {entrega.en_curso
                ? "En marcha"
                : entrega.resultado
                  ? RESULTADO[entrega.resultado].texto
                  : "Sin resultado"}
              {` · ${formatDateTime(entrega.at)}`}
              <AvisoPestanaNueva />
            </a>
          ) : (
            <Commit valor={null} />
          )}
        </Dato>
      </dl>
      {alerta ? (
        <Aviso tone="danger" className="mt-3">
          {texto}
        </Aviso>
      ) : (
        <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">{texto}</p>
      )}
    </section>
  );
}
