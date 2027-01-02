"use client";

import * as React from "react";
import Link from "next/link";
import { ChevronRight, TriangleAlert } from "lucide-react";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, formatFechaExpediente } from "@/lib/utils";
import { Aviso, PanelError } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, MENSAJE_SIN_CONEXION, mensajePorEstado } from "@/lib/api-client";
import { detalleTecnico, TIPO_IA_APAGADA } from "@/lib/query-feedback";
import { FeedbackButtons } from "@/components/feedback-buttons";
import { MarkdownAnswer } from "@/components/markdown-answer";
import { CitasOrganizacion } from "@/components/pursuits/citas-organizacion";
import type { ChatTurn } from "@/hooks/use-ask";
import type {
  AskMeta,
  CoberturaDocumento,
  DegradedInfo,
  FuenteDocumento,
  ResumenMeta,
  SourcesInfo,
} from "@/lib/ask-stream";

/**
 * Mensaje humano para el fallo de una llamada del asistente. `ask-stream` lanza
 * un `ApiError` con el estado HTTP y el `detail` de la API, o el error de red
 * del navegador: ni uno ni otro se enseñan tal cual (D6). Del `ApiError` solo
 * cuenta el estado: su `detail` («CSRF token mismatch», qué límite de uso se
 * agotó) es para soporte y va al «Detalle técnico» plegado de `PanelError`, con
 * `detalleDeFalloIA`. Salvo con la IA apagada: ahí el estado diría «demasiadas
 * peticiones», y el `detail` es lo que pasa.
 */
export function mensajeDeFalloIA(error: unknown): string {
  if (error instanceof ApiError) {
    return error.tipo === TIPO_IA_APAGADA ? error.message : mensajePorEstado(error.status);
  }
  if (error instanceof Error && /failed to fetch|networkerror|load failed/i.test(error.message)) {
    return MENSAJE_SIN_CONEXION;
  }
  return "El asistente no pudo responder. Vuelve a intentarlo en unos segundos.";
}

/**
 * Lo que va plegado bajo `mensajeDeFalloIA`: estado, método y ruta, y el
 * `detail` que mandó la API. Es lo que distingue un 403 de otro.
 */
export function detalleDeFalloIA(error: unknown): string | undefined {
  return detalleTecnico(error, mensajeDeFalloIA(error));
}

/**
 * Etiqueta de lo que escribe el asistente (F07, ADR-014): una respuesta de
 * modelo no es un dato del expediente, y se dice debajo de cada una. En la
 * ficha de una licitación hay un pliego al que remitir; en el Investigador y
 * el copiloto, los de los expedientes citados.
 */
export const AVISO_GENERADO = "Generado automáticamente · revisa el pliego";
const AVISO_GENERADO_VARIOS = "Generado automáticamente · revisa los pliegos citados";

