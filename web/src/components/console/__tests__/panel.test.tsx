/**
 * El vocabulario de panel de la consola. Se fijan las reglas del sistema, no el
 * aspecto: superficies opacas, rótulos en frase y en sans, mono solo para
 * códigos, y los estados anunciados y con el alto del contenido real.
 */
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Star } from "lucide-react";
import {
  Aviso,
  EnlaceIr,
  Fact,
  Panel,
  PanelEmpty,
  PanelError,
  PanelLoading,
  PanelTitle,
  ROTULO_DATO,
  SectionTitle,
  Segmented,
  StatCell,
  StatStrip,
  TONO_PANEL,
} from "@/components/console/panel";
import { PanelTabs, panelDePestana } from "@/components/console/panel-tabs";
import { ApiError } from "@/lib/api-client";
import { formatCompactCurrency, formatCurrency } from "@/lib/utils";

const ROTULO_DE_CODIGO = /font-mono|uppercase|tracking-/;

const sigueA = (antes: Node, despues: Node) =>
  Boolean(antes.compareDocumentPosition(despues) & Node.DOCUMENT_POSITION_FOLLOWING);

describe("Panel", () => {
  it("es una superficie opaca; el tono solo cambia el borde y no llega al DOM", () => {
    render(
      <Panel tono="accent" className="mi-clase" aria-label="Panel de prueba">
        contenido
      </Panel>,
    );
    const panel = screen.getByLabelText("Panel de prueba");
    expect(panel).toHaveTextContent("contenido");
    expect(panel).toHaveClass("mi-clase", "bg-card", TONO_PANEL.accent);
    expect(panel.className).not.toMatch(/bg-card[/]|bg-primary/);
    expect(panel).not.toHaveAttribute("tono");
  });
});

describe("PanelTitle", () => {
  it("pinta el título como encabezado, con su pista y sus acciones", () => {
    render(<PanelTitle title="Órganos" hint="clic en una barra" actions={<button type="button">Exportar</button>} />);
    expect(screen.getByRole("heading", { name: "Órganos" })).toBeInTheDocument();
    // En móvil va entera y en su propia línea: recortada no había forma de leerla.
    expect(screen.getByText("clic en una barra")).toHaveClass("max-md:basis-full", "max-md:whitespace-normal");
    expect(screen.getByRole("button", { name: "Exportar" })).toBeInTheDocument();
  });

  it("omite pista y acciones cuando no se pasan", () => {
    const { container } = render(<PanelTitle title="Sólo título" />);
    expect(container.querySelector("span, button")).toBeNull();
  });
});

describe("SectionTitle", () => {
  it("es un rótulo en frase, con el nivel y la pista que le pidan", () => {
    render(
      <SectionTitle as="h3" hint="3 plazos">
        Próximos hitos
      </SectionTitle>,
    );
    const rotulo = screen.getByRole("heading", { level: 3, name: "Próximos hitos" });
    expect(rotulo).toHaveClass("text-tf-meta");
    expect(rotulo.className).not.toMatch(ROTULO_DE_CODIGO);
    expect(screen.getByText("3 plazos")).toBeInTheDocument();
  });

  it("sin pista no pinta el hueco", () => {
    const { container } = render(<SectionTitle>Resumen</SectionTitle>);
    expect(screen.getByRole("heading", { name: "Resumen" })).toBeInTheDocument();
    expect(container.querySelector("span")).toBeNull();
  });
});

