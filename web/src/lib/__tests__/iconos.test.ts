/**
 * Un mismo icono = un mismo concepto. Que cada espacio lleve el suyo y no se
 * repitan lo comprueba `console-spaces.test.ts`.
 */
import { it, expect } from "vitest";
import { MessageSquareText } from "lucide-react";
import { ICONO_CONCEPTO, ICONO_ENTIDAD, ICONO_ESPACIO } from "@/lib/iconos";
import { CONSOLE_SPACES } from "@/lib/console-spaces";

it("ICONO_ESPACIO tiene exactamente los espacios de la consola", () => {
  expect(Object.keys(ICONO_ESPACIO).sort()).toEqual(CONSOLE_SPACES.map((espacio) => espacio.key).sort());
});

it("los espacios que son una entidad usan el icono de esa entidad", () => {
  expect(ICONO_ESPACIO.oportunidades).toBe(ICONO_ENTIDAD.oportunidad);
  expect(ICONO_ESPACIO.cuentas).toBe(ICONO_ENTIDAD.cuenta);
});

it("cuenta, empresa y órgano no comparten glifo", () => {
  const { cuenta, empresa, organo } = ICONO_ENTIDAD;
  expect(new Set([cuenta, empresa, organo]).size).toBe(3);
});

it("la IA se nombra con un glifo de texto, no con destellos", () => {
  expect(ICONO_CONCEPTO.ia).toBe(MessageSquareText);
});
