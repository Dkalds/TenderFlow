/**
 * Pestaña «Organización» (S2.1 y S2.2).
 *
 * Lo que se prueba es lo que el plan pide de la UI y el backend no puede
 * garantizar: que la pantalla **marque qué campos faltan** —que es lo que
 * explica por qué el go/no-go dice «desconocido»— y que un `viewer` lea sin
 * que se le ofrezca escribir.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

// Traspasar deja fuera a quien mira.
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: { user_id: 1 }, isLoading: false }) }));

import type { Organization } from "@/hooks/use-organization";
import { OrganizacionTab } from "../organizacion-tab";

const CAPACIDAD_VACIA = {
  organization_id: 7,
  updated_at: null,
  certificaciones: [],
  facturacion: [],
  referencias: [],
  perfiles_equipo: [],
  campos_incompletos: ["certificaciones", "facturacion", "referencias", "perfiles_equipo"],
};

const CAPACIDAD_PARCIAL = {
  ...CAPACIDAD_VACIA,
  updated_at: "2026-09-06T10:00:00+00:00",
  certificaciones: [{ nombre: "ISO/IEC 27001", ambito: "company", vigente_hasta: "2027-01-01" }],
  campos_incompletos: ["facturacion", "referencias", "perfiles_equipo"],
};

/** Lo que piden las dos tarjetas que valen para cualquier organización. */
function respuestaComun(url: string) {
  if (url.endsWith("/settings")) {
    return {
      ok: true,
      status: 200,
      json: async () => ({ organization_id: 7, tecnologias: ["SAP"], tecnologias_disponibles: ["ORACLE", "SAP"] }),
    };
  }
  if (url.endsWith("/report-schedule")) {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        organization_id: 7,
        tipo: "pipeline_semanal",
        activo: false,
        dia_semana: 0,
        hora_utc: 7,
        destinatarios: null,
      }),
    };
  }
  return null;
}

function stubFetch(capacidad: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const comun = respuestaComun(url);
      if (comun) return comun;
      if (url.endsWith("/capabilities")) {
        return { ok: true, status: 200, json: async () => capacidad };
      }
      if (url.endsWith("/nifs")) {
        return { ok: true, status: 200, json: async () => ({ organization_id: 7, nifs: [] }) };
      }
      throw new Error(`URL no esperada: ${url}`);
    }),
  );
}

const ORGANIZACION: Organization = {
  id: 7,
  name: "Equipo SAP",
  role: "owner",
  is_personal: false,
  created_at: "2026-09-01T00:00:00Z",
};

function renderTab(props: { canManage: boolean; isPersonal?: boolean; organizacion?: Organization }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <OrganizacionTab
        organizationId={7}
        canManage={props.canManage}
        isPersonal={props.isPersonal ?? false}
        organizacion={props.organizacion}
      />
    </QueryClientProvider>,
  );
}

const SRC = path.resolve(__dirname, "../../../../..");

