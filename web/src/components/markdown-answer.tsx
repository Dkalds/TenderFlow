"use client";

import * as React from "react";
import { ExternalLink } from "lucide-react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";

/** El enlace Markdown a la ficha de un expediente, con el id tal cual a la vista. */
function enlaceAFicha(id: string): string {
  // Los paréntesis los deja `encodeURIComponent` y cerrarían el enlace.
  const lic = encodeURIComponent(id).replace(/\(/g, "%28").replace(/\)/g, "%29");
  return `[${id.replace(/[\\`*_[\]<>|~]/g, "\\$&")}](/detalle?lic=${lic})`;
}

/**
 * Reescribe los expedientes de `ids` como links Markdown a /detalle?lic=…,
 * saltando los segmentos que ya son links `[…](…)` o código `` `…` ``.
 *
 * Solo los que se le dieron al modelo, y enteros: un id no tiene una forma
 * propia que buscar en el texto («placsp:órgano:2025/031» lleva dos puntos,
 * barras y a veces espacios), y por la forma se enlazaban las fechas ISO.
 */
export function linkifyExpedientes(text: string, ids: readonly string[]): string {
  const alternativas = [...new Set(ids)]
    .filter((id) => id.trim())
    // El más largo primero: un id puede ser el principio de otro.
    .sort((a, b) => b.length - a.length)
    .map((id) => id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (alternativas.length === 0) return text;
  // Con los bordes, «EXP-1» no se enlaza dentro de «EXP-12» ni de «EXP-1/2025».
  const citado = new RegExp(
    `(?<![\\p{L}\\p{N}]|[\\p{L}\\p{N}][-/_.:])(?:${alternativas.join("|")})(?![\\p{L}\\p{N}]|[-/_.:][\\p{L}\\p{N}])`,
    "gu",
  );
  const segments = text.split(/(`[^`]*`|\[[^\]]*\]\([^)]*\))/g);
  return segments.map((seg, i) => (i % 2 === 1 ? seg : seg.replace(citado, enlaceAFicha))).join("");
}

// A nivel de módulo, no dentro del render: son las mismas en cada respuesta, y
// recrearlas en cada token era una asignación más por turno y por frame.
const REMARK_PLUGINS = [remarkGfm];

export type TipoDeEnlace = "interno" | "externo" | "correo";

/** Espacio, control (incluidos tab y saltos de línea, que el navegador descarta) o `\`. */
function tieneControlOBarraInvertida(texto: string): boolean {
  for (let i = 0; i < texto.length; i += 1) {
    const codigo = texto.charCodeAt(i);
    if (codigo <= 0x20 || codigo === 0x7f || codigo === 0x5c) return true;
  }
  return false;
}

/**
 * Qué enlaces de una respuesta del modelo se pintan como enlace.
 *
 * El texto de un pliego es de terceros y puede traer instrucciones ocultas que
 * hagan al modelo emitir `[ver oferta](https://dominio-atacante)`: un enlace
 * que parece nuestro y no lo es. Solo se pinta como enlace una ruta interna
 * (`/detalle?lic=…`, la que fabrica {@link linkifyExpedientes}), un ancla,
 * `mailto:` o una URL `http(s)`, estas dos con su destino a la vista. Todo lo
 * demás —`javascript:`, `data:`, `//host`, esquemas raros, rutas con control o
 * barra invertida, que el navegador reinterpreta como `//host`— devuelve
 * `null` y la respuesta muestra solo el texto.
 */
export function clasificarEnlace(href: string | undefined): TipoDeEnlace | null {
  if (!href || tieneControlOBarraInvertida(href)) return null;
  if (href.startsWith("#")) return "interno";
  if (href.startsWith("/")) return href.startsWith("//") ? null : "interno";
  try {
    const { protocol } = new URL(href);
    if (protocol === "https:" || protocol === "http:") return "externo";
    if (protocol === "mailto:") return "correo";
  } catch {
    // Relativa sin barra o URL rota: no hay a dónde llevar.
  }
  return null;
}

