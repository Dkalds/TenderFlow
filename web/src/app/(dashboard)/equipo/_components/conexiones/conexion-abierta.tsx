"use client";

import * as React from "react";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Button } from "@/components/ui/button";
import { useOrganizationMembers } from "@/hooks/use-organization";
import {
  useDeleteWebhook,
  usePingWebhook,
  useRedeliverWebhook,
  useRotateWebhookSecret,
  useUpdateWebhook,
  useWebhookDeliveries,
  type WebhookOut,
} from "@/hooks/use-webhooks";
import { cn, formatNumber } from "@/lib/utils";
import {
  deQueAvisa,
  dondeLlega,
  estadoDe,
  nombreConexion,
  porQueFalla,
  porReenviar,
  seguidasSinLlegar,
} from "../../_lib/conexiones";
import { nombreCompleto } from "../../_lib/personas";
import { ENLACE } from "../personas/ficha-persona";
import { AvisosRecientes } from "./avisos-recientes";
import { Confirmar } from "./confirmar";
import { FormularioConexion } from "./formulario-conexion";

const TITULO = "font-display text-tf-title font-semibold";
const NOTA = "mt-4 rounded-md px-3.5 py-3 text-pretty";
const ACCION = "diana-tactil cursor-pointer";
type Modo = "editar" | "clave" | "quitar";