/** Los fragmentos de `/equipo?tab=organizacion#…` que escribe el código de la consola. */
function panelesEnlazados(): string[] {
  const ids = readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .filter((ruta) => /\.tsx?$/.test(ruta) && !ruta.includes("__tests__"))
    .flatMap((ruta) => [
      ...readFileSync(path.join(SRC, ruta), "utf8").matchAll(/\/equipo\?tab=organizacion#([a-z-]+)/g),
    ])
    .map(([, id]) => id);
  return [...new Set(ids)];
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("OrganizacionTab", () => {
  it("marca las cuatro familias vacías para explicar los «desconocido»", async () => {
    stubFetch(CAPACIDAD_VACIA);
    renderTab({ canManage: true });

    await waitFor(() => expect(screen.getByText(/responderá «desconocido» en estas familias/i)).toBeInTheDocument());
    // Cada familia aparece dos veces: como aviso de lo que falta y como
    // título de su sección editable. Las certificaciones comparten sección con
    // la documentación administrativa (v147), que tiene su propio título.
    for (const familia of ["Facturación anual", "Referencias de contratos", "Perfiles de equipo"]) {
      expect(screen.getAllByText(familia).length).toBe(2);
    }
    expect(screen.getAllByText("Certificaciones").length).toBe(1);
    expect(screen.getByText("Certificaciones y documentación administrativa")).toBeInTheDocument();
  });

  it("deja de marcar una familia en cuanto tiene datos", async () => {
    stubFetch(CAPACIDAD_PARCIAL);
    renderTab({ canManage: true });

    await waitFor(() => expect(screen.getByDisplayValue("ISO/IEC 27001")).toBeInTheDocument());
    // Las certificaciones ya no salen como aviso de lo que falta; las otras
    // tres siguen saliendo como aviso y como título de sección.
    expect(screen.queryByText("Certificaciones")).not.toBeInTheDocument();
    expect(screen.getAllByText("Facturación anual").length).toBe(2);
  });

  it("un viewer lee el perfil y no ve el botón de guardar", async () => {
    stubFetch(CAPACIDAD_PARCIAL);
    renderTab({ canManage: false });

    await waitFor(() => expect(screen.getByDisplayValue("ISO/IEC 27001")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /guardar perfil/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Solo el propietario o un administrador pueden cambiar el perfil/i)).toBeInTheDocument();
  });

  it("con la lectura caída no afirma huecos ni NIFs que no ha leído", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        const comun = respuestaComun(url);
        if (comun) return comun;
        if (url.endsWith("/capabilities") || url.endsWith("/nifs")) {
          return new Response(JSON.stringify({ detail: "boom" }), {
            status: 500,
            headers: { "Content-Type": "application/json" },
          });
        }
        throw new Error(`URL no esperada: ${url}`);
      }),
    );
    renderTab({ canManage: true });

    expect(await screen.findByText("No se pudo cargar el perfil de capacidad")).toBeInTheDocument();
    expect(await screen.findByText("No se pudo cargar la identidad fiscal")).toBeInTheDocument();
    // Ni el aviso de familias vacías ni la invitación a declarar el primer NIF:
    // las dos cosas serían la lectura contraria de un fallo.
    expect(screen.queryByText(/responderá «desconocido»/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay ningún NIF declarado/)).not.toBeInTheDocument();
  });

  it("agrupa los paneles en cuatro secciones con titular", () => {
    stubFetch(CAPACIDAD_VACIA);
    renderTab({ canManage: true, organizacion: ORGANIZACION });

    expect(screen.getAllByRole("heading", { level: 2 }).map((titular) => titular.textContent)).toEqual([
      "Con qué te presentas",
      "Qué puntúas",
      "Cómo trabajas",
      "Propiedad de la organización",
    ]);
    const trabajo = within(screen.getByRole("region", { name: "Cómo trabajas" }));
    expect(trabajo.getByRole("group", { name: "Pesos de la matriz go/no-go" })).toBeInTheDocument();
  });

  it("a quien no es propietario no le habla de propiedad: solo puede salir", () => {
    stubFetch(CAPACIDAD_VACIA);
    renderTab({ canManage: false, organizacion: { ...ORGANIZACION, role: "member" } });

    const sitio = within(screen.getByRole("region", { name: "Tu sitio en la organización" }));
    expect(sitio.getByRole("button", { name: /Salir de Equipo SAP/ })).toBeInTheDocument();
    expect(screen.queryByText("Propiedad de la organización")).not.toBeInTheDocument();
  });

  it("cada panel enlazado desde la consola existe y admite el foco", () => {
    stubFetch(CAPACIDAD_VACIA);
    const { container } = renderTab({ canManage: true, organizacion: ORGANIZACION });

    const enlazados = panelesEnlazados();
    expect(enlazados).toEqual(expect.arrayContaining(["nif", "capacidad", "biblioteca", "pesos", "probabilidades"]));
    // «datos-oferta» lo compone `kit-documento.tsx` y el barrido no lo ve.
    for (const id of [...enlazados, "datos-oferta"]) {
      expect(container.querySelector(`#${id}`), id).toHaveAttribute("tabindex", "-1");
    }
  });

  it("la organización personal no declara identidad fiscal", () => {
    stubFetch(CAPACIDAD_VACIA);
    renderTab({ canManage: true, isPersonal: true });

    expect(screen.getByText(/no concurre a licitaciones/i)).toBeInTheDocument();
    expect(screen.queryByText("Perfil de capacidad")).not.toBeInTheDocument();
  });

  it("la organización personal sí tiene biblioteca de documentos (CU-45)", () => {
    stubFetch(CAPACIDAD_VACIA);
    renderTab({ canManage: true, isPersonal: true });

    expect(screen.getByRole("region", { name: "Biblioteca de documentos" })).toBeInTheDocument();
  });

  it("la organización personal sí elige tecnologías y programa su informe", async () => {
    // Las dos acotan o resumen el Radar de quien trabaja solo: al sacarlas de
    // Mi perfil no pueden quedar detrás del aviso de «no concurre».
    stubFetch(CAPACIDAD_VACIA);
    renderTab({ canManage: true, isPersonal: true });

    expect(await screen.findByRole("checkbox", { name: "SAP" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Oracle" })).not.toBeChecked();
    expect(await screen.findByRole("button", { name: /Guardar programación/ })).toBeInTheDocument();
  });

  it("quien no gestiona la organización ve las tecnologías sin poder cambiarlas", async () => {
    stubFetch(CAPACIDAD_PARCIAL);
    renderTab({ canManage: false });

    expect(await screen.findByRole("checkbox", { name: "SAP" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Guardar tecnologías" })).not.toBeInTheDocument();
    // El informe es de Dirección: ni se enseña ni se pide.
    expect(screen.queryByText("Informe semanal por correo")).not.toBeInTheDocument();
  });
});
