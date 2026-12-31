import type { Contestacion } from "@/test/respuesta-api";

const RUTA = "/api/v1/me/profile";

/** La API del perfil: el PUT contesta solo que sí, y es el GET siguiente el que trae lo guardado. */
export function perfilEnServidor(inicial: object): Record<string, Contestacion | ((cuerpo: unknown) => Contestacion)> {
  let guardado = inicial;
  let versiones = 0;
  return {
    [`GET ${RUTA}`]: () => [200, guardado],
    [`PUT ${RUTA}`]: (cuerpo) => {
      versiones += 1;
      guardado = { ...(cuerpo as object), inherited: false, updated_at: `2026-10-01T10:00:0${versiones}+00:00` };
      return [200, { status: "ok" }];
    },
  };
}
