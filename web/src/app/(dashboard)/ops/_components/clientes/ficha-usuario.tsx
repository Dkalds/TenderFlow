"use client";

/**
 * La ficha de una persona, en un panel lateral para no perder la tabla desde la
 * que se abre: si puede entrar y por qué, qué tiene configurado, qué se le ha
 * mandado, por qué no se le avisó de un expediente y lo que se puede hacer.
 *
 * Solo recuentos, fechas y estados. Lo que no consta se dice, no se pone a cero.
 */

import * as React from "react";
import { ROLE_LABELS } from "@/app/(dashboard)/equipo/_lib/etiquetas";
import { Aviso, Fact, PanelError, REJILLA_DATOS, SectionTitle } from "@/components/console/panel";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { PURSUIT_STATUSES } from "@/hooks/use-pursuits";
import { useSession } from "@/lib/auth";
import { cn, formatDate, formatDateTime, formatNumber } from "@/lib/utils";
import { useFichaUsuario, type Ficha } from "../../_hooks/use-ficha-usuario";
import { FichaAcciones } from "./ficha-acciones";
import { FichaAviso } from "./ficha-aviso";

const FRECUENCIA: Record<string, string> = {
  immediate: "En cuanto se detecta",
  daily: "Resumen diario",
  weekly: "Resumen semanal",
};

