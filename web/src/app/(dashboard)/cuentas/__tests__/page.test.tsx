/**
 * La lista de /cuentas: una cifra que no llegó es «—» y nunca un cero, un
 * `viewer` no ve las acciones que la API le negaría, y dejar de seguir se puede
 * deshacer. El contrato de los hooks está en `hooks/__tests__/use-cuentas.test.tsx`.
 */
import * as React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const estado = vi.hoisted(() => ({
  /** `undefined` mientras carga. */
  cuentas: [] as unknown[] | undefined,
  cuentasError: false,
  resumenError: false,
  puedeEscribir: true,
  dejar: vi.fn(),
  recuperar: vi.fn(),
  toast: vi.fn(),
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/toast", () => ({
  toast: Object.assign(estado.toast, { error: vi.fn(), success: vi.fn() }),
}));
vi.mock("@/components/layout/space-shell", () => ({
  useSpaceView: () => ({ view: "seguidas", setView: vi.fn() }),
  SpaceShell: ({ children, actions }: { children: React.ReactNode; actions?: React.ReactNode }) => (
    <div>
      {actions}
      {children}
    </div>
  ),
}));
vi.mock("@/hooks/use-organization", () => ({
  usePuedeEscribir: () => estado.puedeEscribir,
  useRolActivo: () => (estado.puedeEscribir ? "member" : "viewer"),
}));
vi.mock("@/hooks/use-etiquetas", () => ({ useEtiquetasDe: () => ({ data: {} }) }));
vi.mock("@/components/etiquetas/etiquetas-objeto", () => ({
  EtiquetasEditor: ({ descripcion }: { descripcion: string }) => (
    <button type="button">Etiquetas de {descripcion}</button>
  ),
}));
vi.mock("@/hooks/use-cuentas", () => ({
  useCuentas: () => ({
    data: estado.cuentas,
    isPending: estado.cuentas === undefined,
    isError: estado.cuentasError,
    refetch: vi.fn(),
  }),
  useCuentasResumen: () => ({
    data: estado.resumenError ? undefined : RESUMEN,
    isLoading: false,
    isError: estado.resumenError,
  }),
  useDejarDeSeguirCuenta: () => ({ mutate: estado.dejar, isPending: false }),
  useRecuperarCuenta: () => ({ mutate: estado.recuperar }),
  useCrearCuenta: () => ({ mutate: vi.fn(), isPending: false }),
  useEditarCuenta: () => ({ mutate: vi.fn(), isPending: false }),
  useBuscarOrganos: () => ({ q: "", candidatos: [] }),
}));

import CuentasPage from "@/app/(dashboard)/cuentas/page";

const AMBITO = { universo: "Licitaciones tecnológicas.", ventana: "Hoy." };
const ORGANOS_DE_MADRID = [
  "Área de Gobierno de Economía del Ayuntamiento de Madrid",
  "Organismo Autónomo Informática del Ayuntamiento de Madrid",
];

const MADRID = {
  id: 1,
  organization_id: 21,
  nombre: "Ayuntamiento de Madrid",
  organo_nombre: ORGANOS_DE_MADRID[0],
  organo_norm: "a",
  organos: ORGANOS_DE_MADRID.map((organo_nombre, i) => ({ id: 10 + i, organo_nombre, organo_norm: `m${i}` })),
  nota: "Renueva en marzo",
  created_at: "2026-09-20T00:00:00Z",
};

const GETAFE = {
  id: 2,
  organization_id: 21,
  nombre: "Ayuntamiento de Getafe",
  organo_nombre: "Ayuntamiento de Getafe",
  organo_norm: "c",
  organos: [{ id: 20, organo_nombre: "Ayuntamiento de Getafe", organo_norm: "c" }],
  created_at: "2026-09-20T00:00:00Z",
};

const RESUMEN = {
  filas: [
    {
      cuenta_id: 1,
      abiertas: 4,
      ultima_publicacion: "2026-09-24T10:00:00+00:00",
      vencen: 3,
      oportunidades_activas: 2,
    },
    { cuenta_id: 2, abiertas: 0, ultima_publicacion: null, vencen: 0, oportunidades_activas: 0 },
  ],
  ambito_abiertas: AMBITO,
  ambito_ultima_publicacion: AMBITO,
  ambito_vencen: AMBITO,
  ambito_oportunidades: AMBITO,
};

beforeEach(() => {
  estado.cuentas = [MADRID, GETAFE];
  estado.cuentasError = false;
  estado.resumenError = false;
  estado.puedeEscribir = true;
});

const nuevaCuenta = () => screen.getByRole("button", { name: "Nueva cuenta" });
const fila = (nombre: string) => within(screen.getByRole("link", { name: nombre }).closest("li")!);

