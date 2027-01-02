# El alta con el NIF, entrega 3: el registro del CCN — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que el alta traiga el certificado ENS y el domicilio de la empresa desde el registro público del CCN, y reconozca a las que no están en nuestros contratos.

**Architecture:** Una tabla nueva, `certificados_ens`, con una fila por certificado. Un paso semanal del cierre de la ingesta descarga el registro, lo lee con una función pura y sustituye lo guardado en una transacción. `proponer_por_nif` añade lo vigente a la propuesta que ya usa el alta.

**Tech Stack:** Python, requests, Postgres, Alembic, pytest, Next.js, vitest.

**Spec:** `docs/superpowers/specs/2027-01-02-alta-con-nif-design.md` (§5, §6 y entrega 3 del §7)

Va después del [primer plan](2027-01-02-alta-con-nif-1-pantalla.md): usa su propuesta por
NIF y su pantalla.

## Global Constraints

- «Solo empresas con NIF de persona jurídica. Los autónomos y las entidades públicas no se guardan.» Los que vienen sin NIF, tampoco.
- «Una lectura que falle, o que traiga menos de la mitad que la anterior, no borra lo guardado y avisa como las demás fuentes.»
- «Con varios sistemas, una por categoría, con la caducidad más lejana. Lo caducado no se ofrece.»
- «Lo que sale de aquí lo dice y enlaza al registro»: https://gobernanza.ccn-cert.cni.es/certificados
- Nombre del certificado: el que ya usa `services/lectura_certificado.py`, «ENS, categoría media», con `tipo` `certificacion_tecnica` y `ambito` `company`.
- Todo el SQL en `db/`. Migración aditiva `v244_certificados_ens` sobre `v243_perfil_y_entrega`; si al integrar ya hay otra v244, se renumera. Sin DDL por MCP.
- La petición sale con `config.constants.USER_AGENT`, sin ningún dato de contacto.
- Skills antes de editar: `ponytail` (lite); `supabase-postgres-best-practices` para `db/**/*.py`; `sqlalchemy-alembic-expert-best-practices-code-review` para `db/alembic/**`; `impeccable` para `web/src/**`.
- Commits por ruta, sin `--no-verify`. Sin PR hasta que el propietario lo pida.

## Lo que se midió (2027-01-02) y fija el diseño

- `https://gobernanza.ccn-cert.cni.es/amparo/API/public/certificaciones/empresas/sistemascertificados`: HTML de 3,5 MB con los datos en `var rowData = [ … ];`, que es JSON válido.
- 3.299 filas. De «Empresas certificadas», 2.789: 2.637 con CIF, 114 con un identificador extranjero, 35 inválidos y 3 DNI.
- Sin las entidades públicas (letras P, Q y S) ni lo que `nif_identificador` no acepta quedan **2.613 certificados de 2.419 empresas**.
- La clave es el identificador de `downloadFilePath` (`…/certificaciones/<uuid>/download`): está en todas y no se repite. Un NIF puede tener varios sistemas.
- `grantDate` y `dueDate` vienen siempre, en `dd/mm/aaaa`; `extensionDate`, en una.
- `systemCategory` es `BÁSICA`, `MEDIA` o `ALTA`.
- La dirección suele llevar ya la localidad («PLAZA …, S/N - 34005 - PALENCIA - ESPAÑA»). Hay espacios de más en 428 y entidades HTML en 3 nombres. El nombre más largo mide 316 caracteres y la web, 493.
- Un paso del cierre que falla avisa por correo la primera vez y luego una vez al día; `_run_periodic` lo reintenta en la pasada siguiente.

## Review Focus

1. **El registro cambia de formato o devuelve una página de error con un 200:** no se borra nada y avisa. → Tasks 1 y 2.
2. **Una fila rara entre miles** (fecha ilegible, categoría nueva): se salta esa, se cuenta en el log y entran las demás. → Task 1.
3. **Un certificado con prórroga:** vale la fecha más lejana. → Task 1.
4. **Una empresa con ENS y ningún contrato:** sale la pantalla de confirmación, con el nombre del registro, y elige qué vende. → Tasks 3 y 4.
5. **El guardado falla a medias y se reintenta:** el ENS que ya entró no se duplica. → Task 4.

---

### Task 1: Leer el registro

**Files:**
- Create: módulo `registro_ens` en `scraper/`
- Create: módulo `certificados_ens` en `db/repositories/` (solo `CertificadoEns`; las consultas, en la Task 2)
- Test: Create módulo `test_unit_registro_ens` en `tests/`

**Interfaces:**
- Produces, en el repositorio:

```python
@dataclass(frozen=True)
class CertificadoEns:
    certificado_id: str
    nif: str
    nombre: str
    domicilio: str | None
    localidad: str | None
    web: str | None
    categoria: Literal["BASICA", "MEDIA", "ALTA"]
    concedido_en: date
    caduca_en: date
```

- Produces, en `registro_ens`: `leer(html: str) -> list[CertificadoEns]`, pura. Lanza `ValueError` si no encuentra `rowData` o no es JSON.