export function FichaUsuario({ userId, onClose }: { userId: number | null; onClose: () => void }) {
  // La última que se abrió: sin ella el panel se vaciaría mientras se cierra.
  const [abierta, setAbierta] = React.useState(userId);
  if (userId !== null && userId !== abierta) setAbierta(userId);

  return (
    <Sheet open={userId !== null} onOpenChange={(sigue) => !sigue && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        {abierta !== null && <Contenido key={abierta} userId={abierta} />}
      </SheetContent>
    </Sheet>
  );
}

function Contenido({ userId }: { userId: number }) {
  const { data: persona, error, refetch } = useFichaUsuario(userId);
  const { user } = useSession();
  const anonima = persona && !persona.email;
  const correo = persona?.display_name ? persona.email : null;

  return (
    <>
      <SheetHeader className="mb-5 pr-6 text-left">
        <SheetTitle className="break-words">
          {anonima
            ? `Cuenta anonimizada #${userId}`
            : persona
              ? persona.display_name || persona.email
              : "Ficha de la persona"}
        </SheetTitle>
        <SheetDescription className="text-tf-meta text-muted-foreground break-words">
          {persona
            ? [
                correo,
                persona.is_admin && "Administrador",
                persona.deactivated_at && `Desactivada el ${formatDate(persona.deactivated_at)}`,
                `Alta: ${persona.created_at ? formatDate(persona.created_at) : "no consta"}`,
              ]
                .filter(Boolean)
                .join(" · ")
            : "Quién es, si puede entrar y qué le llega"}
        </SheetDescription>
      </SheetHeader>
      {persona ? (
        <div className="space-y-7">
          <Entrada persona={persona} />
          <Configurado persona={persona} />
          <Recibido persona={persona} />
          <section aria-labelledby="ficha-aviso">
            <SectionTitle as="h3" id="ficha-aviso">
              ¿Por qué no se le avisó de un expediente?
            </SectionTitle>
            <FichaAviso userId={userId} />
          </section>
          <section aria-labelledby="ficha-acciones">
            <SectionTitle as="h3" id="ficha-acciones">
              Qué puedes hacer
            </SectionTitle>
            {persona.id === user?.user_id ? (
              <p className="text-tf-body">Es tu cuenta: tu contraseña y tus sesiones se cambian en Ajustes.</p>
            ) : persona.deactivated_at ? (
              <p className="text-tf-body">
                {anonima
                  ? "Nada: sus datos ya se borraron."
                  : "La cuenta está desactivada. Reactívala en Administración › Usuarios y podrás ayudarle desde aquí."}
              </p>
            ) : (
              <FichaAcciones persona={persona} />
            )}
          </section>
        </div>
      ) : error ? (
        <PanelError title="No se pudo cargar la ficha" error={error} onRetry={() => void refetch()} />
      ) : (
        <div className="space-y-3" role="status" aria-label="Cargando la ficha">
          <Skeleton className="h-16 w-full rounded-xl" />
          <Skeleton className="h-32 w-full rounded-xl" />
          <Skeleton className="h-32 w-full rounded-xl" />
        </div>
      )}
    </>
  );
}

function Entrada({ persona }: { persona: Ficha }) {
  const { ficha } = persona;
  const { puede_entrar: puede, motivos } = ficha.entrada;
  return (
    <section aria-label="Si puede entrar" className="space-y-3">
      <Aviso
        role="note"
        tone={!puede ? "danger" : motivos.length > 0 ? "warning" : "success"}
        title={puede ? "Puede entrar" : "No puede entrar"}
      >
        {motivos.length > 0 ? (
          <ul className="space-y-1">
            {motivos.map((motivo) => (
              <li key={motivo.codigo}>{motivo.texto}</li>
            ))}
          </ul>
        ) : (
          "Tiene acceso y con qué entrar. Aquí no se ve el tope de 5 fallos en 5 minutos desde una misma red."
        )}
      </Aviso>
      <div className={cn(REJILLA_DATOS, "grid-cols-2")}>
        <Fact
          label="Último uso"
          value={persona.last_access ? formatDateTime(persona.last_access) : "No consta ninguno"}
        />
        <Fact label="Sesiones abiertas" variant="cifra" value={formatNumber(ficha.sesiones_abiertas)} />
        <Fact label="Verificación en dos pasos" value={ficha.verificacion_dos_pasos ? "Activada" : "Sin activar"} />
        <Fact label="Asistentes enlazados" variant="cifra" value={formatNumber(ficha.conexiones_mcp)} />
      </div>
      <Lista
        titulo="Últimos intentos fallidos"
        vacio="No consta ninguno."
        filas={ficha.intentos_fallidos.map((fallo) => [formatDateTime(fallo.cuando), fallo.texto])}
      />
    </section>
  );
}

function Configurado({ persona }: { persona: Ficha }) {
  const { ficha } = persona;
  const oportunidades = PURSUIT_STATUSES.filter((estado) => ficha.oportunidades[estado]).map(
    (estado) => `${formatNumber(ficha.oportunidades[estado])} ${statusLabel(estado).toLowerCase()}`,
  );
  return (
    <section aria-labelledby="ficha-configurado" className="space-y-3">
      <SectionTitle as="h3" id="ficha-configurado">
        Qué tiene configurado
      </SectionTitle>
      {ficha.organizaciones.length === 0 ? (
        <p className="text-tf-body">No pertenece a ninguna organización.</p>
      ) : (
        <ul className="divide-divider divide-y">
          {ficha.organizaciones.map((org) => (
            <li key={org.id} className="py-2 first:pt-0">
              <p className="text-tf-body font-medium break-words">
                {org.personal ? "Su espacio personal" : org.nombre}
              </p>
              <p className="text-tf-meta text-muted-foreground">
                {[
                  !org.personal && ((ROLE_LABELS as Record<string, string>)[org.rol] ?? org.rol),
                  org.tiene_tecnologias ? "con tecnologías elegidas" : "sin tecnologías elegidas",
                  org.tiene_cpv ? "con CPV" : "sin CPV",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </li>
          ))}
        </ul>
      )}
      <div className={cn(REJILLA_DATOS, "grid-cols-2")}>
        <Fact label="Reglas que le avisan" variant="cifra" value={formatNumber(ficha.reglas_activas)} />
        <Fact label="Reglas en pausa" variant="cifra" value={formatNumber(ficha.reglas_en_pausa)} />
        <Fact
          className="col-span-2"
          label="Oportunidades de sus organizaciones"
          value={oportunidades.length > 0 ? oportunidades.join(", ") : "Ninguna"}
        />
      </div>
    </section>
  );
}

function Recibido({ persona }: { persona: Ficha }) {
  const { ficha } = persona;
  return (
    <section aria-labelledby="ficha-recibido" className="space-y-3">
      <SectionTitle as="h3" id="ficha-recibido">
        Qué ha recibido
      </SectionTitle>
      <div className={cn(REJILLA_DATOS, "grid-cols-2")}>
        <Fact
          label="Último aviso en la campana"
          value={ficha.ultimo_aviso_en_campana ? formatDateTime(ficha.ultimo_aviso_en_campana) : "No consta ninguno"}
        />
        <Fact
          label="Avisos pendientes de salir por correo"
          variant="cifra"
          tono={ficha.avisos_pendientes > 0 ? "warning" : undefined}
          value={formatNumber(ficha.avisos_pendientes)}
        />
      </div>
      <Lista
        titulo="Alertas por correo: últimos 14 días y lo que siga sin salir"
        vacio="No consta ninguna."
        filas={ficha.resumenes.map((resumen) => [
          formatDate(resumen.dia),
          `${FRECUENCIA[resumen.frecuencia] ?? resumen.frecuencia}: ${formatNumber(resumen.expedientes)} ${
            resumen.expedientes === 1 ? "expediente" : "expedientes"
          }${resumen.pendientes > 0 ? `, ${formatNumber(resumen.pendientes)} sin salir` : ""}`,
        ])}
      />
      <Lista
        titulo="Últimos correos de actividad"
        vacio="No consta ninguno."
        filas={ficha.ultimos_correos.map((envio) => [formatDateTime(envio.cuando), envio.texto])}
      />
      <p className="text-tf-meta text-muted-foreground max-w-prose">
        Que un correo saliera no dice que llegara. Los de contraseña, invitación y acceso no quedan registrados por
        persona y no salen aquí.
      </p>
    </section>
  );
}

/** Fecha a la izquierda y qué fue a la derecha, o la frase de vacío. */
function Lista({ titulo, vacio, filas }: { titulo: string; vacio: string; filas: [string, string][] }) {
  return (
    <div>
      <h4 className="text-tf-meta mb-1 font-medium">{titulo}</h4>
      {filas.length === 0 ? (
        <p className="text-tf-meta text-muted-foreground">{vacio}</p>
      ) : (
        <ul className="space-y-1">
          {filas.map(([cuando, que], i) => (
            <li key={i} className="text-tf-meta flex gap-3">
              <span className="tf-tnum text-muted-foreground w-36 flex-none">{cuando}</span>
              <span className="min-w-0">{que}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
