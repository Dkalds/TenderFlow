/**
 * La ficha de una cuenta (`/cuentas/[id]`): cada bloque dice su universo y su
 * ventana (ADR-014), lo que no es un dato firme se rotula, el último órgano no
 * se puede quitar y un `viewer` la lee sin acciones de escritura.
 */
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";

const estado = vi.hoisted(() => ({
  id: "1",
  ficha: undefined as unknown,
  error: null as Error | null,
  puedeEscribir: true,
  abrir: vi.fn(),
  cartera: {} as { data?: { licitacion_id: string }[]; isPending: boolean },
  conPursuit: {} as { data?: Map<string, number>; isPending: boolean },
}));

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: estado.id }),
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/lib/toast", () => ({ toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }) }));
vi.mock("@/hooks/use-organization", () => ({ usePuedeEscribir: () => estado.puedeEscribir }));
vi.mock("@/hooks/use-abrir-oportunidad", () => ({
  useAbrirOportunidad: (licitacionId: string) => ({ abrir: () => estado.abrir(licitacionId), abriendo: false }),
}));
vi.mock("@/hooks/use-cartera", () => ({ useCartera: () => estado.cartera }));
vi.mock("@/hooks/use-pursuits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuits")>()),
  useLicitacionesConPursuit: () => estado.conPursuit,
}));
vi.mock("@/hooks/use-etiquetas", () => ({ useEtiquetasDe: () => ({ data: {} }) }));
vi.mock("@/components/etiquetas/etiquetas-objeto", () => ({
  EtiquetasEditor: () => <button type="button">Etiquetas</button>,
}));
// El análisis por órgano pide Mercado por su cuenta; aquí no es el sujeto, solo
// el sitio donde van los bloques.
vi.mock("@/app/(dashboard)/cuentas/[id]/_components/analisis-organo", () => ({
  AnalisisOrgano: ({ children }: { children: ReactNode }) => (
    <section aria-label="Análisis por órgano">{children}</section>
  ),
}));
vi.mock("@/hooks/use-cuentas", () => {
  const mutacion = () => ({ mutate: vi.fn(), isPending: false });
  return {
    useFichaCuenta: () => ({ data: estado.ficha, isPending: false, error: estado.error, refetch: vi.fn() }),
    useDejarDeSeguirCuenta: mutacion,
    useRecuperarCuenta: mutacion,
    useEditarCuenta: mutacion,
    useAnadirOrganos: mutacion,
    useQuitarOrgano: mutacion,
    useBuscarOrganos: () => ({ q: "", candidatos: [] }),
  };
});

import { diaISO } from "@/lib/utils";
import FichaCuentaPage from "@/app/(dashboard)/cuentas/[id]/page";

const AMBITOS = {
  publicaciones: {
    universo: "Licitaciones tecnológicas de los órganos de la cuenta.",
    ventana: "Vistas por primera vez en los últimos 90 días.",
  },
  vencimientos: {
    universo: "Contratos adjudicados de los órganos de la cuenta.",
    ventana: "Fecha de fin entre hoy y dentro de 12 meses.",
  },
  oportunidades: { universo: "Oportunidades de tu organización.", ventana: "Todas: primero las activas." },
};

const ECONOMIA = "Área de Gobierno de Economía del Ayuntamiento de Madrid";

function ficha(organos = 2) {
  return {
    cuenta: {
      id: 1,
      organization_id: 21,
      nombre: "Ayuntamiento de Madrid",
      organo_nombre: ECONOMIA,
      organo_norm: "a",
      organos: [
        { id: 10, organo_nombre: ECONOMIA, organo_norm: "a" },
        { id: 11, organo_nombre: "Organismo Autónomo Informática del Ayuntamiento de Madrid", organo_norm: "b" },
      ].slice(0, organos),
      nota: "Renueva en marzo",
      created_at: "2026-09-20T00:00:00Z",
    },
    publicaciones: {
      ambito: AMBITOS.publicaciones,
      total: 25,
      items: [
        {
          id_externo: "MAD-1",
          titulo: "Soporte SAP",
          organo: ECONOMIA,
          importe: 120000,
          importe_tipo: "sin_iva",
          fecha_publicacion: "2026-09-20",
          fecha_limite: "2026-10-10",
          abierta: true,
        },
      ],
    },
    vencimientos: {
      ambito: AMBITOS.vencimientos,
      total: 1,
      items: [
        {
          licitacion_id: "MAD-VENCE",
          titulo: "Mantenimiento ERP",
          empresa_id: 44,
          empresa: "Incumbente SA",
          importe_adjudicado: 50000,
          fecha_fin: "2026-12-24",
          fecha_fin_origen: "estimada_inicio",
        },
      ],
    },
    oportunidades: {
      ambito: AMBITOS.oportunidades,
      activas: 1,
      items: [
        {
          id: 7,
          licitacion_id: "MAD-1",
          titulo: "Soporte SAP",
          status: "qualifying",
          activa: true,
          next_action: "Llamar al jefe de servicio",
          next_action_due: "2026-09-27",
          responsable: "Ana",
        },
        { id: 8, licitacion_id: "MAD-0", titulo: "Licencias", status: "lost", activa: false, responsable: null },
      ],
    },
  };
}