describe("Fact", () => {
  it("pinta rótulo y valor, con la raya de vacío si no hay valor", () => {
    const { rerender } = render(<Fact label="Órgano" value="Ayuntamiento de Teruel" />);
    expect(screen.getByText("Órgano").className).toBe(`mb-1 ${ROTULO_DATO}`);
    expect(screen.getByText("Ayuntamiento de Teruel")).toBeInTheDocument();
    rerender(<Fact label="Órgano" value={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it.each([
    ["texto", false],
    ["cifra", false],
    ["codigo", true],
  ] as const)("la mono es solo para códigos: %s", (variant, mono) => {
    render(<Fact label="Dato" value="72000000" variant={variant} />);
    expect(screen.getByText("72000000").classList.contains("font-mono")).toBe(mono);
  });

  it("colorea el valor con `tono`", () => {
    render(<Fact label="Plazo" value="Vencido" tono="destructive" />);
    expect(screen.getByText("Vencido")).toHaveClass("text-destructive");
  });
});

describe("StatCell", () => {
  it("pinta rótulo, badge, cifra con su tono, dibujo y pie, en ese orden", () => {
    render(
      <StatCell
        label="Oferta única"
        value="27%"
        badge={<span>revisar</span>}
        grafico={<svg data-testid="barra" />}
        hint="cobertura 64%"
        tono="warning"
      />,
    );
    expect(screen.getByText("revisar")).toBeInTheDocument();
    const cifra = screen.getByText("27%");
    // Las cifras y sus rótulos, en sans y en frase.
    expect(cifra).toHaveClass("text-warning", "text-tf-title", "font-semibold");
    expect(cifra.className).not.toMatch(/font-mono/);
    const rotulo = screen.getByText("Oferta única");
    expect(rotulo).toHaveClass("text-tf-micro");
    expect(rotulo.className).not.toMatch(ROTULO_DE_CODIGO);
    const barra = screen.getByTestId("barra");
    expect(sigueA(cifra, barra)).toBe(true);
    expect(sigueA(barra, screen.getByText("cobertura 64%"))).toBe(true);
  });

  // Los de verdad: `Intl` separa el € con un espacio que no parte, y «mil M €» no.
  it.each([
    ["999.999 €", null],
    [formatCurrency(1_586_093), "medio"],
    [formatCompactCurrency(1_500_000_000), "medio"],
    [formatCurrency(117_228_427), "largo"],
    [formatCurrency(-117_228_427), "maximo"],
    [formatCurrency(1_459_873_146), "maximo"],
  ])("un importe largo no se corta: %s dice su largo para bajar de talla y no se parte", (value, largo) => {
    const { container } = render(<StatCell label="Importe" value={value} />);
    const cifra = container.querySelector('[data-slot="stat-valor"]') as HTMLElement;
    expect(cifra).toHaveTextContent(value.replace(/\s/g, " "));
    expect(cifra.getAttribute("data-importe")).toBe(largo);
    expect(cifra.className).not.toMatch(/truncate/);
    if (largo) expect(cifra).toHaveClass("whitespace-nowrap");
  });

  it("la destacada mira su propio importe y no baja a las demás de la tira", () => {
    render(<StatCell destacado label="Importe" value="89.036.775 €" />);
    const cifra = screen.getByText("89.036.775 €");
    expect(cifra).toHaveClass("text-tf-title", "whitespace-nowrap");
    expect(cifra).not.toHaveAttribute("data-importe");
  });

  it("un valor que es texto se parte en líneas en vez de cortarse", () => {
    render(<StatCell label="Ganadas" value="12 · 1.459.873.146 €" />);
    const valor = screen.getByText("12 · 1.459.873.146 €");
    expect(valor.className).not.toMatch(/truncate|nowrap/);
    expect(valor).not.toHaveAttribute("data-importe");
  });

  it("mientras carga oculta la cifra y su dibujo en vez de pintar un cero", () => {
    render(<StatCell label="Importe total" value="1.234 €" grafico={<svg data-testid="barra" />} loading />);
    expect(screen.getByText("Importe total")).toBeInTheDocument();
    expect(screen.queryByText("1.234 €")).not.toBeInTheDocument();
    expect(screen.queryByTestId("barra")).not.toBeInTheDocument();
  });

  it("con href es un enlace que responde al pulsar", () => {
    render(<StatCell label="Vencen 48 h" value="3" href="/mi-pipeline" />);
    const enlace = screen.getByRole("link", { name: /Vencen 48 h/ });
    expect(enlace).toHaveAttribute("href", "/mi-pipeline");
    // Tinte /5 al pasar y /10 al pulsar, mezclados con la tarjeta.
    expect(enlace.className).toMatch(/hover:bg-\[color-mix\(in_oklab,hsl\(var\(--primary\)\)_5%/);
    expect(enlace.className).toMatch(/active:bg-\[color-mix\(in_oklab,hsl\(var\(--primary\)\)_10%/);
  });
});

// Sin atributo `style`: en el HTML del servidor lo bloquearía la CSP sin 'unsafe-inline' (C2.8).
describe("StatStrip y PanelLoading: medidas en clases, no en `style`", () => {
  const porClase = {
    "lg:grid-cols-6": <StatStrip columns={6}>celda</StatStrip>,
    "lg:grid-cols-4": <StatStrip>celda</StatStrip>,
    "h-[260px]": <PanelLoading />,
    "h-[420px]": <PanelLoading height={420} />,
  };
  it.each(Object.entries(porClase))("%s", (clase, ui) => {
    const { container } = render(ui);
    expect(container.firstElementChild).toHaveClass(clase);
    expect(container.firstElementChild).not.toHaveAttribute("style");
  });
});

describe("PanelEmpty", () => {
  it("dice como estado qué falta y por qué, con su acción y un icono pequeño y gris", () => {
    const { container } = render(
      <PanelEmpty
        title="Bandeja al día"
        hint="No quedan señales con el ámbito actual."
        icon={Star}
        action={<button>Ampliar</button>}
        className="m-5"
      />,
    );
    const estado = screen.getByRole("status");
    expect(estado).toHaveTextContent("Bandeja al día");
    expect(estado).toHaveTextContent("No quedan señales con el ámbito actual.");
    expect(screen.getByRole("button", { name: "Ampliar" })).toBeInTheDocument();
    expect(estado).toHaveClass("m-5");
    // Sin caja discontinua ni baldosa tintada.
    expect(estado.className).not.toMatch(/border-dashed|bg-primary/);
    expect(container.querySelector("svg")).toHaveClass("h-4", "w-4", "text-muted-foreground");
  });

  it("aplica el alto mínimo sólo si se lo dan", () => {
    const { rerender } = render(<PanelEmpty hint="Sin datos" height={300} />);
    expect(screen.getByRole("status")).toHaveStyle({ "min-height": "300px" });
    rerender(<PanelEmpty hint="Sin datos" />);
    expect(screen.getByRole("status").getAttribute("style")).toBeFalsy();
  });

  it("con muestra, nombra lo que se verá fuera del aviso y sin filas de ejemplo que se lean como datos", () => {
    render(<PanelEmpty size="pagina" title="Aún nada" muestra={[{ titulo: "Etapa", descripcion: "Por dónde va." }]} />);
    const termino = screen.getByText("Etapa");
    expect(termino.tagName).toBe("DT");
    expect(screen.getByRole("status")).not.toContainElement(termino);
    expect(termino.nextElementSibling).toHaveTextContent("Por dónde va.");
    const hueco = termino.parentElement?.lastElementChild;
    expect(hueco).toHaveAttribute("aria-hidden", "true");
    expect(hueco?.textContent).toBe("");
  });
});

describe("PanelError", () => {
  it("pinta la salida aunque no se pueda reintentar", () => {
    render(<PanelError action={<a href="/organos">Volver a Órganos</a>} />);
    expect(screen.getByRole("link", { name: "Volver a Órganos" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reintentar" })).toBeNull();
  });

  it("se anuncia como alerta con su título por defecto, en una caja con borde rojo sobre la tarjeta", () => {
    render(<PanelError />);
    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveTextContent("No se pudo cargar");
    expect(alerta).toHaveClass("bg-card", "border-destructive/40");
    expect(alerta.className).not.toMatch(/bg-destructive/);
    expect(screen.queryByRole("button", { name: /reintentar/i })).not.toBeInTheDocument();
  });

  it("con `error`, enseña el mensaje humano, pliega el detalle técnico y deja reintentar", () => {
    const onRetry = vi.fn();
    const error = new ApiError(404, "Recurso no encontrado.", undefined, "GET /api/v1/empresas/8");
    render(<PanelError title="No se pudieron cargar las empresas" error={error} onRetry={onRetry} />);
    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveTextContent("No existe o ya no está disponible.");
    const detalle = alerta.querySelector("details");
    expect(detalle).not.toHaveAttribute("open");
    expect(detalle?.querySelector("summary")).toHaveTextContent("Detalle técnico");
    expect(detalle).toHaveTextContent("404 · GET /api/v1/empresas/8");
    fireEvent.click(screen.getByRole("button", { name: /reintentar/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("admite título, alto y `detail` propios; el `detail` va plegado", () => {
    render(<PanelError title="Timeout" detail="500 · /api/v1/algo" height={200} />);
    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveStyle({ "min-height": "200px" });
    expect(screen.getByText("Timeout")).toBeInTheDocument();
    expect(alerta.querySelector("details")).toHaveTextContent("500 · /api/v1/algo");
  });

  it("un mensaje propio sustituye al derivado del error", () => {
    render(<PanelError error={new Error("x")} message="Prueba con menos filtros." />);
    expect(screen.getByText("Prueba con menos filtros.")).toBeInTheDocument();
  });

  it("la variante inline va sin caja (dentro de un Panel) y acepta className", () => {
    render(<PanelError variant="inline" className="custom-eb" />);
    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveClass("custom-eb");
    expect(alerta.className).not.toMatch(/border|rounded/);
  });
});

describe("Aviso", () => {
  it("se anuncia como estado por defecto y como alerta si es de peligro", () => {
    const { container, rerender } = render(
      <Aviso tone="warning" action={<button type="button">Revisar</button>}>
        La agenda está recortada.
      </Aviso>,
    );
    const estado = screen.getByRole("status");
    expect(estado).toHaveTextContent("La agenda está recortada.");
    expect(estado).toHaveClass("border-warning/30", "bg-warning/5");
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByRole("button", { name: "Revisar" })).toBeInTheDocument();
    rerender(<Aviso tone="danger">No se pudo guardar.</Aviso>);
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo guardar.");
  });

  it("admite otro rol (nota) y un título", () => {
    render(
      <Aviso tone="info" role="note" title="Guarda esta clave ahora">
        No se puede volver a ver.
      </Aviso>,
    );
    const nota = screen.getByRole("note");
    expect(nota).toHaveTextContent("Guarda esta clave ahora");
    expect(nota).toHaveTextContent("No se puede volver a ver.");
  });
});

it("EnlaceIr: la flecha es un icono, no texto, y en el hover nada se desplaza", () => {
  render(<EnlaceIr href="/mi-pipeline?vista=agenda">Abrir agenda</EnlaceIr>);
  const enlace = screen.getByRole("link", { name: "Abrir agenda" });
  expect(enlace).toHaveAttribute("href", "/mi-pipeline?vista=agenda");
  expect(enlace.textContent).not.toContain("→");
  expect(enlace.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  expect(enlace.outerHTML).not.toMatch(/translate/);
});

/** El contador de la opción activa: en sans y con el tinte /10, el que pasa axe. */
function contadorActivo(texto: string) {
  const contador = screen.getByText(texto);
  expect(contador).toHaveClass("bg-primary-selected", "text-primary", "text-tf-micro");
  expect(contador.className).not.toMatch(/font-mono|primary[/]16/);
}

it("Segmented: un grupo con nombre de botones con aria-pressed, que emite el valor al pulsar", () => {
  const opciones = [
    { value: "comoda", label: "Cómoda", count: 5 },
    { value: "compacta", label: "Compacta", count: 3 },
  ];
  const onChange = vi.fn();
  render(<Segmented aria-label="Densidad" value="compacta" onChange={onChange} options={opciones} />);
  expect(screen.getByRole("group", { name: "Densidad" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Compacta 3" })).toHaveAttribute("aria-pressed", "true");
  contadorActivo("3");
  // La inactiva también lleva su contador.
  const comoda = screen.getByRole("button", { name: "Cómoda 5" });
  expect(comoda).toHaveAttribute("aria-pressed", "false");
  fireEvent.click(comoda);
  expect(onChange).toHaveBeenCalledWith("comoda");
});

describe("PanelTabs", () => {
  const tabs = [
    { key: "uno", label: "Uno" },
    { key: "dos", label: "Dos", badge: 12 },
  ];

  it("es un tablist con nombre: la activa, seleccionada y única en el orden de tabulación", () => {
    const onChange = vi.fn();
    render(<PanelTabs tabs={tabs} value="dos" onChange={onChange} label="Cortes del panel" />);
    expect(screen.getByRole("tablist", { name: "Cortes del panel" })).toBeInTheDocument();
    const inactiva = screen.getByRole("tab", { name: "Uno" });
    expect(inactiva).toHaveAttribute("aria-selected", "false");
    expect(inactiva).toHaveAttribute("tabindex", "-1");
    const activa = screen.getByRole("tab", { name: "Dos 12" });
    expect(activa).toHaveAttribute("aria-selected", "true");
    expect(activa).toHaveAttribute("tabindex", "0");
    contadorActivo("12");

    fireEvent.click(inactiva);
    expect(onChange).toHaveBeenCalledWith("uno");
  });

  it("un badge de 0 se pinta: es dato, no ausencia de dato", () => {
    render(<PanelTabs tabs={[{ key: "cola", label: "Cola", badge: 0 }]} value="cola" onChange={vi.fn()} label="C" />);
    expect(screen.getByText("0")).toBeInTheDocument();
  });

  it("las flechas, Inicio y Fin mueven entre pestañas y las activan", () => {
    const tres = [...tabs, { key: "tres", label: "Tres" }];
    const onChange = vi.fn();
    render(<PanelTabs tabs={tres} value="uno" onChange={onChange} label="Cortes" />);
    // Controlado y sin volver a pintar: la activa sigue siendo «Uno».
    const activa = screen.getByRole("tab", { name: "Uno" });

    fireEvent.keyDown(activa, { key: "ArrowRight" });
    expect(onChange).toHaveBeenLastCalledWith("dos");
    // Con su contador, aunque no sea la activa.
    expect(screen.getByRole("tab", { name: "Dos 12" })).toHaveFocus();
    // Da la vuelta por los extremos.
    fireEvent.keyDown(activa, { key: "ArrowLeft" });
    expect(onChange).toHaveBeenLastCalledWith("tres");
    fireEvent.keyDown(activa, { key: "Home" });
    expect(onChange).toHaveBeenLastCalledWith("uno");
    fireEvent.keyDown(activa, { key: "End" });
    expect(onChange).toHaveBeenLastCalledWith("tres");
    // Cualquier otra tecla no es suya.
    onChange.mockClear();
    fireEvent.keyDown(activa, { key: "a" });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("con idBase, la activa apunta a su panel y el panel se nombra por ella", () => {
    render(
      <>
        <PanelTabs tabs={tabs} value="uno" onChange={vi.fn()} label="Cortes" idBase="cortes" />
        <div {...panelDePestana("cortes", "uno")}>contenido</div>
      </>,
    );
    const activa = screen.getByRole("tab", { name: "Uno" });
    expect(activa).toHaveAttribute("id", "cortes-tab-uno");
    expect(activa).toHaveAttribute("aria-controls", "cortes-panel-uno");
    // La inactiva no apunta a un panel que no está montado.
    expect(screen.getByRole("tab", { name: /Dos/ })).not.toHaveAttribute("aria-controls");
    expect(screen.getByRole("tabpanel", { name: "Uno" })).toHaveTextContent("contenido");
  });
});
