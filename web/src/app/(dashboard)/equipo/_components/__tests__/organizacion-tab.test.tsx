/** Pestaña «Organización»: marca qué falta en el perfil y no ofrece escribir a quien solo lee. */
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { respuesta, servir } from "@/test/respuesta-api";

// Traspasar deja fuera a quien mira.
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: { user_id: 1 }, isLoading: false }) }));

import type { Organization } from "@/hooks/use-organization";
import { OrganizacionTab } from "../organizacion-tab";

const VACIA = { campos_incompletos: ["certificaciones", "facturacion", "referencias", "perfiles_equipo"] };
const PARCIAL = {
  certificaciones: [{ nombre: "ISO/IEC 27001", ambito: "company", vigente_hasta: "2027-01-01" }],
  campos_incompletos: ["facturacion", "referencias", "perfiles_equipo"],
};

const ORGANIZACION: Organization = {
  id: 7,
  name: "Equipo SAP",
  role: "owner",
  is_personal: false,
  created_at: "2026-09-01T00:00:00Z",
};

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

interface Quien {
  canManage?: boolean;
  isPersonal?: boolean;
  organizacion?: Organization;
}

/** Pinta la pestaña con ese perfil de capacidad; con `null`, el perfil y los NIF responden 500. */
function pintar(capacidad: object | null, { canManage = true, isPersonal = false, organizacion }: Quien = {}) {
  const respuestas: Record<string, object | null> = {
    settings: { tecnologias: ["SAP"], tecnologias_disponibles: ["ORACLE", "SAP"] },
    "report-schedule": { tipo: "pipeline_semanal", activo: false, dia_semana: 0, hora_utc: 7, destinatarios: null },
    capabilities: capacidad,
    nifs: capacidad && { nifs: [] },
  };
  servir((url) => {
    const cuerpo = respuestas[url.split("/").at(-1)!];
    if (cuerpo === undefined) throw new Error(`URL no esperada: ${url}`);
    return cuerpo ? { organization_id: 7, ...cuerpo } : respuesta(500, { detail: "boom" });
  });
  return render(
    <OrganizacionTab organizationId={7} canManage={canManage} isPersonal={isPersonal} organizacion={organizacion} />,
    { wrapper: conProveedores() },
  );
}

describe("OrganizacionTab", () => {
  it("agrupa los paneles en cuatro secciones con titular", () => {
    pintar(VACIA, { organizacion: ORGANIZACION });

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
    pintar(VACIA, { canManage: false, organizacion: { ...ORGANIZACION, role: "member" } });

    const sitio = within(screen.getByRole("region", { name: "Tu sitio en la organización" }));
    expect(sitio.getByRole("button", { name: /Salir de Equipo SAP/ })).toBeInTheDocument();
    expect(screen.queryByText("Propiedad de la organización")).not.toBeInTheDocument();
  });

  it("cada panel enlazado desde la consola existe y admite el foco", () => {
    const { container } = pintar(VACIA, { organizacion: ORGANIZACION });

    const enlazados = panelesEnlazados();
    expect(enlazados).toEqual(expect.arrayContaining(["nif", "capacidad", "biblioteca", "pesos", "probabilidades"]));
    // El alta solo está en la personal.
    expect(enlazados).toContain("nueva-organizacion");
    // «datos-oferta» lo compone `kit-documento.tsx` y el barrido no lo ve.
    for (const id of [...enlazados.filter((id) => id !== "nueva-organizacion"), "datos-oferta"]) {
      expect(container.querySelector(`#${id}`), id).toHaveAttribute("tabindex", "-1");
    }
  });

  it("marca las cuatro familias vacías para explicar los «desconocido»", async () => {
    pintar(VACIA);

    expect(await screen.findByText(/responderá «desconocido» en estas familias/i)).toBeInTheDocument();
    // Dos veces cada una: como aviso de lo que falta y como título de su sección. Las
    // certificaciones comparten sección con la documentación administrativa, con otro título.
    for (const familia of ["Facturación anual", "Referencias de contratos", "Perfiles de equipo"]) {
      expect(screen.getAllByText(familia).length).toBe(2);
    }
    expect(screen.getAllByText("Certificaciones").length).toBe(1);
    expect(screen.getByText("Certificaciones y documentación administrativa")).toBeInTheDocument();
  });

  it("deja de marcar una familia en cuanto tiene datos", async () => {
    pintar(PARCIAL);

    expect(await screen.findByDisplayValue("ISO/IEC 27001")).toBeInTheDocument();
    expect(screen.queryByText("Certificaciones")).not.toBeInTheDocument();
    expect(screen.getAllByText("Facturación anual").length).toBe(2);
  });

  it("quien no gestiona lee el perfil y las tecnologías sin poder cambiarlos", async () => {
    pintar(PARCIAL, { canManage: false });

    expect(await screen.findByDisplayValue("ISO/IEC 27001")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /guardar perfil/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Solo el propietario o un administrador pueden cambiar el perfil/i)).toBeInTheDocument();
    expect(await screen.findByRole("checkbox", { name: "SAP" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Guardar tecnologías" })).not.toBeInTheDocument();
    // El informe es de Dirección: ni se enseña ni se pide.
    expect(screen.queryByText("Informe semanal por correo")).not.toBeInTheDocument();
  });

  it("con la lectura caída no afirma huecos ni NIFs que no ha leído", async () => {
    pintar(null);

    expect(await screen.findByText("No se pudo cargar el perfil de capacidad")).toBeInTheDocument();
    expect(await screen.findByText("No se pudo cargar la identidad fiscal")).toBeInTheDocument();
    expect(screen.queryByText(/responderá «desconocido»/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay ningún NIF declarado/)).not.toBeInTheDocument();
  });

  it("la personal no concurre, pero tiene biblioteca (CU-45), tecnologías e informe", async () => {
    const { container } = pintar(VACIA, { isPersonal: true });

    expect(screen.getByText(/no concurre a licitaciones/i)).toBeInTheDocument();
    // La salida está aquí mismo: crear la compartida.
    const alta = container.querySelector<HTMLElement>("#nueva-organizacion")!;
    expect(alta).toHaveAttribute("tabindex", "-1");
    expect(within(alta).getByRole("button", { name: /Crear organización/ })).toBeInTheDocument();
    expect(screen.queryByText("Perfil de capacidad")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Biblioteca de documentos" })).toBeInTheDocument();
    // Acotan y resumen el Radar de quien trabaja solo.
    expect(await screen.findByRole("checkbox", { name: "SAP" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Oracle" })).not.toBeChecked();
    expect(await screen.findByRole("button", { name: /Guardar programación/ })).toBeInTheDocument();
  });
});
