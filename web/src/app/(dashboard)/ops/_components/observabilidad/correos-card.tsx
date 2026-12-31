"use client";

/**
 * Si los correos salen: los que esperan, los de cada día y los que fallaron.
 *
 * Quien no recibe un correo no lo sabe, así que tiene que verse aquí. Solo
 * recuentos, sin direcciones. «Sin dato» es que no se midió: nunca un cero.
 */

import {
  Panel,
  PanelEmpty,
  PanelError,
  PanelTitle,
  ROTULO_DATO,
  StatCell,
  StatStrip,
} from "@/components/console/panel";
import { TablaDensa } from "@/components/console/tabla-densa";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatDateTime, formatDiaSemana, formatNumber } from "@/lib/utils";
import { useCorreos, type ColaDeCorreo, type CorreosResumen } from "../../_hooks/use-correos";

/** Qué correo era; uno nuevo se enseña con su identificador. */
const TIPO: Record<string, string> = {
  resumen: "Resumen de alertas",
  aviso: "Aviso",
  empresas_vigiladas: "Empresas vigiladas",
  informe_semanal: "Informe semanal",
  informe_mensual: "Informe mensual",
  verificacion: "Verificación del correo",
  contrasena: "Contraseña", // pragma: allowlist secret -- rótulo de la pantalla
  invitacion: "Invitación a una organización",
  acceso: "Solicitud de acceso",
  operacion: "Aviso para el administrador",
  otro: "Otro",
};

const MOTIVO: Record<string, string> = {
  not_configured: "El envío no está configurado",
  invalid: "Le faltaba el destinatario o el texto",
  smtp: "El proveedor de correo lo rechazó",
  recipient_rejected: "La dirección no existe",
  network: "No se pudo conectar con el proveedor de correo",
  provider: "El proveedor respondió con un error",
};

const CELDA = "px-3 py-2";
const CIFRA = cn(CELDA, "tf-tnum text-right");

const nombreDelDia = (dia: string) => formatDiaSemana(new Date(`${dia}T00:00:00`));
const recuento = (n: number, uno: string, varios: string) => `${formatNumber(n)} ${n === 1 ? uno : varios}`;

function Cola({ rotulo, cola }: { rotulo: string; cola: ColaDeCorreo }) {
  const detalle = [
    cola.atrasados > 0 && `${formatNumber(cola.atrasados)} fuera de plazo`,
    !!cola.usuarios && `De ${recuento(cola.usuarios, "persona", "personas")}`,
    // Hay avisos que no son de ninguna organización.
    !!cola.organizaciones && `De ${recuento(cola.organizaciones, "organización", "organizaciones")}`,
    cola.desde && `desde el ${formatDateTime(cola.desde)}`,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <StatCell
      label={rotulo}
      value={formatNumber(cola.pendientes)}
      tono={cola.atrasados > 0 ? "warning" : undefined}
      hint={cola.pendientes === 0 ? "Nada en espera" : detalle.charAt(0).toUpperCase() + detalle.slice(1)}
    />
  );
}

function Cifra({ valor }: { valor: number | null | undefined }) {
  return (
    <td className={CIFRA}>
      {valor == null ? <span className="text-muted-foreground">sin dato</span> : formatNumber(valor)}
    </td>
  );
}

function PorDia({ resumen }: { resumen: CorreosResumen }) {
  const cifras = [
    "Resúmenes",
    "Avisos",
    "Aceptados, todos",
    ...(resumen.proveedor_informa ? ["Rebotes", "Quejas"] : []),
  ];
  return (
    <div>
      <TablaDensa
        rotulo="Correos enviados por día"
        columnas={["Día", ...cifras]}
        derecha={cifras}
        className="min-w-[480px] [&_:is(td,th):first-child]:pl-0"
      >
        {resumen.dias.toReversed().map((dia, i) => (
          <tr key={dia.dia} className="border-divider border-b last:border-0">
            <th scope="row" className={cn(CELDA, "font-medium whitespace-nowrap")}>
              {i === 0 ? "Hoy, de momento" : nombreDelDia(dia.dia)}
            </th>
            <Cifra valor={dia.resumenes} />
            <Cifra valor={dia.avisos} />
            <Cifra valor={dia.aceptados} />
            {resumen.proveedor_informa && (
              <>
                <Cifra valor={dia.rebotes} />
                <Cifra valor={dia.quejas} />
              </>
            )}
          </tr>
        ))}
      </TablaDensa>
      <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">
        «Aceptados» cuenta los correos de cualquier tipo que admitió el proveedor; no confirma que llegaran.
        {!resumen.proveedor_informa && " El proveedor no informa de rebotes ni de quejas."}
      </p>
    </div>
  );
}

function Fallos({ fallos }: { fallos: CorreosResumen["fallos"] }) {
  return (
    <div>
      <h3 className={ROTULO_DATO}>Correos que no salieron</h3>
      {fallos.length === 0 ? (
        <PanelEmpty size="linea" title="No consta ningún fallo de envío" className="mt-2" />
      ) : (
        <>
          <ul className="divide-divider mt-2 divide-y">
            {fallos.map((fallo) => (
              <li
                key={`${fallo.dia}|${fallo.tipo}|${fallo.motivo}`}
                className="text-tf-body flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2"
              >
                <span className="min-w-0 flex-1 basis-56">
                  <span className="font-medium">{TIPO[fallo.tipo] ?? fallo.tipo}</span>
                  <span className="text-muted-foreground"> · {MOTIVO[fallo.motivo] ?? fallo.motivo}</span>
                </span>
                <span className="tf-tnum text-tf-meta text-muted-foreground">
                  {recuento(fallo.n, "intento", "intentos")} · {nombreDelDia(fallo.dia)}
                </span>
              </li>
            ))}
          </ul>
          <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">
            Son intentos, no correos distintos: un resumen o un aviso que falla se vuelve a intentar más tarde y suma
            otra vez.
          </p>
        </>
      )}
    </div>
  );
}

export function CorreosCard() {
  const { data, isLoading, error, refetch } = useCorreos();

  return (
    <Panel>
      <PanelTitle as="h2" title="Correos" hint="Lo que está en espera ahora y lo enviado en los últimos siete días" />
      {error ? (
        <PanelError
          variant="inline"
          title="No se pudo cargar el estado de los correos"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : isLoading || !data ? (
        <Skeleton className="h-40 w-full" />
      ) : (
        <div className="space-y-5">
          <StatStrip columns={2}>
            <Cola rotulo="A la espera de un resumen" cola={data.resumenes_en_cola} />
            <Cola rotulo="Avisos por enviar" cola={data.avisos_en_cola} />
          </StatStrip>
          <PorDia resumen={data} />
          <Fallos fallos={data.fallos} />
        </div>
      )}
    </Panel>
  );
}
