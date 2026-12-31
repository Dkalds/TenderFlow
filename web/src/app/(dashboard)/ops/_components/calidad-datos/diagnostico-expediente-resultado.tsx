import type { ReactNode } from "react";

import { EnlaceIr } from "@/components/console/panel";
import { EnlaceFicha, rutaFicha } from "@/components/ficha/enlace-ficha";
import { TIPOS_REPORTE, type TipoReporte } from "@/hooks/use-reportar-dato";
import { estadoLabel } from "@/lib/estados";
import { fuenteOrigen } from "@/lib/fuentes";
import { formatDateTime, formatFechaExpediente, formatNumber } from "@/lib/utils";
import type { Diagnostico } from "../../_hooks/use-diagnostico-expediente";

const DOCUMENTO: Record<string, string> = {
  pending: "Por descargar",
  downloaded: "Descargado, sin leer todavía",
  extracted: "Con el texto leído",
  error: "Falló",
  unsupported: "En un formato que no sabemos leer",
  sin_texto: "Escaneado, sin texto que leer",
  sin_publicar: "Anunciado, pero la fuente aún no lo ha publicado",
};

const FICHA: Record<string, string> = {
  extracted: "Hecha",
  needs_review: "Hecha, con algo por confirmar",
  failed: "Falló",
};

const SENAL: Record<Diagnostico["tecnologias"][number]["senales"][number], string> = {
  titulo: "título o descripción",
  clasificador: "clasificador",
  palabras_del_pliego: "palabras del pliego",
  ia_del_pliego: "lectura del pliego con IA",
};

/** Lo normal en un bloque: no hay nada que mirar. */
function Nada({ children }: { children: ReactNode }) {
  return <p className="text-muted-foreground">{children}</p>;
}

function Bloque({
  rotulo,
  href,
  enlace,
  children,
}: {
  rotulo: string;
  href?: string;
  enlace?: string;
  children: ReactNode;
}) {
  return (
    <div className="grid gap-x-6 gap-y-1 py-3 md:grid-cols-[10rem_minmax(0,1fr)_auto]">
      <dt className="text-tf-meta text-muted-foreground font-medium">{rotulo}</dt>
      <dd className="text-tf-body min-w-0 space-y-1">{children}</dd>
      {href && (
        <dd>
          <EnlaceIr href={href}>{enlace}</EnlaceIr>
        </dd>
      )}
    </div>
  );
}

/** El texto literal de un error: lo escribe una máquina o un tercero, y va como dato. */
function Literal({ children }: { children: ReactNode }) {
  return <p className="text-tf-meta text-muted-foreground max-w-prose font-mono break-words">{children}</p>;
}

function plazo({ en_plazo, fecha_limite }: Diagnostico): string {
  if (!fecha_limite) return "La fuente no da fecha límite";
  const dia = formatFechaExpediente(fecha_limite);
  return en_plazo ? `Admite ofertas hasta el ${dia}` : `Ya no admite ofertas (el plazo era el ${dia})`;
}

function Par({ par, texto }: { par: Diagnostico["copias"][number]; texto: string }) {
  return (
    <p>
      {texto}{" "}
      <EnlaceFicha
        idExterno={par.id_externo}
        className="decoration-divider hover:text-foreground underline underline-offset-4"
      >
        {par.titulo ?? par.id_externo}
      </EnlaceFicha>
      {par.confirmado ? null : <span className="text-warning"> · sin decidir</span>}
    </p>
  );
}

