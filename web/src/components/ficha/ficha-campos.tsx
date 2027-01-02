"use client";

import { Fact, REJILLA_DATOS, ROTULO_DATO } from "@/components/console/panel";
import { CodigoLegible } from "@/components/codigo-legible";
import { PagoAdministracion } from "@/components/pago-administracion";
import { tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import { duracionLegible, hitosDelExpediente, type Hito } from "./ficha-fechas";

/**
 * Los campos publicados del expediente, en la rejilla de 1 px de la consola.
 *
 * El órgano ya va bajo el título, la fecha límite en las cifras y las demás en
 * la cronología: aquí no se repiten. La ficha completa añade la comunidad y la
 * provincia en campos sueltos, y el valor estimado.
 */
export function FichaCampos({
  licitacion: l,
  variante,
  children,
}: {
  licitacion: LicitacionDetail;
  variante: "inspector" | "completa";
  /** Más `Fact`, delante: lo que la pantalla no dice en su cabecera. */
  children?: React.ReactNode;
}) {
  return (
    <div className={cn(REJILLA_DATOS, "grid-cols-2", variante === "completa" && "lg:grid-cols-4")}>
      {children}
      <Fact
        label="Tipo de contrato"
        value={l.tipo_contrato ? <CodigoLegible familia="tipo_contrato" codigo={l.tipo_contrato} /> : null}
      />
      {/* F1.7 — etiqueta legible y definición desde `/meta/filters`. */}
      <Fact
        label="Procedimiento"
        value={l.procedimiento ? <CodigoLegible familia="procedimiento" codigo={l.procedimiento} /> : null}
      />
      <Fact
        label="Tramitación"
        value={l.tramitacion ? <CodigoLegible familia="tramitacion" codigo={l.tramitacion} /> : null}
      />
      <Fact label="CPV" value={l.cpv} variant="codigo" />
      <Fact label="Tecnología" value={nombreTecnologia(l.tecnologia)} />
      {variante === "completa" && (
        <>
          <Fact label="Comunidad autónoma" value={l.ccaa} />
          <Fact
            label="Provincia"
            value={
              l.provincia && l.nuts_code ? (
                <>
                  {l.provincia} <span className="text-tf-micro text-muted-foreground font-mono">{l.nuts_code}</span>
                </>
              ) : (
                l.provincia
              )
            }
          />
          <Fact
            label="Valor estimado"
            value={l.valor_estimado != null ? formatCurrency(l.valor_estimado) : null}
            variant="cifra"
          />
        </>
      )}
      {/* La duración y las prórrogas, tal como las publica el anuncio: con el
          importe son lo que dice de qué tamaño es el contrato. */}
      <Fact label="Duración" value={duracionLegible(l.duracion_valor, l.duracion_unidad)} />
      <Fact
        label="Prórroga"
        value={l.prorroga_descripcion}
        className={variante === "completa" ? "lg:col-span-3" : "col-span-2"}
      />
      <Fact label="Fondos europeos" value={<Fondos fondos={l.fondos} />} className="col-span-2" />
      <Fact label="Contacto del órgano" value={<Contacto contacto={l.contacto} />} className="col-span-2" />
      {l.pago && (
        <Fact label="Pago a proveedores" value={<PagoAdministracion pago={l.pago} />} className="col-span-full" />
      )}
    </div>
  );
}

const NO_CONSTA = <span className="text-muted-foreground">No consta</span>;

/** Que el anuncio no lo diga no es que no los haya: se dice con palabras, y no con la raya de vacío. */
function Fondos({ fondos }: Pick<LicitacionDetail, "fondos">) {
  if (!fondos) return NO_CONSTA;
  const programas = (fondos.programas ?? []).join(", ");
  // Con un programa nacional, que haya fondos europeos sigue sin constar.
  const detalle = [fondos.europeos ? null : programas, fondos.descripcion].filter(Boolean).join(". ");
  return (
    <>
      {fondos.europeos == null ? NO_CONSTA : fondos.europeos ? programas || "Sí" : "No"}
      {detalle ? (
        <span className="text-tf-meta text-muted-foreground mt-0.5 block font-normal text-pretty wrap-anywhere">
          {detalle}
        </span>
      ) : null}
    </>
  );
}

/** El número como lo marca un teléfono, o `null` si lo publicado no lo es entero («Ext. 1203»). */
function marcable(telefono: string): string | null {
  const cifras = telefono.replace(/[\s().-]/g, "");
  return /^(\d{9}|(\+|00)\d{8,15})$/.test(cifras) ? cifras : null;
}

const ENLACE_CONTACTO = "diana-tactil text-primary hover:underline";

function Contacto({ contacto }: Pick<LicitacionDetail, "contacto">) {
  const { email, telefono } = contacto ?? {};
  if (!email && !telefono) return NO_CONSTA;
  const numero = telefono ? marcable(telefono) : null;
  return (
    <span className="flex flex-wrap gap-x-4 gap-y-1">
      {email ? (
        <a href={`mailto:${email}`} className={cn(ENLACE_CONTACTO, "wrap-anywhere")}>
          {email}
        </a>
      ) : null}
      {telefono && numero ? (
        <a href={`tel:${numero}`} className={cn(ENLACE_CONTACTO, "tf-tnum")}>
          {telefono}
        </a>
      ) : telefono ? (
        <span className="tf-tnum">{telefono}</span>
      ) : null}
    </span>
  );
}

/**
 * El punto de la fecha límite, en clases estáticas: el JIT de Tailwind no ve una
 * compuesta en tiempo de ejecución. Solo se tiñe en la última semana, como su
 * texto (`tonoPlazo`); si queda más, es un hito por venir como los demás.
 */
const PUNTO_POR_VENIR = "bg-muted-foreground/40";
const PUNTO_LIMITE: Record<NonNullable<Hito["banda"]>, string> = {
  pasado: "bg-muted-foreground/60",
  critico: "bg-[hsl(var(--urgency-critical))]",
  alto: "bg-[hsl(var(--urgency-high))]",
  medio: PUNTO_POR_VENIR,
  holgado: PUNTO_POR_VENIR,
};

function clasePunto(hito: Hito): string {
  if (hito.clave === "hoy") return "border-2 border-primary bg-card";
  if (hito.clave === "limite" && hito.banda) return PUNTO_LIMITE[hito.banda];
  return hito.pasado ? "bg-primary" : PUNTO_POR_VENIR;
}

/**
 * Publicación, fecha límite, inicio y fin en una línea, con «hoy» en su sitio:
 * de un vistazo, si aún se puede presentar oferta y cuánto queda de contrato.
 * En móvil la línea se pone en vertical.
 */
export function FichaCalendario({
  licitacion,
  className,
}: {
  licitacion: Parameters<typeof hitosDelExpediente>[0];
  className?: string;
}) {
  const hitos = hitosDelExpediente(licitacion);
  if (hitos.length === 0) return null;
  return (
    <ol
      aria-label="Calendario del expediente"
      // Una columna igual por hito con `grid-flow-col` + `auto-cols-fr`, sin
      // contar los hitos en un `style`: la ficha se pinta en servidor y una CSP
      // sin `'unsafe-inline'` bloquea ese atributo (C2.8).
      className={cn("flex flex-col gap-2 sm:grid sm:auto-cols-fr sm:grid-flow-col sm:gap-0", className)}
    >
      {hitos.map((hito, i) => {
        const siguiente = hitos[i + 1];
        // El tramo hasta el siguiente hito está recorrido si ese hito ya pasó.
        const recorrido = siguiente?.pasado ?? false;
        return (
          <li key={hito.clave} className="flex items-center gap-2 sm:flex-col sm:items-stretch sm:gap-1.5">
            <span aria-hidden="true" className="flex flex-none items-center">
              <span className={cn("h-2.5 w-2.5 flex-none rounded-full", clasePunto(hito))} />
              {siguiente && (
                <span className={cn("hidden h-0.5 flex-1 sm:block", recorrido ? "bg-primary" : "bg-border")} />
              )}
            </span>
            <span className="flex min-w-0 flex-col sm:pr-2">
              <span className={ROTULO_DATO}>{hito.etiqueta}</span>
              <span className="tf-tnum text-tf-body flex flex-wrap items-baseline gap-x-1.5 font-medium">
                {formatFechaExpediente(hito.fecha)}{" "}
                {hito.plazo && hito.banda && (
                  <span
                    className={cn(
                      "text-tf-meta whitespace-nowrap",
                      tonoPlazo({ banda: hito.banda }, "text-muted-foreground"),
                    )}
                  >
                    {hito.plazo}
                  </span>
                )}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
