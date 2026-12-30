import { ExternalLink } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import type { LicitacionPublica } from "@/lib/publico-api";
import { urlHttp } from "@/lib/url-http";
import { cn, formatCurrency } from "@/lib/utils";
import { fechaOpcional } from "./ficha-formato";
import { CTA_PRIMARIO } from "./piel-publica";
import { plazoPresentacion } from "./plazo";

/**
 * Lo que decide si el anuncio interesa —cuánto, hasta cuándo y desde cuándo— y
 * la salida al anuncio oficial, en la hoja que acompaña a la lectura desde `lg`.
 * En móvil va justo tras el titular.
 *
 * Todo son valores del endpoint tal cual: aquí no se calcula ni se interpreta
 * nada (ADR-014). Lo único que se decide es cómo se dice el plazo: un «Fecha
 * límite» sobre un plazo vencido se lee como una convocatoria abierta, y esta
 * ficha es lo primero que ve quien llega desde un buscador, así que el rótulo
 * cambia y bajo la fecha van los días que quedan. Un dato que la fuente no
 * publica no ocupa hueco.
 *
 * El aviso del pie evita el error caro: lo que se lee aquí es un anuncio
 * reutilizado, y el documento con el que se presenta una oferta es otro.
 */
export function PanelAnuncio({ lic, className }: { lic: LicitacionPublica; className?: string }) {
  const plazo = plazoPresentacion(lic);
  const restoPlazo = plazo?.cerradoPorEstado ? "Ya no admite ofertas" : plazo?.resto;
  const publicacion = fechaOpcional(lic.fecha_publicacion);
  // La URL del anuncio la escribe quien publica: sin http(s), no hay enlace.
  const anuncio = urlHttp(lic.url);

  return (
    <aside aria-label="Resumen del anuncio" className={cn("border-divider bg-card rounded-xl border p-6", className)}>
      {(lic.importe || plazo || publicacion) && (
        <dl className="border-divider mb-5 flex flex-col gap-x-12 gap-y-6 border-b pb-6 sm:max-lg:flex-row">
          {lic.importe ? (
            <div>
              <dt className="text-muted-foreground text-sm">Presupuesto</dt>
              <dd className="font-display tf-tnum mt-1 text-3xl leading-tight font-semibold tracking-[-0.02em]">
                {formatCurrency(lic.importe)}
              </dd>
            </div>
          ) : null}
          {plazo && (
            <div>
              <dt className="text-muted-foreground text-sm">{plazo.vencido ? "Plazo cerrado" : "Fecha límite"}</dt>
              <dd className="tf-tnum mt-0.5 text-lg font-semibold">{plazo.fecha}</dd>
              {restoPlazo && (
                <dd
                  className={cn(
                    "text-sm first-letter:uppercase",
                    plazo.urgente ? "font-semibold" : "text-muted-foreground",
                  )}
                >
                  {restoPlazo}
                </dd>
              )}
            </div>
          )}
          {publicacion && (
            <div>
              <dt className="text-muted-foreground text-sm">Publicación</dt>
              <dd className="tf-tnum mt-0.5 text-lg font-semibold">{publicacion}</dd>
            </div>
          )}
        </dl>
      )}
      {anuncio && (
        <a href={anuncio} rel="nofollow noopener" target="_blank" className={cn(CTA_PRIMARIO, "mb-4 w-full px-4")}>
          Ver el anuncio oficial
          <ExternalLink className="h-4 w-4 flex-none" aria-hidden="true" />
          <AvisoPestanaNueva />
        </a>
      )}
      <p className="text-muted-foreground text-sm leading-relaxed">
        Para presentar oferta, el documento válido es el del perfil del contratante.
      </p>
    </aside>
  );
}
