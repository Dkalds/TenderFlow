"use client";

/**
 * Seguridad — todo lo que abre tu cuenta: la contraseña (CU-19), la verificación
 * en dos pasos (CU-25), las sesiones y las aplicaciones conectadas.
 *
 * El login ya pedía el código a quien lo tenía activo (`/auth/totp/verify`),
 * pero no había pantalla para activarlo: los endpoints de alta, confirmación y
 * baja existían sin consumidor, y la página pública de seguridad afirmaba que
 * la cuenta podía activarlo. Esta vista es ese consumidor.
 *
 * Tres estados, en este orden de prioridad: los códigos de recuperación recién
 * emitidos (se ven una vez y no se pueden volver a pedir), el alta a medias y,
 * si no, lo que diga `/auth/me` (`mfa_required`).
 */

import * as React from "react";
import { Aviso, Panel, PanelTitle } from "@/components/console/panel";
import { AvisoReautenticacion } from "@/components/console/aviso-reautenticacion";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api-client";
import { useMiCuenta } from "@/hooks/use-ajustes";
import { useSession } from "@/lib/auth";
import { pideReautenticacion } from "@/lib/reautenticacion";
import { useIniciarAlta } from "../_hooks/use-segundo-factor";
import { mensajeDelSegundoFactor } from "../_lib/segundo-factor";
import { AplicacionesCard } from "./aplicaciones-card";
import { CambioContrasena } from "./cambio-contrasena";
import { PrimeraContrasena } from "./primera-contrasena";
import { SegundoFactorAlta } from "./segundo-factor-alta";
import { SegundoFactorCodigos } from "./segundo-factor-codigos";
import { SegundoFactorQuitar } from "./segundo-factor-quitar";
import { SegundoFactorRegenerar } from "./segundo-factor-regenerar";
import { SesionesCard } from "./sesiones-card";

const TITULO = "Verificación en dos pasos";

function SinSegundoFactor({ onAlta }: { onAlta: (uri: string) => void }) {
  const { refresh } = useSession();
  const iniciar = useIniciarAlta();
  const error = iniciar.error;

  return (
    <Panel>
      <PanelTitle title={TITULO} />
      <p className="mb-3 text-tf-meta text-muted-foreground">
        Tu cuenta no tiene la verificación en dos pasos. Con ella, entrar pide además un código de seis cifras de una
        app de autenticación del móvil, y una contraseña filtrada ya no basta para abrir tu cuenta.
      </p>
      <Button
        size="sm"
        disabled={iniciar.isPending}
        onClick={() =>
          iniciar.mutate(undefined, {
            onSuccess: (alta) => onAlta(alta.otpauth_uri),
            // 409: otra pestaña la activó mientras tanto; la sesión lo sabrá.
            onError: (fallo) => {
              if (fallo instanceof ApiError && fallo.status === 409) void refresh();
            },
          })
        }
      >
        Activar
      </Button>
      {error &&
        (pideReautenticacion(error) ? (
          <AvisoReautenticacion accion="activar la verificación en dos pasos" />
        ) : (
          <Aviso tone="danger" className="mt-2">
            {error instanceof ApiError && error.status === 409
              ? "La verificación en dos pasos ya está activa en tu cuenta."
              : mensajeDelSegundoFactor(error)}
          </Aviso>
        ))}
    </Panel>
  );
}

/** Cambiarla, o crearla si la cuenta solo entra con Google o Microsoft. */
function Contrasena() {
  const { data: cuenta, isPending } = useMiCuenta();
  if (isPending) return <Skeleton className="h-40 w-full rounded-xl" />;
  // Si `/me/account` falla, el formulario de siempre: es el caso de casi todos,
  // y a quien no tenga contraseña la API se lo dice al enviarlo.
  return cuenta?.has_password === false ? <PrimeraContrasena cuenta={cuenta} /> : <CambioContrasena />;
}

export default function SeguridadView({ ancla }: { ancla?: string }) {
  const { user, isLoading } = useSession();
  const [uri, setUri] = React.useState<string | null>(null);
  const [codigos, setCodigos] = React.useState<string[] | null>(null);
  const [regenerados, setRegenerados] = React.useState(false);
  const activa = user?.mfa_required === true;

  React.useEffect(() => {
    if (ancla && !isLoading) document.getElementById(ancla)?.scrollIntoView?.({ block: "start" });
  }, [ancla, isLoading]);

  if (isLoading) return <Skeleton className="h-40 w-full rounded-xl" />;

  return (
    <div className="space-y-4">
      {codigos && (
        <SegundoFactorCodigos codigos={codigos} regenerados={regenerados} onGuardados={() => setCodigos(null)} />
      )}

      {uri && !activa ? (
        <SegundoFactorAlta
          uri={uri}
          onConfirmada={(recuperacion) => {
            setRegenerados(false);
            setCodigos(recuperacion);
            setUri(null);
          }}
          onCancelar={() => setUri(null)}
        />
      ) : activa ? (
        <>
          <Panel>
            <PanelTitle
              title={TITULO}
              actions={
                <Badge variant="success" size="sm">
                  Activa
                </Badge>
              }
            />
            <p className="text-tf-meta text-muted-foreground">
              La verificación en dos pasos está activa: al entrar, además de la contraseña, se pide el código de tu
              app de autenticación.
            </p>
          </Panel>
          {!codigos && (
            <>
              <SegundoFactorRegenerar
                onRegenerados={(nuevos) => {
                  setRegenerados(true);
                  setCodigos(nuevos);
                }}
              />
              <SegundoFactorQuitar />
            </>
          )}
        </>
      ) : (
        <SinSegundoFactor onAlta={setUri} />
      )}

      <Contrasena />
      <SesionesCard />
      <AplicacionesCard />
    </div>
  );
}