- [ ] **Step 1: Escribir los tests que fallan**, con un HTML mínimo armado en el test (empresas inventadas, NIF válidos)

```python
def test_lee_una_empresa_con_su_categoria_y_sus_fechas(): ...
    # «B-12.345.674», " ACME  &amp; HIJOS, S.L. ", «MEDIA», 17/12/2026, 17/12/2028
    # -> nif "B12345674", nombre "ACME & HIJOS, S.L.", date(2026, 12, 17), date(2028, 12, 17)
@pytest.mark.parametrize("nif", ["12345678Z", "P2807900B", "Q2818002D", "S2833002E", "E12345674", "H12345674", "", None, "B12345675"])
def test_no_guarda_autonomos_entidades_publicas_ni_nif_invalidos(nif): ...
def test_de_las_filas_que_no_son_de_empresas_no_guarda_ninguna(): ...   # «Entidades Locales»
def test_con_prorroga_caduca_en_la_mas_lejana(): ...
def test_una_fila_ilegible_no_tumba_las_demas(): ...
@pytest.mark.parametrize("html", ["<html>Mantenimiento</html>", "var rowData = [ {"])
def test_una_pagina_que_no_es_el_registro_lanza(html): ...
```

- [ ] **Step 2: Correrlos y ver que fallan** — `pytest tests/test_unit_registro_ens.py -v`. Expected: FAIL, el módulo no existe.
- [ ] **Step 3: Implementar.** `json.JSONDecoder().raw_decode` desde `var rowData = `. `nif_identificador` y `clasificar_nif(...) == "cif"`, sin las letras E, H, P, Q ni S. Los textos, con `html.unescape` y los espacios juntos.
- [ ] **Step 4: Correrlos y ver que pasan.** Pasar `leer` por la descarga de hoy: 2.613 filas, o explicar la diferencia.
- [ ] **Step 5: Commit** — `feat(ens): lector del registro de certificados del CCN`

---

### Task 2: Guardarlo y leerlo cada semana

**Files:**
- Create: revisión `v244_certificados_ens` en `db/alembic/versions/`
- Modify: los módulos `certificados_ens` y `registro_ens` de la Task 1, `scheduler/pipeline_pasos.py`, `scheduler/pipeline_pasos_impl.py`, `mcp_server/catalogo.py`, `tests/test_s2_step_tiers.py`
- Modify (generados): `docs/database-schema.md` (`make schema-doc`), `scripts/setup_pg_role_mcp.sql` (`python scripts/gen_mcp_grants.py`)
- Test: Create módulo `test_registro_ens` en `tests/`

**Interfaces:**
- Consumes: `CertificadoEns`, `leer` (Task 1).
- Produces, en el repositorio: `reemplazar(filas: Sequence[CertificadoEns]) -> int` y `vigentes(nif: str, hoy: date) -> list[CertificadoEns]`, de la caducidad más lejana a la más cercana. `class LecturaIncompletaError(RuntimeError)`.
- Produces, en `registro_ens`: `actualizar() -> int`.
- Produces: paso canónico `registro_ens`, `advisory`, detrás de `tecnologias_auto`.

Tabla: `certificado_id TEXT PRIMARY KEY`, `nif`, `nombre` y `categoria` `TEXT NOT NULL`
(`CHECK` con las tres categorías), `domicilio`, `localidad` y `web` `TEXT`,
`concedido_en` y `caduca_en` `DATE NOT NULL`, `leido_en TIMESTAMPTZ NOT NULL DEFAULT
now()`, e índice por `nif`. RLS, `REVOKE`, `GRANT` y política como en `v242_uso_diario`.

- [ ] **Step 1: Escribir los tests que fallan**, con el Postgres local

```python
def test_repetir_la_lectura_no_duplica_y_lo_que_ya_no_esta_se_va(tmp_db): ...
def test_con_menos_de_la_mitad_no_toca_nada(tmp_db): ...
    # 10 guardados y llegan 4 -> LecturaIncompletaError y siguen los 10. Con 5 entran.
def test_una_lectura_vacia_no_entra_ni_la_primera_vez(tmp_db): ...
def test_vigentes_no_trae_los_caducados(tmp_db): ...   # El que caduca hoy, sí.
def test_el_paso_corre_una_vez_por_semana_y_si_falla_lo_reintenta(tmp_db): ...
```

- [ ] **Step 2: Correrlos y ver que fallan.**
- [ ] **Step 3: Migración.** `python scripts/clasificar_migracion.py` la da por aditiva; `upgrade`, `downgrade` y otra vez `upgrade` en el Postgres local.
- [ ] **Step 4: Implementar.** `reemplazar` cuenta, compara, borra e inserta en una transacción. La descarga, con `pedir_con_reintentos`, `USER_AGENT` y `settings.REQUEST_TIMEOUT`. El paso, `_run_periodic("registro_ens", _SEGUNDOS_SEMANA, actualizar)`, con el motivo de ser `advisory` junto a su línea.
- [ ] **Step 5: Correrlos y ver que pasan**, y con ellos `tests/test_s2_step_tiers.py`, los del catálogo del MCP y `make lint typecheck gates check-layers job-parity`.
- [ ] **Step 6: Commit** — `feat(ens): el registro del CCN se lee cada semana`