beforeEach(() => {
  estado.id = "1";
  estado.ficha = ficha();
  estado.error = null;
  estado.puedeEscribir = true;
  estado.cartera = { data: [], isPending: false };
  estado.conPursuit = { data: new Map(), isPending: false };
});

describe("FichaCuentaPage", () => {
  it("cada bloque dice su universo y su ventana, cuántas filas se ven y qué no es firme", () => {
    render(<FichaCuentaPage />);

    expect(screen.getByRole("heading", { name: "Ayuntamiento de Madrid" })).toBeInTheDocument();
    expect(screen.getByText("Renueva en marzo")).toBeInTheDocument();
    for (const { ventana, universo } of Object.values(AMBITOS)) {
      expect(screen.getByText(`${ventana} ${universo}`)).toBeInTheDocument();
    }
    // 25 en la ventana, una en pantalla: se dice, no se deja creer que son todas.
    expect(screen.getByText("Se muestran 1 de 25 publicaciones.")).toBeInTheDocument();
    expect(screen.getByText("Abierta")).toBeInTheDocument();
    expect(screen.getByText(/sin IVA/)).toBeInTheDocument();
    expect(screen.getByText(/\(estimado\)/)).toBeInTheDocument();
  });

  it("recortadas a seis, las abiertas van delante y el resto está a un clic", () => {
    const base = ficha();
    const cerradas = Array.from({ length: 7 }, (_, indice) => ({
      ...base.publicaciones.items[0],
      id_externo: `CERRADA-${indice}`,
      titulo: `Cerrada ${indice}`,
      abierta: false,
    }));
    const abierta = { ...base.publicaciones.items[0], titulo: "La abierta", fecha_limite: null };
    estado.ficha = {
      ...base,
      publicaciones: { ...base.publicaciones, items: [...cerradas, abierta] },
    };
    render(<FichaCuentaPage />);

    expect(screen.getAllByRole("link", { name: /^(Cerrada \d|La abierta)$/ }).map((e) => e.textContent)).toEqual([
      "La abierta",
      "Cerrada 0",
      "Cerrada 1",
      "Cerrada 2",
      "Cerrada 3",
      "Cerrada 4",
    ]);
    expect(screen.getByText("Abierta")).toBeInTheDocument();
    expect(screen.getByText("Se muestran 6 de 25 publicaciones.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Ver 2 más" }));
    expect(screen.getByRole("link", { name: "Cerrada 6" })).toBeInTheDocument();
    expect(screen.getByText("Se muestran 8 de 25 publicaciones.")).toBeInTheDocument();
  });

  it("enlaza el expediente, el adjudicatario y la oportunidad a sus fichas", () => {
    render(<FichaCuentaPage />);

    const destino = (name: string) => screen.getByRole("link", { name }).getAttribute("href");
    expect(destino("Mantenimiento ERP")).toBe("/detalle?lic=MAD-VENCE");
    expect(destino("Lo tiene Incumbente SA")).toBe("/competencia/empresa/44");
    const oportunidades = screen.getAllByRole("link", { name: /Soporte SAP|Licencias/ });
    expect(oportunidades.map((enlace) => enlace.getAttribute("href"))).toEqual(
      expect.arrayContaining(["/oportunidades/7", "/oportunidades/8"]),
    );
    expect(screen.getByText(/Próxima acción: Llamar al jefe de servicio/)).toBeInTheDocument();
  });

  it("los órganos se pueden quitar mientras quede más de uno", () => {
    render(<FichaCuentaPage />);
    expect(screen.getAllByRole("button", { name: /Quitar .* de la cuenta/ })).toHaveLength(2);
    cleanup();

    estado.ficha = ficha(1);
    render(<FichaCuentaPage />);
    expect(screen.queryByRole("button", { name: /Quitar .* de la cuenta/ })).toBeNull();
    expect(screen.getByText("Órgano de contratación")).toBeInTheDocument();
  });

  it("un viewer la lee entera pero no ve ninguna acción de escritura", () => {
    estado.puedeEscribir = false;

    render(<FichaCuentaPage />);

    const cabecera = within(screen.getByRole("banner"));
    expect(cabecera.queryByRole("button", { name: /Editar|Dejar de seguir/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Añadir|Quitar|Crear oportunidad|^Etiquetas$/ })).toBeNull();
    expect(screen.getByText("Mantenimiento ERP")).toBeInTheDocument();
  });

  it("dice cuántas hay abiertas hoy y enlaza a las de cada órgano", () => {
    const base = ficha();
    const ventana = "Plazo de ofertas abierto hoy y expediente no cerrado.";
    const publicaciones = { ...base.publicaciones, abiertas: 16, ambito_abiertas: { universo: "", ventana } };
    estado.ficha = { ...base, publicaciones };
    render(<FichaCuentaPage />);

    expect(screen.getByText("16 abiertas hoy")).toBeInTheDocument();
    expect(screen.getByText(new RegExp(ventana))).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /^Ver las abiertas de/ })).toHaveLength(2);
    expect(screen.getByRole("link", { name: `Ver las abiertas de ${ECONOMIA}` })).toHaveAttribute(
      "href",
      `/detalle?solo_abiertas=true&cierre_desde=${diaISO()}&q=${encodeURIComponent(ECONOMIA)}`,
    );
  });

  it("sin el recuento de la API no dice cuántas hay abiertas", () => {
    render(<FichaCuentaPage />);
    expect(screen.queryByText(/abiertas? hoy/)).toBeNull();
  });

  it("crea la oportunidad de un contrato que vence", () => {
    render(<FichaCuentaPage />);
    fireEvent.click(screen.getByRole("button", { name: "Crear oportunidad para la renovación de Mantenimiento ERP" }));
    expect(estado.abrir).toHaveBeenCalledWith("MAD-VENCE");
  });

  it("lo que ya es del equipo se marca en vez de anticiparse, y la cartera manda", () => {
    const anticipar = () => screen.queryByRole("button", { name: /Crear oportunidad/ });
    estado.conPursuit = { data: new Map([["MAD-VENCE", 7]]), isPending: false };
    render(<FichaCuentaPage />);
    expect(screen.getByRole("link", { name: "Ver oportunidad" })).toHaveAttribute("href", "/oportunidades/7");
    expect(anticipar()).toBeNull();
    cleanup();

    estado.cartera = { data: [{ licitacion_id: "MAD-VENCE" }], isPending: false };
    render(<FichaCuentaPage />);
    expect(screen.getByText("En tu cartera")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Ver oportunidad" })).toBeNull();
    expect(anticipar()).toBeNull();
  });

  it("no ofrece anticipar mientras no sabe si el contrato ya es del equipo", () => {
    estado.cartera = { isPending: true };
    render(<FichaCuentaPage />);
    expect(screen.queryByRole("button", { name: /Crear oportunidad/ })).toBeNull();
  });

  it("la pestaña lleva el nombre de la cuenta", () => {
    render(<FichaCuentaPage />);
    expect(document.title).toBe("Ayuntamiento de Madrid | Outvey");
  });

  it("un enlace que no es de ninguna cuenta lo dice sin pedir nada", () => {
    estado.id = "no-es-un-id";

    render(<FichaCuentaPage />);

    expect(screen.getByText("Esa cuenta no existe")).toBeInTheDocument();
  });

  it("si la ficha no llega, lo dice con el motivo", () => {
    estado.ficha = undefined;
    estado.error = new Error("Esa cuenta no existe en tu organización.");

    render(<FichaCuentaPage />);

    expect(screen.getByText("No se pudo abrir esta cuenta")).toBeInTheDocument();
    expect(screen.getByText("Esa cuenta no existe en tu organización.")).toBeInTheDocument();
  });
});
