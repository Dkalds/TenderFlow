/**
 * La ficha entera contra una API doblada: los hooks, la caché, la URL y los
 * diálogos son los de verdad. Quien lo use dobla `next/navigation` con el id 9 y,
 * si mira los avisos, `@/lib/toast`.
 */
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { fireEvent, render, screen } from "@testing-library/react";
import type { PuntuacionGoNoGo } from "@/hooks/use-pursuit-go-no-go";
import type { PursuitTask } from "@/hooks/use-pursuit-tasks";
import type { Pursuit } from "@/hooks/use-pursuits";
import { SessionProvider } from "@/lib/auth";
import { useOrganizationStore } from "@/lib/organization-store";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { respuesta, servir } from "@/test/respuesta-api";
import { oportunidad } from "../../__tests__/oportunidad";
import { FichaOportunidad } from "../_components/ficha-view";

/** El primer import dinámico transforma el módulo: con la máquina cargada pasa de los 5 s por defecto. */
export const DESCARGA = { timeout: 15_000 };
export const TEST_LENTO = { timeout: 40_000 };

export const FICHA = "/api/v1/pursuits/9";
export const LICITACION = "/api/v1/licitaciones/2026%2F0410";

export const tarea = (cambios: Partial<PursuitTask> = {}) =>
  ({
    id: 31,
    titulo: "Pedir el DEUC",
    estado: "pendiente",
    vence: null,
    responsable_name: null,
    dependencias: [],
    ...cambios,
  }) as PursuitTask;

const CRITERIOS = [
  ["encaje", "Encaje estratégico"],
  ["capacidad", "Capacidad de ejecución"],
  ["competencia", "Posición frente a la competencia"],
  ["rentabilidad", "Rentabilidad esperada"],
  ["riesgo", "Riesgo (5 = riesgo bajo)"],
] as const;

/** Los criterios puntuados que se digan; el total y lo que sale los pone la API. */
export function matriz(
  puntuados: Partial<Record<(typeof CRITERIOS)[number][0], [number, string | null]>> = {},
  cambios: Partial<PuntuacionGoNoGo> = {},
): PuntuacionGoNoGo {
  const n = Object.keys(puntuados).length;
  return {
    pursuit_id: 9,
    organization_id: 7,
    criterios: CRITERIOS.map(([criterio, etiqueta]) => {
      const [puntuacion = null, motivo = null] = puntuados[criterio] ?? [];
      return { criterio, etiqueta, invertido: criterio === "riesgo", puntuacion, motivo, author_name: null };
    }),
    total: n === 0 ? 0 : 3.33,
    umbral: 3,
    recomendacion: n === 0 ? "sin_datos" : "go",
    criterios_puntuados: n,
    completa: n === CRITERIOS.length,
    decision: "pending",
    discrepa: false,
    ...cambios,
  };
}

/** Un contraste leído: 7 de 9, uno que no y otro por comprobar. */
export const CONTRASTE = {
  ficha_estado: "extracted",
  requisitos_extraidos: 9,
  cumple: 7,
  no_cumple: 1,
  desconocido_extraidos: 1,
  familias: [],
};

export const KIT = {
  estado_ficha: "extracted",
  sin_extraccion: false,
  items: [
    { clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a", listo: true },
    { clave: "1:memoria", nombre: "Memoria técnica", sobre: "sobre_b", listo: false },
  ],
};

export const CONTROL = {
  revision: 3,
  huella: "a".repeat(64),
  bloqueos: [],
  avisos: [],
  revisar: false,
  adjuntos: [],
  historial: [],
};

type Contesta = unknown | ((init?: RequestInit) => unknown);

export function montarFicha({
  pursuit = {},
  url = "",
  rol = "owner",
  api = {},
}: {
  pursuit?: Partial<Pursuit>;
  /** La query de la página: `?tab=precio`. */
  url?: string;
  rol?: "owner" | "viewer";
  /** Lo que contesta cada «MÉTODO ruta», sin la query. Se puede cambiar después de montar. */
  api?: Record<string, Contesta>;
} = {}) {
  useOrganizationStore.setState({ activeOrganizationId: 7 });
  const servidor = { pursuit: oportunidad(pursuit), api };
  const base: Record<string, Contesta> = {
    [`GET ${FICHA}`]: () => servidor.pursuit,
    [`PATCH ${FICHA}`]: (init?: RequestInit) => {
      const cambios = JSON.parse(String(init?.body)) as Partial<Pursuit>;
      servidor.pursuit = { ...servidor.pursuit, ...cambios, version: servidor.pursuit.version + 1 };
      return servidor.pursuit;
    },
    [`GET ${FICHA}/tasks`]: [],
    [`GET ${FICHA}/go-no-go`]: matriz(),
    [`GET ${FICHA}/checklist`]: CONTRASTE,
    [`GET ${FICHA}/kit`]: KIT,
    [`GET ${FICHA}/kit/control`]: CONTROL,
    [`GET ${FICHA}/comments`]: { items: [] },
    [`GET ${LICITACION}`]: { id_externo: "2026/0410", lotes: [], duracion_valor: 24, duracion_unidad: "MON" },
    "GET /api/v1/organizations/7/members": [{ user_id: 5, display_name: "Ana Gómez", email: "ana@ejemplo.es" }],
    "GET /api/v1/etiquetas": { items: [] },
    "GET /api/v1/auth/me": { user_id: 5, is_admin: false },
  };
  const fetchMock = servir(
    (ruta, metodo, init) => {
      const clave = `${metodo} ${ruta.split("?")[0]}`;
      const dicha = clave in servidor.api ? servidor.api[clave] : base[clave];
      if (dicha === undefined) return respuesta(404, { detail: "no esperada" });
      return typeof dicha === "function" ? (dicha as (init?: RequestInit) => unknown)(init) : dicha;
    },
    [{ id: 7, is_personal: false, name: "Equipo", role: rol, created_at: "2026-09-01T10:00Z" }],
  );
  const cliente = crearQueryClientDePrueba();
  const Proveedores = conProveedores(cliente);
  const Direccion = withNuqsTestingAdapter({ searchParams: url, hasMemory: true });
  const vista = render(<FichaOportunidad />, {
    wrapper: ({ children }) => (
      <Direccion>
        <Proveedores>
          <SessionProvider>{children}</SessionProvider>
        </Proveedores>
      </Direccion>
    ),
  });
  return { ...vista, fetchMock, cliente, servidor };
}

/** Con el foco, como un clic de verdad: es a donde vuelve al cerrar lo que abra. */
export async function pulsar(name: string | RegExp) {
  const boton = await screen.findByRole("button", { name }, DESCARGA);
  boton.focus();
  fireEvent.click(boton);
}
