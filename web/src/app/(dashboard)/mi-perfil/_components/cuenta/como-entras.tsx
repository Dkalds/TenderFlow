"use client";

/**
 * Cómo entras: la contraseña (CU-19), el proveedor y el segundo paso (CU-25).
 *
 * El segundo paso tiene tres estados, en este orden de prioridad: los códigos de
 * recuperación recién emitidos (se ven una vez y no se pueden volver a pedir),
 * el alta a medias y, si no, lo que diga `/auth/me` (`mfa_required`).
 */

import { useState } from "react";
import { AvisoReautenticacion } from "@/components/console/aviso-reautenticacion";
import { Aviso, Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import type { MyAccount } from "@/lib/api-types";
import { useSession } from "@/lib/auth";
import { pideReautenticacion } from "@/lib/reautenticacion";
import type { Alta } from "../../_hooks/use-segundo-factor";
import { nombreDeProveedor } from "../../_lib/proveedores";
import { mensajeDelSegundoFactor } from "../../_lib/segundo-factor";
import { CambioContrasena } from "./cambio-contrasena";
import { Fila, LISTA_FILAS } from "./fila";
import { PrimeraContrasena } from "./primera-contrasena";
import { SegundoFactorAlta } from "./segundo-factor-alta";
import { SegundoFactorCodigos } from "./segundo-factor-codigos";
import { SegundoFactorQuitar } from "./segundo-factor-quitar";
import { SegundoFactorRegenerar } from "./segundo-factor-regenerar";

/** Adonde baja el botón de la frase de arriba. */
export const ANCLA_SEGUNDO_PASO = "segundo-paso";

function ErrorAlEmpezar({ error }: { error: unknown }) {
  if (pideReautenticacion(error)) return <AvisoReautenticacion accion="activar el segundo paso" />;
  return (
    <Aviso tone="danger">
      {error instanceof ApiError && error.status === 409
        ? "El segundo paso ya está activo en tu cuenta."
        : mensajeDelSegundoFactor(error)}
    </Aviso>
  );
}

export function ComoEntras({
  cuenta,
  alta,
}: {
  /** Sin ella (`/me/account` falló), lo de casi todos: con contraseña. La API lo aclara al enviar. */
  cuenta: MyAccount | undefined;
  alta: Alta;
}) {
  const activo = useSession().user?.mfa_required === true;
  const [abierto, setAbierto] = useState<"contrasena" | "codigos" | "quitar" | null>(null);
  const [emitidos, setEmitidos] = useState<{ codigos: string[]; regenerados: boolean } | null>(null);
  const alternar = (que: typeof abierto) => setAbierto(abierto === que ? null : que);
  const conContrasena = cuenta?.has_password !== false;

  return (
    <Panel>
      <PanelTitle as="h2" title="Cómo entras" />
      <ul className={LISTA_FILAS}>
        <Fila
          titulo="Contraseña"
          detalle={conContrasena ? "Con tu correo" : "Sin contraseña"}
          accion={
            <Button
              size="sm"
              variant="outline"
              aria-expanded={abierto === "contrasena"}
              aria-label={conContrasena ? "Cambiar la contraseña" : "Crear una contraseña"}
              onClick={() => alternar("contrasena")}
            >
              {conContrasena ? "Cambiar" : "Crear"}
            </Button>
          }
        >
          {abierto === "contrasena" &&
            (cuenta && !conContrasena ? (
              <PrimeraContrasena cuenta={cuenta} />
            ) : (
              <CambioContrasena onCambiada={() => setAbierto(null)} />
            ))}
        </Fila>
        {cuenta?.oauth_provider && <Fila titulo={nombreDeProveedor(cuenta.oauth_provider)} detalle="Conectado" />}
        <Fila
          id={ANCLA_SEGUNDO_PASO}
          titulo="Segundo paso"
          detalle={activo ? "Activado, con tu app de códigos" : "Sin activar"}
          espera={!activo}
          accion={
            activo ? (
              <>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-expanded={abierto === "codigos"}
                  onClick={() => alternar("codigos")}
                >
                  Códigos nuevos
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  aria-expanded={abierto === "quitar"}
                  aria-label="Quitar el segundo paso"
                  onClick={() => alternar("quitar")}
                >
                  Quitar
                </Button>
              </>
            ) : (
              !alta.uri && (
                <Button size="sm" disabled={alta.pendiente} onClick={alta.empezar}>
                  Activar
                </Button>
              )
            )
          }
        >
          {emitidos ? (
            <SegundoFactorCodigos {...emitidos} onGuardados={() => setEmitidos(null)} />
          ) : alta.uri && !activo ? (
            <SegundoFactorAlta
              uri={alta.uri}
              onConfirmada={(codigos) => {
                setEmitidos({ codigos, regenerados: false });
                alta.cerrar();
              }}
              onCancelar={alta.cerrar}
            />
          ) : activo && abierto === "codigos" ? (
            <SegundoFactorRegenerar
              onRegenerados={(codigos) => {
                setEmitidos({ codigos, regenerados: true });
                setAbierto(null);
              }}
            />
          ) : activo && abierto === "quitar" ? (
            <SegundoFactorQuitar onQuitado={() => setAbierto(null)} />
          ) : (
            alta.error != null && <ErrorAlEmpezar error={alta.error} />
          )}
        </Fila>
      </ul>
    </Panel>
  );
}