/** Lo que sabe la ingesta de un expediente, bloque a bloque y con el enlace a donde se decide. */
export function ResultadoDiagnostico({ d }: { d: Diagnostico }) {
  const ficha = d.ficha;
  const enlaceFicha = rutaFicha(d.id_externo);
  return (
    <div>
      <h3 className="text-tf-body font-medium">
        <EnlaceFicha
          idExterno={d.id_externo}
          className="decoration-divider hover:text-foreground underline underline-offset-4"
        >
          {d.titulo ?? "Sin título"}
        </EnlaceFicha>
      </h3>
      <p className="text-tf-meta text-muted-foreground font-mono break-all">{d.id_externo}</p>

      <dl className="divide-divider border-divider mt-3 divide-y border-t">
        <Bloque rotulo="Fuente">
          <p>{fuenteOrigen(d.fuente)?.nombre ?? d.fuente}</p>
          <p className="text-tf-meta text-muted-foreground">
            Entró el {formatDateTime(d.primera_lectura_at)} · última lectura el {formatDateTime(d.ultima_lectura_at)}
          </p>
        </Bloque>

        <Bloque rotulo="Estado y plazo">
          <p>{estadoLabel(d.estado) || "La fuente no da estado"}</p>
          <p className="text-tf-meta text-muted-foreground">{plazo(d)}</p>
        </Bloque>

        <Bloque rotulo="Duplicados" href="#duplicados" enlace="Decidir duplicados">
          {d.copia_de.map((par) => (
            <Par key={par.id_externo} par={par} texto={par.confirmado ? "Es una copia de" : "Puede ser una copia de"} />
          ))}
          {/* Los listados esconden también las copias sin decidir (ADR-026). */}
          {d.copia_de.length > 0 && (
            <p className="text-tf-meta text-muted-foreground">Por eso no sale en los listados: sale el otro.</p>
          )}
          {d.copias.map((par) => (
            <Par
              key={par.id_externo}
              par={par}
              texto={par.confirmado ? "Tiene una copia:" : "Puede tener una copia:"}
            />
          ))}
          {d.copia_de.length + d.copias.length === 0 && <Nada>No es copia de otro ni tiene copias</Nada>}
        </Bloque>

        <Bloque rotulo="Documentos" href={enlaceFicha} enlace="Ver los documentos">
          {d.documentos.map((grupo) => (
            <div key={`${grupo.estado} ${grupo.motivo}`}>
              <p>
                {DOCUMENTO[grupo.estado] ?? grupo.estado}: {formatNumber(grupo.n)}
              </p>
              {grupo.motivo && <Literal>{grupo.motivo}</Literal>}
            </div>
          ))}
          {d.documentos.length === 0 && <Nada>El anuncio no enlaza ningún documento</Nada>}
        </Bloque>

        <Bloque rotulo="Ficha del pliego" href={enlaceFicha} enlace="Ver la ficha">
          {ficha ? (
            <>
              <p>
                {FICHA[ficha.estado] ?? ficha.estado}
                {ficha.motivo ? `: ${ficha.motivo}` : null}
              </p>
              <p className="text-tf-meta text-muted-foreground">
                {formatDateTime(ficha.actualizada_at)} · {ficha.modelo ?? "sin modelo anotado"}
                {ficha.intentos > 0 &&
                  ` · ${formatNumber(ficha.intentos)} ${ficha.intentos === 1 ? "intento fallido" : "intentos fallidos"}`}
              </p>
              {ficha.error && <Literal>{ficha.error}</Literal>}
            </>
          ) : (
            <Nada>Aún no se ha intentado</Nada>
          )}
        </Bloque>

        <Bloque rotulo="Tecnologías" href="/ops?vista=etiquetado" enlace="Ir a Etiquetado">
          {d.tecnologias.map((t) => (
            <p key={t.tecnologia}>
              {t.tecnologia}
              <span className="text-tf-meta text-muted-foreground">
                {" "}
                · por {t.senales.map((s) => SENAL[s]).join(", ")}
              </span>
            </p>
          ))}
          {d.tecnologias.length === 0 && <Nada>No se le ha detectado ninguna</Nada>}
        </Bloque>

        <Bloque rotulo="Órgano" href="#organos" enlace="Decidir órganos">
          <p>{d.organo.nombre ?? "La fuente no da órgano"}</p>
          {d.organo.nombre && (
            <p className="text-tf-meta text-muted-foreground">
              {d.organo.canonico
                ? `Asociado a ${d.organo.canonico}`
                : d.organo.en_revision
                  ? "Se parece a uno conocido y espera decisión"
                  : "Sin asociar a un órgano conocido"}
            </p>
          )}
        </Bloque>

        <Bloque rotulo="Empresas" href="/competencia?vista=revision" enlace="Decidir empresas">
          {d.empresas_en_revision.length === 0 ? (
            <Nada>Ningún adjudicatario espera decisión</Nada>
          ) : (
            <p>Esperan decisión: {d.empresas_en_revision.join(", ")}</p>
          )}
        </Bloque>

        <Bloque rotulo="Datos reportados" href="#reportes" enlace="Ver los reportes">
          {d.reportes_abiertos.map((r) => (
            <p key={`${r.tipo} ${r.creado_at}`}>
              {TIPOS_REPORTE[r.tipo as TipoReporte] ?? r.tipo}
              <span className="text-tf-meta text-muted-foreground"> · {formatDateTime(r.creado_at)}</span>
            </p>
          ))}
          {d.reportes_abiertos.length === 0 && <Nada>Ninguno por contrastar</Nada>}
        </Bloque>

        <Bloque rotulo="Errores de la ingesta" href="/ops?vista=ejecuciones" enlace="Ir a la cola de errores">
          {d.errores_ingesta.map((e) => (
            <div key={e.id}>
              <p>
                Entrada {e.id} · {e.agotado ? "agotada" : "abierta"} · último intento el{" "}
                {formatDateTime(e.ultimo_intento_at)}
              </p>
              <Literal>{e.error}</Literal>
            </div>
          ))}
          {d.errores_ingesta.length === 0 ? (
            <Nada>Ninguno sin resolver</Nada>
          ) : (
            <p className="text-tf-meta text-muted-foreground">
              Una entrada, abierta o agotada, se cierra sola si el expediente vuelve a llegar de la fuente y entra bien.
            </p>
          )}
        </Bloque>
      </dl>
    </div>
  );
}