/** Una conexión: qué ha llegado, por qué no llega, y probarla, pausarla, cambiarla o quitarla. */
export function ConexionAbierta({
  organizationId,
  conexion,
  estrenada,
  probando,
  onActuar,
  onProbando,
  onClave,
}: {
  organizationId: number;
  conexion: WebhookOut;
  /** Se acaba de conectar y su prueba llegó. */
  estrenada: boolean;
  probando: boolean;
  /** Se ha tocado: sigue siendo la abierta aunque deje de ser la que más pide. */
  onActuar: () => void;
  onProbando: (id: number | null) => void;
  /** La clave nueva la enseña la vista: no puede perderse por abrir otra conexión. */
  onClave: (secreto: string, nota: string) => void;
}) {
  const { id } = conexion;
  const nombre = nombreConexion(conexion);
  const estado = estadoDe(conexion);
  const mal = estado === "rota" || estado === "parada";
  const causa = porQueFalla(conexion);
  const entregas = useWebhookDeliveries(id, organizationId);
  const ping = usePingWebhook(organizationId);
  const cambiar = useUpdateWebhook(organizationId);
  const quitar = useDeleteWebhook(organizationId);
  const rotar = useRotateWebhookSecret(organizationId);
  const reenviar = useRedeliverWebhook(id, organizationId);
  const [modo, setModo] = React.useState<Modo | null>(null);

  // Al volver de cambiarla o de una pregunta, el foco vuelve al botón del que salió.
  const botones = React.useRef<Partial<Record<Modo, HTMLButtonElement | null>>>({});
  const anterior = React.useRef(modo);
  React.useEffect(() => {
    if (!modo && anterior.current) botones.current[anterior.current]?.focus();
    anterior.current = modo;
  }, [modo]);

  const probar = () => {
    onActuar();
    onProbando(id);
    reenviar.reset();
    // Por la promesa y no con `onSettled`: ese no salta si entretanto se abre otra conexión.
    void ping
      .mutateAsync(id)
      .catch(() => undefined)
      .finally(() => onProbando(null));
  };
  const cambiarClave = async () => {
    // También por la promesa: la clave nueva no se vuelve a ver, y la vieja ya no vale.
    const nueva = await rotar.mutateAsync(id).catch(() => null);
    if (nueva) onClave(nueva.secret, `Ponla ya en ${nombre}: la anterior ha dejado de valer.`);
    setModo(null);
  };
  const activar = (active: boolean) => {
    onActuar();
    ping.reset();
    cambiar.mutate({ id, active });
  };

  if (modo === "editar")
    return (
      <FormularioConexion
        organizationId={organizationId}
        conexion={conexion}
        onHecho={onActuar}
        onCerrar={() => setModo(null)}
      />
    );

  const seguidas = seguidasSinLlegar(entregas.data ?? []);
  const faltan = porReenviar(entregas.data ?? []);
  // Si la dirección ni siquiera se resuelve, la API no apunta la prueba: la causa de arriba sería la de antes.
  const codigo = ping.data?.status_code ?? 0;
  const causaDePrueba =
    codigo === conexion.last_status
      ? ""
      : `: ${nombre} ${porQueFalla({ last_status: codigo, formato: conexion.formato }).dice}`;
  return (
    <>
      <h3 className={cn(TITULO, "break-words")}>{nombre}</h3>
      <p className="text-muted-foreground truncate">{dondeLlega(conexion)}</p>
      <AvisosRecientes entregas={entregas} nombre={nombre} />

      {mal ? (
        <p className={cn(NOTA, "bg-sol/25")}>
          {seguidas > 1 ? `Los ${formatNumber(seguidas)} últimos no han llegado: ` : "Lo último no llegó: "}
          {nombre} {causa.dice}. {causa.remedio}
        </p>
      ) : null}
      {estado === "sinProbar" && !probando ? (
        <p className={cn(NOTA, "bg-muted")}>Todavía no ha recibido nada. Manda una prueba.</p>
      ) : null}
      {conexion.active ? null : <Autor organizationId={organizationId} conexion={conexion} />}

      <div className="mt-4 flex flex-wrap gap-2">
        {mal && causa.arreglo ? (
          <Button
            variant="outline"
            className="h-11 flex-1"
            onClick={() => {
              onActuar();
              setModo(causa.arreglo === "clave" ? "clave" : "editar");
            }}
          >
            {causa.arreglo === "clave" ? "Cambiar la clave" : "Cambiar el enlace"}
          </Button>
        ) : null}
        <Button
          variant={estado === "bien" || estado === "pausa" ? "outline" : "default"}
          className="h-11 flex-1"
          disabled={probando}
          onClick={probar}
        >
          {probando ? "Probando…" : "Probar"}
        </Button>
        {conexion.active ? (
          <Button variant="outline" className="h-11 flex-1" disabled={cambiar.isPending} onClick={() => activar(false)}>
            Pausar
          </Button>
        ) : (
          <Button
            variant={estado === "pausa" ? "default" : "outline"}
            className="h-11 flex-1"
            disabled={cambiar.isPending}
            onClick={() => activar(true)}
          >
            Reanudar
          </Button>
        )}
      </div>

      <div role="status">
        {ping.data || estrenada ? (
          <p
            className={cn(
              NOTA,
              "font-medium",
              ping.data && !ping.data.success ? "bg-sol/25" : "bg-accent text-accent-foreground",
            )}
          >
            {!ping.data
              ? "Conectada. La prueba ha llegado."
              : ping.data.success
                ? conexion.active
                  ? "La prueba ha llegado."
                  : "La prueba ha llegado. Ya puedes reanudarla."
                : `La prueba no ha llegado${causaDePrueba}.`}
          </p>
        ) : null}
        {reenviar.data ? (
          <p className={cn(NOTA, "bg-accent text-accent-foreground font-medium")}>
            En cola: {reenviar.data === 1 ? "un aviso sale" : `${formatNumber(reenviar.data)} avisos salen`} en las
            próximas horas.
          </p>
        ) : null}
      </div>
      {cambiar.error ? (
        <div className="mt-3">
          <ErrorDeAccion error={cambiar.error} accion="cambiar la conexión" />
        </div>
      ) : null}
      {estado === "bien" && faltan.length ? (
        <Button
          variant="outline"
          className="mt-2 h-11 w-full"
          disabled={reenviar.isPending}
          onClick={() => {
            onActuar();
            ping.reset();
            reenviar.mutate(faltan);
          }}
        >
          {reenviar.isPending
            ? "Reenviando…"
            : faltan.length === 1
              ? "Reenviar el que falta"
              : `Reenviar los ${formatNumber(faltan.length)} que faltan`}
        </Button>
      ) : null}

      <div className="mt-5 border-t pt-4">
        <p className="font-semibold">Le avisa cuando</p>
        <p className="text-muted-foreground text-pretty">{deQueAvisa(conexion.event_types)}</p>
        {modo ? (
          <Confirmar
            pregunta={
              modo === "clave"
                ? `¿Cambiar la clave con la que ${nombre} comprueba que el aviso es nuestro? La de ahora deja de valer al momento.`
                : `¿Quitar ${nombre}? Dejará de recibir avisos y no se puede deshacer.`
            }
            boton={modo === "clave" ? "Cambiar la clave" : "Quitar"}
            peligro={modo === "quitar"}
            ocupado={rotar.isPending || quitar.isPending}
            onCancelar={() => setModo(null)}
            onSi={() => {
              onActuar();
              if (modo === "quitar") quitar.mutate(id);
              else void cambiarClave();
            }}
          />
        ) : (
          <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2">
            {(
              [
                ["editar", "Cambiar"],
                // Slack y Teams no comprueban la firma: su clave no sirve de nada.
                ...(conexion.formato === "json" ? ([["clave", "Cambiar la clave"]] as const) : []),
                ["quitar", "Quitar"],
              ] as const
            ).map(([cual, texto]) => (
              <button
                key={cual}
                ref={(boton) => {
                  botones.current[cual] = boton;
                }}
                type="button"
                className={cn(ENLACE, ACCION, cual === "quitar" && "text-destructive")}
                onClick={() => setModo(cual)}
              >
                {texto}
              </button>
            ))}
          </div>
        )}
      </div>
    </>
  );
}

/** Al salir quien conectó un programa, su conexión se apaga: quien la reanude tiene que saber de quién era. */
function Autor({ organizationId, conexion }: { organizationId: number; conexion: WebhookOut }) {
  const miembros = useOrganizationMembers(organizationId, { errorEnLinea: true });
  const autor = miembros.data?.find(({ user_id }) => user_id === conexion.created_by);
  if (!autor || (autor.status === "active" && autor.role !== "member" && autor.role !== "viewer")) return null;
  return (
    <p className={cn(NOTA, "bg-muted")}>
      La conectó {nombreCompleto(autor)}, que ya no lleva el equipo. Reanúdala si sigue haciendo falta.
    </p>
  );
}