---

### Task 3: La propuesta trae el certificado y el domicilio

**Files:**
- Modify: `services/perfil/modelos.py`, `services/perfil/propuesta.py`, el cliente generado de `web/`
- Test: el módulo `test_propuesta_de_perfil` del primer plan

**Interfaces:**
- Consumes: `vigentes(nif, hoy)` (Task 2), `proponer_por_nif` (plan 1), `NIVELES_ENS` (`services/normas.py`).
- Produces, en `PropuestaDePerfil`: `certificaciones: list[OrganizationCertification]` y `domicilio: str | None`. Solo los rellena `proponer_por_nif`.

- [ ] **Step 1: Escribir los tests que fallan**

```python
def test_trae_un_ens_por_categoria_con_la_caducidad_mas_lejana(client, auth): ...
    # MEDIA 2027, MEDIA 2028 y ALTA 2027 -> «ENS, categoría alta» 2027 y «ENS, categoría media» 2028.
def test_con_ens_y_sin_contratos_se_reconoce_con_el_nombre_del_registro(client, auth): ...
def test_el_nombre_de_los_contratos_gana_al_del_registro(client, auth): ...
@pytest.mark.parametrize(("domicilio", "localidad", "sale"), [
    ("CALLE SOL, 1", "18014 GRANADA", "CALLE SOL, 1, 18014 GRANADA"),
    ("PLAZA MAYOR, 2 - 34005 - PALENCIA", "PALENCIA", "PLAZA MAYOR, 2 - 34005 - PALENCIA"),
    (None, "GRANADA", None),
])
def test_el_domicilio_no_repite_la_localidad(domicilio, localidad, sale): ...
def test_uno_caducado_no_reconoce_ni_ofrece_nada(client, auth): ...   # 404
```

- [ ] **Step 2: Correrlos y ver que fallan.**
- [ ] **Step 3: Implementar.** El domicilio sale del vigente con la caducidad más lejana, hasta los 300 caracteres que admite `DatosLicitador`; el nombre, hasta los 200 del nombre de la organización.
- [ ] **Step 4: Correrlos y ver que pasan**, y `make check-api-contract status` y `make web-codegen`.
- [ ] **Step 5: Commit** — `feat(perfil): la propuesta trae el ENS y el domicilio del registro del CCN`

---

### Task 4: Las filas en la pantalla

**Files:**
- Modify (bajo `web/src/app/(dashboard)/equipo/`): `_lib/confirmar.ts`, `_components/primer-dia/paso-empresa.tsx`, `_hooks/{use-importar-empresa,use-primer-dia}.ts`
- Modify: `docs/casos-de-uso.md` (CU-53), `docs/IMPROVEMENT_BACKLOG.md` (S2)
- Test: `confirmar.test.ts`, `primer-dia.test.tsx`, `use-importar-empresa.test.tsx`

**Interfaces:**
- Consumes: `certificaciones` y `domicilio` (Task 3).
- Produces: `Marcas` gana `certificaciones: string[]` (por nombre) y `domicilio: boolean`, marcados de entrada. `PropuestaImportacion` gana `certificaciones?: Schemas["OrganizationCertification"][]` y `datos_licitador?: { domicilio?: string; pyme?: boolean }`.

- [ ] **Step 1: Escribir los tests que fallan**

```tsx
it("ofrece el ENS y el domicilio, dice que salen del CCN y enlaza al registro", async () => {
  // «ENS, categoría media, hasta el 17/12/2028» marcada; enlace «Registro del CCN».
  // Al confirmar: PUT capabilities con la certificación y PUT settings con datos_licitador.domicilio.
});
it("con ENS y sin contratos, la misma pantalla con lo que haya", async () => {
  // Titular «Está en el registro del CCN.»; evento reconocida: "ccn".
});
// use-importar-empresa.test.tsx
it("un ENS que ya estaba declarado no se repite", async () => {});   // mismo nombre y misma caducidad
```

- [ ] **Step 2: Correrlos y ver que fallan.**
- [ ] **Step 3: Implementar.** Las referencias y los certificados van en un solo `PUT` de `capabilities`, con lo que ya había.
- [ ] **Step 4: Correrlos y ver que pasan**, y `make web-lint web-typecheck web-test check-frontend-invariants`. Mirar la pantalla en local a 390 y 1440 px, en claro y en oscuro.
- [ ] **Step 5: Docs.** CU-53 dice de dónde salen el ENS y el domicilio. El **Estado actual** de S2, que el registro se lee cada semana y desde cuándo.
- [ ] **Step 6: Controles** — `make check`, `make gates`, `make check-casos-uso`, `make diff-cover`.
- [ ] **Step 7: Commit** — `feat(alta): el ENS y el domicilio, del registro del CCN`

---

Al desplegar: la primera pasada de la ingesta después de la migración llena la tabla.
Comprobar ese día que `certificados_ens` tiene unas 2.600 filas: no se sabe todavía si el
CCN responde a las máquinas de GitHub, que están fuera de España.