/** Bloque plegable con los fragmentos del pliego que se mandaron al modelo en un turno. */
function FuentesBlock({ fuentes }: { fuentes: FuenteDocumento[] }) {
  const [open, setOpen] = React.useState(false);
  const idFuentes = React.useId();
  const totalChunks = fuentes.reduce((n, f) => n + (f.chunks?.length ?? 0), 0);
  if (totalChunks === 0) return null;

  return (
    <div className="mt-2">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-controls={idFuentes}
        className="text-tf-meta text-muted-foreground hover:text-foreground flex items-center gap-1 rounded-sm font-medium transition-colors"
      >
        <ChevronRight className={cn("h-3 w-3 transition-[rotate]", open && "rotate-90")} aria-hidden="true" />
        Fuentes del pliego ({totalChunks})
      </button>
      {/* Grid-rows trick: animates height without measuring it, and stays
          interruptible if the user toggles again mid-transition. */}
      <div
        id={idFuentes}
        inert={!open}
        className={cn(
          "grid transition-[grid-template-rows] duration-150 ease-out",
          open ? "mt-2 grid-rows-[1fr]" : "grid-rows-[0fr]",
        )}
      >
        <div className="overflow-hidden">
          <div className="space-y-2">
            {fuentes.map((f, i) => (
              <div key={`${f.id_externo}-${i}`} className="border-border bg-muted/40 rounded-md border p-2">
                <div className="text-tf-meta mb-1 font-medium">
                  {f.id_externo ? (
                    <Link
                      href={`/detalle?lic=${encodeURIComponent(f.id_externo)}`}
                      className="text-primary font-mono hover:underline"
                    >
                      {f.id_externo}
                    </Link>
                  ) : null}
                  {f.titulo ? <span className="text-muted-foreground"> — {f.titulo}</span> : null}
                </div>
                {f.chunks?.map((c, j) => (
                  <blockquote key={j} className="border-border text-tf-meta text-muted-foreground mt-1 border-l-2 pl-2">
                    {(c.tipo || c.filename) && (
                      <span className="font-medium">
                        [
                        {[c.tipo, c.filename, c.page_number != null ? `p. ${c.page_number}` : null]
                          .filter(Boolean)
                          .join(" · ")}
                        ]{" "}
                      </span>
                    )}
                    {c.texto}
                  </blockquote>
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * Citas validadas de un turno (C5.3). El backend ya descartó las que apuntaban
 * a documentos ausentes del contexto, así que lo que se pinta aquí se sostiene.
 *
 * Se listan aparte de `FuentesBlock`: aquel enseña **todo** lo que se le mandó
 * al modelo, y esto enseña lo que el modelo **usó**. Mezclarlos haría creer que
 * la respuesta se apoya en catorce fragmentos cuando citó dos.
 */
function CitasBlock({ info }: { info: SourcesInfo }) {
  if (info.sources.length === 0) return null;
  return (
    <div className="mt-2 space-y-1">
      <p className="text-tf-meta text-muted-foreground font-medium">Citado del pliego ({info.sources.length})</p>
      {info.sources.map((f, i) => (
        <blockquote
          key={`${f.documento_id}-${f.page_number ?? "s"}-${i}`}
          className="border-border text-tf-meta text-muted-foreground border-l-2 pl-2"
        >
          <span className="text-foreground font-medium">
            {f.id_externo ? `${f.id_externo} · ` : ""}
            {[f.tipo, f.filename].filter(Boolean).join(" · ") || `Documento ${f.documento_id}`}
            {f.page_number != null ? `, p. ${f.page_number}` : ""}
          </span>
          <span className="block">{f.cita}</span>
        </blockquote>
      ))}
    </div>
  );
}

/**
 * La respuesta no se apoya en ningún fragmento del pliego (C5.3 / D29).
 *
 * Se pinta distinto a propósito: una respuesta sin fuentes y una con ellas se
 * leen igual de seguras, y esa es exactamente la confusión que la cita viene a
 * evitar. No dice que la respuesta sea falsa — dice que el pliego no la
 * sostiene, que es lo que se sabe.
 */
function SinFuentesNotice() {
  return (
    <p className="text-tf-meta text-muted-foreground mt-2 flex items-start gap-1.5">
      <TriangleAlert className="mt-0.5 h-3 w-3 shrink-0" aria-hidden="true" />
      <span>Sin fuentes en el pliego: esta respuesta no cita ningún fragmento de los documentos.</span>
    </p>
  );
}

/** Aviso: se pidió contexto de una licitación pero la respuesta salió del
 *  resto de licitaciones (no se pudo cargar el expediente). Sin esto el
 *  fallback era silencioso y la respuesta se leía como si fuera del pliego. */
function ScopeFallbackNotice() {
  return (
    <Aviso tone="warning" title="Respuesta sin el contexto de este expediente" className="mt-2">
      No se pudo cargar la licitación (o sus pliegos), así que esta respuesta se basa en el resto de licitaciones y en
      conocimiento general.
    </Aviso>
  );
}

/**
 * F2.8 — lo que de verdad entró en una pregunta cruzada.
 *
 * Una comparación en la que uno de los tres expedientes no cargó, o llegó con
 * su parte del pliego recortada, se leería como una comparación de tres. El
 * backend lo declara en `ask_meta`; aquí se dice con nombre.
 */
function ComparacionNotice({ meta }: { meta: AskMeta }) {
  const expedientes = meta.expedientes ?? [];
  const ausentes = expedientes.filter((e) => !e.encontrado).map((e) => e.id_externo);
  const recortados = expedientes.filter((e) => e.encontrado && e.truncado).map((e) => e.id_externo);
  const sinPliego = expedientes.filter((e) => e.encontrado && e.has_pliego_text === false).map((e) => e.id_externo);
  if (ausentes.length === 0 && recortados.length === 0 && sinPliego.length === 0) return null;
  return (
    <Aviso tone="warning" title="Comparación incompleta" className="mt-2">
      {ausentes.length > 0 && <p>No se pudo cargar: {ausentes.join(", ")}.</p>}
      {sinPliego.length > 0 && <p>Solo con el anuncio, sin pliegos: {sinPliego.join(", ")}.</p>}
      {recortados.length > 0 && <p>Pliego recortado para que quepan todos: {recortados.join(", ")}.</p>}
    </Aviso>
  );
}

/**
 * La búsqueda de licitaciones falló y el modelo respondió sin ellas. Sin este
 * aviso se leía igual que «el corpus no cubre la pregunta», y no lo es: la
 * misma pregunta un momento después sí tiene contexto.
 */
function RecuperacionFallidaNotice() {
  return (
    <Aviso tone="warning" title="No se pudo buscar en las licitaciones" className="mt-2">
      Esta respuesta no se apoya en ellas. Vuelve a preguntar en un momento.
    </Aviso>
  );
}

/** La respuesta sale igual; lo que falta es lo que el equipo ya había escrito. */
function CitasPropiasFallidasNotice() {
  return (
    <p className="text-tf-meta text-muted-foreground mt-2">
      No se pudieron consultar los documentos de tu organización, así que esta respuesta no los cita.
    </p>
  );
}

const ESTADO_DOCUMENTO: Record<string, string> = {
  pending: "pendiente",
  downloaded: "descargado",
  extracted: "procesado",
  error: "error",
  unsupported: "formato no soportado",
  sin_texto: "escaneado sin texto",
};

function coberturaDe(d: CoberturaDocumento) {
  if (d.status !== "extracted") return ESTADO_DOCUMENTO[d.status] ?? d.status;
  const incluidos =
    d.incluidos === 0
      ? "sin fragmentos incluidos"
      : d.incluidos === 1
        ? "1 fragmento incluido"
        : `${d.incluidos} fragmentos incluidos`;
  if (!d.vectores) return `${incluidos} · solo búsqueda por texto`;
  return `${incluidos} · búsqueda por significado en ${d.vectores} de ${d.fragmentos} fragmentos`;
}

function CoberturaPliegos({ documentos }: { documentos: CoberturaDocumento[] }) {
  const parcial = documentos.some((d) => !d.incluidos || d.incluidos < d.fragmentos);
  return (
    <details className="text-tf-meta text-muted-foreground mt-2">
      <summary className="text-foreground cursor-pointer font-medium">
        {parcial ? "Cobertura parcial de los pliegos" : "Cobertura de los pliegos"}
      </summary>
      <ul className="mt-1 space-y-1 wrap-anywhere">
        {documentos.map((d) => (
          <li key={`${d.id_externo}-${d.documento_id}`}>
            <span className="text-foreground">
              {d.id_externo} · {d.filename || `Documento ${d.documento_id}`}
            </span>
            {": "}
            {coberturaDe(d)}.
          </li>
        ))}
      </ul>
    </details>
  );
}

/**
 * Un resumen sin pliego se apoya solo en el anuncio, y se dice con el estado de
 * cada documento: «pendiente» explica por qué falta, «error» que no va a
 * llegar solo.
 */
function ResumenSinPliegoNotice({ meta }: { meta: ResumenMeta }) {
  return (
    <Aviso tone="warning" className="mb-2">
      Resumen basado solo en los datos del anuncio: los pliegos no están disponibles o aún no se han procesado.
      {meta.documentos.length > 0 && (
        <span className="mt-1 flex flex-wrap gap-1.5">
          {meta.documentos.map((d, i) => (
            <Badge key={i} variant="outline" size="sm">
              {d.filename ?? d.tipo ?? "documento"} · {ESTADO_DOCUMENTO[d.status ?? ""] ?? d.status}
            </Badge>
          ))}
        </span>
      )}
    </Aviso>
  );
}

/** De qué órgano es y cuándo cierra una licitación de reserva, con lo que se sepa de las dos cosas. */
function organoYPlazo({ organo_contratacion: organo, fecha_limite: plazo }: Record<string, unknown>): string {
  return [
    typeof organo === "string" && organo ? nombreCortoOrgano(organo) : null,
    typeof plazo === "string" && plazo ? `plazo: ${formatFechaExpediente(plazo)}` : null,
  ]
    .filter(Boolean)
    .join(", ");
}

/** Aviso cuando el asistente no pudo sintetizar respuesta (modo degradado). */
function DegradedNotice({ degraded, onReintentar }: { degraded: DegradedInfo; onReintentar?: () => void }) {
  const docs = degraded.docs ?? [];
  return (
    <Aviso
      tone="warning"
      className="mt-2"
      title={`El asistente no está disponible ahora mismo${degraded.reason === "timeout" ? " (tardó demasiado en responder)" : ""}.`}
      action={
        onReintentar ? (
          <Button size="sm" variant="outline" onClick={onReintentar}>
            Reintentar
          </Button>
        ) : undefined
      }
    >
      {docs.length > 0 && (
        <div className="space-y-1">
          <p>Licitaciones encontradas para tu consulta:</p>
          <ul className="list-disc space-y-0.5 pl-4">
            {docs.map((d, i) => (
              <li key={i}>
                <Link
                  href={`/detalle?lic=${encodeURIComponent(String(d.id_externo ?? ""))}`}
                  className="text-primary hover:underline"
                >
                  {String(d.titulo ?? d.id_externo ?? "Licitación")}
                </Link>
                <span className="text-muted-foreground block empty:hidden">{organoYPlazo(d)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Aviso>
  );
}

export interface ChatThreadProps {
  messages: ChatTurn[];
  streaming: boolean;
  loading: boolean;
  error: Error | null;
  /**
   * «Regenerar» de un turno de resumen: rehace el de ese índice ignorando el
   * caché del servidor. Sin él, el resumen no ofrece regenerarse. Tiene que
   * ser estable: los turnos van memorizados.
   */
  onRegenerarResumen?: (indice: number) => void;
  /** «Reintentar» lo último que se pidió, cuando falló o salió sin respuesta. Estable, como el de arriba. */
  onReintentar?: () => void;
}

/**
 * En qué punto está un turno del asistente. Solo el último pasa por las tres
 * primeras; los anteriores están siempre `terminado`.
 *
 * - `esperando`: sin primer token todavía → esqueleto en vez de burbuja vacía.
 * - `emitiendo`: el stream sigue abierto → cursor al final del texto.
 * - `cerrando`: el stream cerró pero la petición no ha terminado.
 * - `terminado`: ya se puede votar y regenerar.
 */
type FaseTurno = "esperando" | "emitiendo" | "cerrando" | "terminado";

function faseDelUltimoTurno(turno: ChatTurn | undefined, streaming: boolean, loading: boolean): FaseTurno {
  if (!streaming && !loading) return "terminado";
  if (loading && turno?.role === "assistant" && !turno.content) return "esperando";
  return streaming ? "emitiendo" : "cerrando";
}

interface TurnoAsistenteProps {
  turno: ChatTurn;
  /** Posición en el hilo: es lo que se regenera. */
  indice: number;
  /** La pregunta que lo originó: la hashea el voto de los pulgares. */
  pregunta: string | undefined;
  fase: FaseTurno;
  onRegenerarResumen?: (indice: number) => void;
  /** Solo en el último turno: los anteriores ya no se repiten. */
  onReintentar?: () => void;
}

/**
 * Un turno del asistente.
 *
 * `memo` porque mientras la última respuesta se emite el hilo entero se repinta
 * en cada frame, y los turnos anteriores —el mismo objeto, las mismas banderas—
 * no tienen nada que repintar: solo el último recibe props nuevas.
 */
const TurnoAsistente = React.memo(function TurnoAsistente({
  turno,
  indice,
  pregunta,
  fase,
  onRegenerarResumen,
  onReintentar,
}: TurnoAsistenteProps) {
  const esResumen = turno.modo === "resumen";
  // Este turno se pidió sobre un expediente concreto: el alcance cambia de un
  // turno a otro. Con varios pedidos, lo que faltó lo dice `ComparacionNotice`.
  const esperaExpediente = turno.expedientesPedidos?.length === 1;
  // Los expedientes que el modelo pudo citar: los pedidos y los del contexto.
  const { askMeta, expedientesPedidos, fuentes } = turno;
  const cobertura = askMeta?.cobertura ?? turno.resumenMeta?.cobertura;
  const expedientes = React.useMemo(
    () => [
      ...(expedientesPedidos ?? []),
      ...(askMeta?.ids_contexto ?? []),
      ...(fuentes ?? []).flatMap((fuente) => fuente.id_externo ?? []),
    ],
    [askMeta, expedientesPedidos, fuentes],
  );
  return (
    <div className="text-tf-body">
      {esResumen && turno.resumenMeta && !turno.resumenMeta.has_pliego_text ? (
        <ResumenSinPliegoNotice meta={turno.resumenMeta} />
      ) : null}
      {turno.content ? (
        <MarkdownAnswer text={turno.content} expedientes={expedientes} />
      ) : fase === "esperando" ? (
        <div className="space-y-2">
          <Skeleton className="h-4 w-3/4" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-5/6" />
        </div>
      ) : null}
      {fase === "emitiendo" && turno.content ? (
        <span className="text-primary motion-safe:animate-pulse" aria-hidden="true">
          ▌
        </span>
      ) : null}
      {esperaExpediente && turno.askMeta && turno.askMeta.contexto === "general" ? <ScopeFallbackNotice /> : null}
      {turno.askMeta?.expedientes ? <ComparacionNotice meta={turno.askMeta} /> : null}
      {turno.askMeta?.recuperacion_fallida ? <RecuperacionFallidaNotice /> : null}
      {turno.degraded ? (
        // El resumen ya tiene «Regenerar».
        <DegradedNotice
          degraded={turno.degraded}
          onReintentar={fase === "terminado" && !esResumen ? onReintentar : undefined}
        />
      ) : null}
      {turno.sources ? <CitasBlock info={turno.sources} /> : null}
      {turno.fuentesOrganizacion ? <CitasOrganizacion citas={turno.fuentesOrganizacion} /> : null}
      {turno.askMeta?.citas_propias_fallidas ? <CitasPropiasFallidasNotice /> : null}
      {turno.sources?.sinFuentes ? <SinFuentesNotice /> : null}
      {cobertura?.length && (!esResumen || turno.resumenMeta?.has_pliego_text) ? (
        <CoberturaPliegos documentos={cobertura} />
      ) : null}
      {turno.fuentes && turno.fuentes.length > 0 ? <FuentesBlock fuentes={turno.fuentes} /> : null}
      {turno.content && !turno.degraded && fase === "terminado" ? (
        <>
          <p className="text-tf-micro text-muted-foreground mt-2">
            {esperaExpediente ? AVISO_GENERADO : AVISO_GENERADO_VARIOS}
          </p>
          {/* El resumen no responde a una pregunta del usuario: su voto va
              con la etiqueta del modo, como iba en la pestaña de la ficha. */}
          <FeedbackButtons
            modo={esResumen ? "resumen" : "pregunta"}
            pregunta={esResumen ? undefined : pregunta}
            licitacionId={esperaExpediente ? expedientesPedidos?.[0] : undefined}
          />
        </>
      ) : null}
      {esResumen && fase === "terminado" && onRegenerarResumen ? (
        <div className="mt-2 flex items-center gap-2">
          {/* Regenerar fuerza al proveedor: el acierto de caché ya se sirvió. */}
          <Button variant="ghost" size="sm" onClick={() => onRegenerarResumen(indice)}>
            Regenerar
          </Button>
          {turno.resumenMeta?.cached ? (
            <span className="text-tf-micro text-muted-foreground">Resumen guardado de una generación anterior.</span>
          ) : null}
        </div>
      ) : null}
    </div>
  );
});

const UMBRAL_FIN_SCROLL_PX = 120;

/** Busca el ancestro con desplazamiento vertical del hilo (en el asistente es el cuerpo del Sheet). */
function contenedorDesplazable(el: HTMLElement): HTMLElement | null {
  let actual = el.parentElement;
  while (actual && actual !== document.body && actual !== document.documentElement) {
    const { overflowY } = window.getComputedStyle(actual);
    if (overflowY === "auto" || overflowY === "scroll" || overflowY === "overlay") {
      return actual;
    }
    actual = actual.parentElement;
  }
  return null;
}

function estaCercaDelFinal(contenedor: HTMLElement): boolean {
  return contenedor.scrollHeight - contenedor.scrollTop - contenedor.clientHeight <= UMBRAL_FIN_SCROLL_PX;
}

/**
 * El hilo de la conversación, sin caja de texto: lo pinta el asistente único
 * (`components/asistente/asistente-panel.tsx`), que es quien escribe.
 */
export function ChatThread({ messages, streaming, loading, error, onRegenerarResumen, onReintentar }: ChatThreadProps) {
  const bottomRef = React.useRef<HTMLDivElement>(null);
  const userTurnCount = messages.reduce((n, m) => n + (m.role === "user" ? 1 : 0), 0);
  const prevUserTurnCountRef = React.useRef(userTurnCount);
  const forzarScrollRef = React.useRef(false);

  // Como mucho un scroll por frame. `scrollIntoView` fuerza un layout, y con
  // una respuesta emitiéndose `messages` cambia sin parar: el scroll se
  // programa para el frame siguiente y un cambio posterior dentro del mismo
  // frame lo sustituye en vez de sumarle otro. Sólo acompaña si el usuario
  // está cerca del final del contenedor (o acaba de enviar un mensaje), para
  // no arrastrarlo hacia abajo si subió a leer texto anterior durante el
  // streaming.
  React.useEffect(() => {
    if (userTurnCount > prevUserTurnCountRef.current) {
      forzarScrollRef.current = true;
    } else if (userTurnCount < prevUserTurnCountRef.current) {
      forzarScrollRef.current = false;
    }
    prevUserTurnCountRef.current = userTurnCount;

    const nodo = bottomRef.current;
    if (!nodo) return;
    const contenedor = contenedorDesplazable(nodo);
    if (!forzarScrollRef.current && contenedor && !estaCercaDelFinal(contenedor)) return;

    const frame = requestAnimationFrame(() => {
      forzarScrollRef.current = false;
      nodo.scrollIntoView({ block: "end" });
    });
    return () => cancelAnimationFrame(frame);
  }, [messages, userTurnCount]);

  const faseUltimo = faseDelUltimoTurno(messages[messages.length - 1], streaming, loading);

  return (
    <div className="space-y-3">
      {messages.map((m, i) => {
        if (m.role === "user") {
          return (
            <div key={i} className="flex justify-end">
              <div className="bg-muted text-tf-body max-w-[85%] rounded-xl px-3 py-2 whitespace-pre-wrap">
                {m.content}
              </div>
            </div>
          );
        }
        return (
          <TurnoAsistente
            key={i}
            indice={i}
            turno={m}
            pregunta={messages[i - 1]?.content}
            fase={i === messages.length - 1 ? faseUltimo : "terminado"}
            onRegenerarResumen={onRegenerarResumen}
            // Con un fallo debajo, el «Reintentar» es el suyo.
            onReintentar={i === messages.length - 1 && !error ? onReintentar : undefined}
          />
        );
      })}

      {/* Un solo aviso: el hilo no pasa por React Query, así que no hay toast
          que callar. Mensaje humano; lo que dijo la API, plegado. */}
      {error && (
        <PanelError
          variant="inline"
          title="No se pudo obtener la respuesta"
          message={mensajeDeFalloIA(error)}
          detail={detalleDeFalloIA(error)}
          onRetry={onReintentar}
        />
      )}
      <div ref={bottomRef} />
    </div>
  );
}