describe("CuentasPage", () => {
  it("cada fila enlaza a su ficha y trae las cifras del resumen", () => {
    render(<CuentasPage />);

    expect(screen.getByRole("link", { name: "Ayuntamiento de Madrid" })).toHaveAttribute("href", "/cuentas/1");
    // Una cuenta de varios órganos dice cuántos; su nota va debajo.
    for (const texto of ["2 órganos", "Renueva en marzo", "4", "3", "2"]) {
      expect(fila("Ayuntamiento de Madrid").getByText(texto)).toBeInTheDocument();
    }

    const getafe = fila("Ayuntamiento de Getafe");
    // Un órgano que se llama como la cuenta no se repite.
    expect(getafe.queryByText("Ayuntamiento de Getafe", { selector: "span" })).toBeNull();
    expect(getafe.getByText("Sin publicaciones")).toBeInTheDocument();

    // El universo y la ventana de cada cifra, a un clic (ADR-014).
    expect(screen.getByText("Qué cuentan estas cifras")).toBeInTheDocument();
  });

  it("si el resumen falla, las cifras dicen «—» y no cero", () => {
    estado.resumenError = true;

    render(<CuentasPage />);

    const getafe = fila("Ayuntamiento de Getafe");
    expect(getafe.getAllByText("—")).toHaveLength(4);
    expect(getafe.queryByText("Sin publicaciones")).toBeNull();
    expect(screen.queryByText("Qué cuentan estas cifras")).toBeNull();
  });

  it("un viewer no ve crear, editar ni dejar de seguir, y sabe por qué", async () => {
    estado.puedeEscribir = false;

    render(<CuentasPage />);

    // Editar y dejar de seguir viven en el menú de cada ficha, que llega aparte:
    // se le da tiempo a cargar para que su ausencia signifique algo.
    await act(async () => void (await import("../_components/cuenta-menu")));
    expect(
      screen.queryByRole("button", { name: /Nueva cuenta|Acciones de|Editar|Dejar de seguir|Etiquetas de/ }),
    ).toBeNull();
    expect(screen.getByText(/Tu rol en esta organización es de solo lectura/)).toBeInTheDocument();
  });

  it("sin cuentas explica qué hace una y ofrece crear la primera", () => {
    estado.cuentas = [];

    render(<CuentasPage />);

    expect(screen.getByText("Tu equipo todavía no sigue ninguna cuenta")).toBeInTheDocument();
    // Uno solo: el del vacío, sin repetirlo en la cabecera.
    fireEvent.click(nuevaCuenta());
    expect(screen.getByRole("dialog", { name: "Nueva cuenta" })).toBeInTheDocument();
  });

  it("cargando, con un fallo o con cuentas, «Nueva cuenta» está una vez, en la cabecera", () => {
    estado.cuentas = undefined;
    const { rerender } = render(<CuentasPage />);
    expect(screen.queryByText("Tu equipo todavía no sigue ninguna cuenta")).toBeNull();
    expect(nuevaCuenta()).toBeInTheDocument();

    estado.cuentas = [];
    estado.cuentasError = true;
    rerender(<CuentasPage />);
    expect(screen.getByText("No se pudieron cargar las cuentas")).toBeInTheDocument();
    expect(nuevaCuenta()).toBeInTheDocument();

    estado.cuentas = [MADRID];
    estado.cuentasError = false;
    rerender(<CuentasPage />);
    expect(nuevaCuenta()).toBeInTheDocument();
  });

  it.each([
    ["con el diálogo ya cerrado", false],
    ["antes de que se cierre", true],
  ])("al crear la primera cuenta, si la lista llega %s, el foco pasa a la cabecera", async (_caso, antes) => {
    estado.cuentas = [];
    const { rerender } = render(<CuentasPage />);
    nuevaCuenta().focus();
    fireEvent.click(nuevaCuenta());
    const llega = () => {
      estado.cuentas = [MADRID];
      rerender(<CuentasPage />);
    };
    const enfocado = () => waitFor(() => expect(nuevaCuenta()).toHaveFocus());

    if (antes) llega();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await enfocado();
    if (!antes) llega();
    await enfocado();
  });

  it("si nadie abrió el alta, el botón de la cabecera no se queda con el foco", () => {
    estado.cuentas = [];
    const { rerender } = render(<CuentasPage />);

    estado.cuentasError = true;
    rerender(<CuentasPage />);
    expect(document.body).toHaveFocus();

    estado.cuentasError = false;
    estado.cuentas = [MADRID];
    rerender(<CuentasPage />);
    expect(document.body).toHaveFocus();
  });

  it("dejar de seguir avisa con deshacer, que rehace la cuenta con sus órganos", async () => {
    render(<CuentasPage />);

    fireEvent.keyDown(await screen.findByRole("button", { name: "Acciones de Ayuntamiento de Madrid" }), {
      key: "Enter",
    });
    expect(await screen.findByRole("menuitem", { name: "Editar" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("menuitem", { name: "Dejar de seguir" }));

    expect(estado.dejar).toHaveBeenCalledExactlyOnceWith({ id: 1 }, expect.anything());
    (estado.dejar.mock.calls[0][1] as { onSuccess: () => void }).onSuccess();

    expect(estado.toast).toHaveBeenCalledTimes(1);
    const [titulo, aviso] = estado.toast.mock.calls[0] as [string, { action: { label: string; onClick: () => void } }];
    expect(titulo).toBe("Dejaste de seguir «Ayuntamiento de Madrid»");
    expect(aviso.action.label).toBe("Deshacer");

    aviso.action.onClick();
    expect(estado.recuperar).toHaveBeenCalledWith({
      nombre: "Ayuntamiento de Madrid",
      organos: ORGANOS_DE_MADRID,
      nota: "Renueva en marzo",
      etiquetaIds: [],
    });
  });
});
