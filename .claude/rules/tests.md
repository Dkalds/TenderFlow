---
paths:
  - "tests/**"
  - "web/e2e/**"
---

# Tests

- **La categoría sale sola**: por el nombre del fichero (`e2e`, `load`,
  `property`), y `integration` en cuanto el cierre de fixtures abre Postgres
  (`tmp_db`/`api_db`, también a través de `client`, `api_key` o `auth`). Para
  cambiarla se renombra el test. `slow` sí se marca a mano.
- Un test `unit` que resuelve o conecta fuera de la máquina falla. Si necesita una
  respuesta DNS, parchea `socket.getaddrinfo`.
- Solo Postgres, nunca SQLite; cada test recibe un schema aislado. No hay una
  carpeta por tipo de test.
- **El test prueba el caso**: falla con el código anterior y no mockea justo lo que
  tenía que comprobar. Un bug se reproduce con un test antes de arreglarlo.
- Un cambio en lo que una persona hace de punta a punta lleva un recorrido
  (`tests/test_escenario_*.py` o `web/e2e/`) que cita su caso de
  [casos-de-uso.md](../../docs/casos-de-uso.md) por identificador;
  `make casos-uso` regenera la tabla.
- Un test se borra solo con el código que probaba (AGENTS.md §6); relajar un
  marker para que pase, nunca.

Prioridad de markers y fixtures: [testing.md](../../docs/testing.md).
