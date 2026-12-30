import { it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";

it("Tabs: semántica de pestañas de Radix con la piel de la consola, sin pista gris, sombra ni fundido", () => {
  render(
    <Tabs defaultValue="miembros">
      <TabsList aria-label="Secciones del equipo">
        <TabsTrigger value="miembros">Miembros</TabsTrigger>
        <TabsTrigger value="actividad">Actividad</TabsTrigger>
      </TabsList>
      <TabsContent value="miembros">Lista de miembros</TabsContent>
      <TabsContent value="actividad">Feed de actividad</TabsContent>
    </Tabs>,
  );
  expect(screen.getByRole("tablist", { name: "Secciones del equipo" }).className).not.toMatch(/bg-muted/);
  const activa = screen.getByRole("tab", { name: "Miembros" });
  expect(activa).toHaveAttribute("aria-selected", "true");
  expect(activa).toHaveClass("text-tf-meta", "data-[state=active]:bg-secondary");
  expect(activa.className).not.toMatch(/shadow/);
  const panel = screen.getByRole("tabpanel", { name: "Miembros" });
  expect(panel).toHaveTextContent("Lista de miembros");
  expect(panel.className).not.toMatch(/animate-in|fade-in/);

  // Radix activa en mousedown.
  fireEvent.mouseDown(screen.getByRole("tab", { name: "Actividad" }));
  expect(screen.getByRole("tab", { name: "Actividad" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("tabpanel", { name: "Actividad" })).toHaveTextContent("Feed de actividad");
});
