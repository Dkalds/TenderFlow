"use client";

/**
 * Clientes — quién usa el producto, quién se ha parado y cómo va el piloto.
 *
 * La guarda de administrador envuelve a la tarjeta y no a su JSX: sin permisos,
 * la consulta que cruza todas las organizaciones ni sale.
 */

import { useState } from "react";
import { AdminGuard } from "@/components/admin-guard";
import { FichaUsuario } from "./clientes/ficha-usuario";
import { OrganizacionesCard } from "./clientes/organizaciones-card";

export default function ClientesView() {
  const [fichaDe, setFichaDe] = useState<number | null>(null);

  return (
    <AdminGuard>
      <h2 className="sr-only">Clientes</h2>
      <OrganizacionesCard onAbrirFicha={setFichaDe} />
      <FichaUsuario userId={fichaDe} onClose={() => setFichaDe(null)} />
    </AdminGuard>
  );
}