/**
 * A dónde lleva de verdad un enlace que sale de la aplicación, o `null` si su
 * texto ya lo dice entero. El texto lo elige el modelo y puede nombrar otro
 * sitio. `hostname` da el dominio sin usuario delante y en punycode.
 */
function destinoVisible(href: string, texto: React.ReactNode): string | null {
  const { protocol, hostname, origin, pathname, search } = new URL(href);
  if (protocol === "mailto:") {
    const direccion = pathname || search;
    return texto === direccion ? null : direccion;
  }
  return typeof texto === "string" && `${texto}/`.startsWith(`${origin}/`) ? null : hostname;
}

const ENLACE = "text-primary underline hover:no-underline";

const COMPONENTES: Components = {
  a: ({ children, href }) => {
    const tipo = clasificarEnlace(href);
    if (!href || tipo === null) return <span>{children}</span>;
    if (tipo === "interno") {
      return (
        <a href={href} className={ENLACE}>
          {children}
        </a>
      );
    }
    const destino = destinoVisible(href, children);
    const externo = tipo === "externo";
    return (
      <a href={href} className={ENLACE} {...(externo ? { target: "_blank", rel: "noopener noreferrer nofollow" } : {})}>
        {children}
        {destino && (
          <>
            {" "}
            <bdi className="wrap-break-word">({destino})</bdi>
          </>
        )}
        {externo && (
          <>
            <ExternalLink className="ml-1 inline h-3 w-3" aria-hidden="true" />
            <AvisoPestanaNueva />
          </>
        )}
      </a>
    );
  },
  // Una imagen remota es una baliza de seguimiento (la CSP ya la bloquea; esto
  // evita además el hueco roto y el `alt` con la URL).
  img: () => null,
  p: ({ children }) => <p className="mb-2 last:mb-0">{children}</p>,
  h1: ({ children }) => <h3 className="text-tf-body mt-3 mb-2 font-semibold">{children}</h3>,
  h2: ({ children }) => <h3 className="text-tf-body mt-3 mb-2 font-semibold">{children}</h3>,
  h3: ({ children }) => <h4 className="text-tf-body mt-2 mb-1 font-medium">{children}</h4>,
  ul: ({ children }) => <ul className="mb-2 list-disc space-y-0.5 pl-5">{children}</ul>,
  ol: ({ children }) => <ol className="mb-2 list-decimal space-y-0.5 pl-5">{children}</ol>,
  code: ({ children }) => <code className="bg-muted text-tf-meta rounded-sm px-1 py-0.5 font-mono">{children}</code>,
  table: ({ children }) => (
    <div className="mb-2 overflow-x-auto">
      <table className="text-tf-meta w-full border-collapse">{children}</table>
    </div>
  ),
  th: ({ children }) => <th className="border-border bg-muted border px-2 py-1 text-left font-medium">{children}</th>,
  td: ({ children }) => <td className="border-border border px-2 py-1">{children}</td>,
};

const SIN_EXPEDIENTES: readonly string[] = [];

/**
 * Renderer Markdown de respuestas del LLM (el asistente: preguntas y resumen).
 * Sustituye a los renderAnswer de texto plano: soporta las tablas y headings
 * que pide el prompt, y enlaza a /detalle los expedientes del turno que cita.
 *
 * `memo`: parsear Markdown es lo más caro del hilo, y mientras una respuesta
 * se emite el hilo entero se repinta en cada frame. Con `memo` solo se vuelve
 * a parsear el turno cuyo texto cambió; los anteriores se quedan como estaban.
 */
export const MarkdownAnswer = React.memo(function MarkdownAnswer({
  text,
  expedientes = SIN_EXPEDIENTES,
}: {
  text: string;
  /** Los `id_externo` de las licitaciones del turno: los únicos que se enlazan. Estable, por el `memo`. */
  expedientes?: readonly string[];
}) {
  return (
    <div className="text-tf-body leading-relaxed">
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={COMPONENTES}>
        {linkifyExpedientes(text, expedientes)}
      </ReactMarkdown>
    </div>
  );
});
