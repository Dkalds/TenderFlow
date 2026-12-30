# Investigador, entrega 1: de quién depende cada organismo — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Guardar de cada organismo comprador su cadena jerárquica, su ministerio y su sector, para lo nuevo y para lo ya ingerido.

**Architecture:** Una tabla nueva, `organo_adscripcion`, con una fila por identificador de organismo **en su fuente**. La escribe la ingesta diaria y la completa un reproceso nocturno que lee la consulta pública de PSCP y los ZIP mensuales de PLACSP. La regla que deduce ministerio y sector es una función pura en `services/`.

**Tech Stack:** Python, lxml, Postgres, Alembic, pytest.

**Spec:** `docs/superpowers/specs/2026-12-30-investigador-preguntas-design.md` (§5.1 y PR 1 del §9)

Las entregas 2 (consulta con IA), 3 (pantalla) y 4 (asistente y alertas) tendrán
su plan cuando la anterior esté integrada: dependen de lo que salga de esta.

## Global Constraints

- Todo el SQL vive en `db/`; typing strict, sin `Any` ni `# type: ignore` sin motivo.
- Escritura idempotente: repetir la ingesta o el reproceso no cambia nada.
- Migración aditiva, revisión `v235_organo_adscripcion` sobre `v234_diario_reparaciones`. Si al integrar ya hay otra v235, se renumera.
- Skills antes de editar: `ponytail` (lite) para `.py`; `supabase-postgres-best-practices` para `db/**/*.py`; `sqlalchemy-alembic-expert-best-practices-code-review` para `db/alembic/**`.
- Los tests se lanzan con `env -i PATH="$PWD/.venv/bin:$PATH" HOME="$HOME" ENV=dev pytest …`. Los de base necesitan el Postgres local (`tmp_db`).
- Sin `--no-verify`, sin DDL por MCP, sin PR hasta que el propietario lo pida.
- Un fallo al guardar la adscripción nunca tumba la ingesta de licitaciones.

## Lo que se midió (2026-12-30) y fija el diseño

- Feed oficial vivo 643: 384 de 384 anuncios traen la cadena; los 93 estatales llegan a un nodo «Ministerio…».
- Las filas de PLACSP y agregadas tienen `organo_ref_fuente` en el 100 % (44.871 de 44.871): el enlace es directo, no por nombre. `organos.dir3` está vacío en los 5.572 organismos, así que el DIR3 no se guarda.
- PSCP no tiene `organo_ref_fuente`; su consulta agrupada devuelve 1.965 organismos con departamento y ámbito en una petición.
- `ContractingAuthorityActivityCode-2.10` (lista oficial): 1 servicios públicos generales, 2 defensa, 3 orden público y seguridad, 4 asuntos económicos, 5 medio ambiente, 6 vivienda, 7 salud, 8 ocio, cultura y religión, 9 educación, 10 protección social, 101 aeropuertos, 102 electricidad, 103 carbón, 104 gas o petróleo, 105 puertos, 106 correos, 107 gas o calefacción, 108 ferrocarril, 109 transporte urbano, 110 agua.

## Review Focus

1. **Un municipio con «hospital» en el nombre** (Hospital de Órbigo, L'Hospitalet): no es sanidad. → Task 1.
2. **Ministerio de Ciencia, Innovación y Universidades:** el CSIC no es educación por llevar «Universidades» en su ministerio. → Task 1.
3. **Un anuncio viejo leído después de uno nuevo** (ZIP antiguo tras el feed): no pisa la cadena más reciente. → Task 2.
4. **Un anuncio sin cadena de un organismo que ya la tiene:** no la borra. → Task 3.
5. **El reproceso se corta a mitad o el ZIP no está:** sigue la noche siguiente desde ese mes y no lo da por leído. → Task 5.

---

### Task 1: La regla — ministerio y sector

**Files:**
- Create: `services/organos_adscripcion.py`
- Test: `tests/test_unit_organos_adscripcion.py`

**Interfaces:**
- Produces: `SECTORES: tuple[str, ...]`, `ministerio_de(cadena: Sequence[str]) -> str | None`, `sector_de(nombre: str, cadena: Sequence[str], actividades: Sequence[int]) -> str | None`. La cadena va **de abajo arriba** (el superior inmediato primero), como en CODICE.

- [ ] **Step 1: Escribir los tests**

```python
import pytest
from services.organos_adscripcion import ministerio_de, sector_de

AGE = ("ADMINISTRACIÓN GENERAL DEL ESTADO", "Sector Público")
DEFENSA = ("Intendencia de las Palmas", "Armada", "Ministerio de Defensa", *AGE)
CSIC = ("Agencia Estatal CSIC", "Ministerio de Ciencia, Innovación y Universidades", *AGE)
LOCAL = ("Ayuntamientos", "ENTIDADES LOCALES", "Sector Público")


@pytest.mark.parametrize(("cadena", "esperado"), [
    (DEFENSA, "Ministerio de Defensa"),
    (("RTVE", "SEPI", "Ministerio de Hacienda", "Sector Público"), "Ministerio de Hacienda"),
    (("AEAT", "Ministerio de Hacienda y Función Pública", *AGE), "Ministerio de Hacienda"),
    (("Servicio Canario de la Salud", "Consejería de Sanidad"), None),
    ((), None),
])
def test_ministerio(cadena, esperado):
    assert ministerio_de(cadena) == esperado


@pytest.mark.parametrize(("nombre", "cadena", "actividades", "esperado"), [
    ("Intendente de las Palmas", DEFENSA, (2,), "defensa"),
    # Manda el ministerio, aunque el nombre diga sanidad.
    ("Inspección General de Sanidad de la Defensa", DEFENSA, (2,), "defensa"),
    ("Dirección", ("Servicio Canario de la Salud", "Consejería de Sanidad"), (1, 7), "sanidad"),
    ("Institut Català de la Salut", ("Departament de Salut",), (), "sanidad"),
    ("Rectorado", ("Universidad Miguel Hernández de Elche", "UNIVERSIDADES"), (9, 1), "educacion"),
    ("Secretaría General del CSIC", CSIC, (1, 9), None),
    ("INSST", ("Instituto Nacional de Seguridad y Salud en el Trabajo", "Ministerio de Trabajo"), (1, 10), None),
    ("Alcaldía de Hospital de Órbigo", ("Hospital de Órbigo", *LOCAL), (1,), "administracion_general"),
    ("Ajuntament de L'Hospitalet de Llobregat", ("Entitats de l'administració local",), (), None),
    # Declara diez actividades: no entra en todos los sectores.
    ("Alcaldía de Ronda", LOCAL, (1, 110, 3, 9, 4, 8, 5, 10, 6, 7), None),
    ("Metro", ("Metro", *LOCAL), (109,), "transporte"),
    ("Canal", ("Canal", *LOCAL), (110,), "agua"),
    ("X", (), (), None),
    ("X", (), (999,), None),
])
def test_sector(nombre, cadena, actividades, esperado):
    assert sector_de(nombre, cadena, actividades) == esperado
```

- [ ] **Step 2: Ver que fallan** — `pytest tests/test_unit_organos_adscripcion.py`. Expected: `ModuleNotFoundError`.
- [ ] **Step 3: Implementar.** `ministerio_de`: el nodo **más alto** que empieza por «Ministerio», pasado por `_ALIAS_MINISTERIO` (hoy solo `"Ministerio de Hacienda y Función Pública" → "Ministerio de Hacienda"`; un nombre nuevo se guarda tal cual). `sector_de`, en este orden y sobre `sin_tildes(...).lower()`:
  1. `ministerio_de(cadena) == "Ministerio de Defensa"` → `defensa`.
  2. Salvo en un organismo local (algún nodo es `ENTIDADES LOCALES` o el nombre empieza por ayuntamiento, ajuntament o alcaldía), palabras completas en el nombre y en los nodos que no empiezan por «Ministerio» (excepto «Ministerio de Sanidad»), quitando antes «seguridad y salud»: `salud|sanidad|sanitario|sanitaria|salut|sanitat|hospital|osakidetza|osasunbidea` → `sanidad`; `universidad|universidades|universitat|universitats|unibertsitatea|educacion|educacio|ensenanza` → `educacion`.
  3. **Un único** código de actividad → su sector: 1 `administracion_general`, 2 `defensa`, 3 `seguridad`, 4 `economia`, 5 `medio_ambiente`, 6 `vivienda`, 7 `sanidad`, 8 `cultura`, 9 `educacion`, 10 `proteccion_social`, 101/105/108/109 `transporte`, 102/103/104/107 `energia`, 106 `correos`, 110 `agua`.
  4. Si no, `None`.
- [ ] **Step 4: Ver que pasan**, y `make lint typecheck`.
- [ ] **Step 5: Commit** — `feat(organos): deduce ministerio y sector de la jerarquía del organismo`

### Task 2: La tabla y su repositorio

**Files:**
- Create: `db/alembic/versions/v235_organo_adscripcion.py`, `db/repositories/organo_adscripcion.py`
- Modify: `db/sql_fragments.py`, `mcp_server/catalogo.py` (junto a `organos`, visible), y los generados con `python scripts/gen_mcp_grants.py` y `make schema-doc`
- Test: `tests/test_organo_adscripcion.py`

**Interfaces:**
- Produces:
  - `clave_adscripcion_sql(alias: str = "l") -> str` en `db/sql_fragments.py`: `COALESCE(l.organo_ref_fuente, CASE WHEN l.fuente = 'pscp' THEN 'pscp:' || l.organo_contratacion END)`. `NULL` en TED y RSS.
  - `FilaAdscripcion` (dataclass congelada): `clave: str`, `nombre: str`, `cadena: tuple[str, ...]`, `actividades: tuple[int, ...]`, `ministerio: str | None`, `sector: str | None`, `visto_en: str`.
  - `guardar(filas: Sequence[FilaAdscripcion]) -> int` (filas escritas), `claves_pendientes() -> set[str]` (claves de `licitaciones`, sin `AGR`, que no tienen fila), `todas() -> list[FilaAdscripcion]`, `vincular_organos() -> int`.

Tabla: `clave TEXT PRIMARY KEY`, `organo_id INTEGER NULL REFERENCES organos ON DELETE SET NULL` (con índice), `nombre TEXT NOT NULL`, `cadena TEXT[] NOT NULL`, `actividades SMALLINT[] NOT NULL`, `ministerio TEXT` (con índice), `sector TEXT` (con índice), `visto_en TEXT NOT NULL`, `updated_at TEXT NOT NULL`. RLS, `REVOKE` y política como en `v232_mcp_audit_log.py`. `downgrade` borra la tabla. `organo_id` sirve para que TED herede el dato en la entrega 2.

- [ ] **Step 1: Escribir los tests** (fixture `tmp_db`; `_fila(**cambios)` construye una `FilaAdscripcion` con clave `10000380051262`)

```python
def test_guardar_dos_veces_no_cambia_nada(tmp_db):
    assert repo.guardar([_fila()]) == 1
    assert repo.guardar([_fila()]) == 0
    assert repo.todas() == [_fila()]

def test_un_anuncio_mas_viejo_no_pisa_al_nuevo(tmp_db):
    repo.guardar([_fila(visto_en="2026-12-01T00:00:00+01:00", cadena=("Nuevo",))])
    repo.guardar([_fila(visto_en="2025-01-01T00:00:00+01:00", cadena=("Viejo",))])
    assert repo.todas()[0].cadena == ("Nuevo",)

def test_pendientes_son_las_claves_del_corpus_sin_fila(tmp_db):
    # placsp con ref "A" (ya guardada) y "B"; pscp sin ref y órgano «Ajuntament de Reus»;
    # ted sin ref; y una AGR con ref "C".
    assert repo.claves_pendientes() == {"B", "pscp:Ajuntament de Reus"}

def test_vincular_toma_el_organo_mas_frecuente_de_la_clave(tmp_db):
    # dos licitaciones de la clave con organo_id 1 y una con organo_id 2
    assert repo.vincular_organos() == 1
    assert repo.vincular_organos() == 0
```

- [ ] **Step 2: Ver que fallan.**
- [ ] **Step 3: Implementar.** `guardar` es un `INSERT … ON CONFLICT (clave) DO UPDATE` con `WHERE excluded.visto_en::timestamptz >= organo_adscripcion.visto_en::timestamptz AND (…) IS DISTINCT FROM (…)` sobre las columnas de contenido. `vincular_organos` solo rellena `organo_id IS NULL`.
- [ ] **Step 4: Migración arriba y abajo** en el Postgres local, y `python scripts/clasificar_migracion.py v235`. Expected: aditiva.
- [ ] **Step 5: Ver que pasan**, más `make gates` y `pytest tests/test_tablas_citadas_existen.py`.
- [ ] **Step 6: Commit** — `feat(db): tabla organo_adscripcion con la jerarquía de cada organismo`

### Task 3: PLACSP la guarda al ingerir

**Files:**
- Modify: `scraper/codice_parser.py`, `scraper/connectors/base.py` (`ParsedTender`, `_LoteDeIngesta`), `scraper/connectors/placsp.py` (`_PlacspParseCore.parse_entry_elem`), `scheduler/pipeline_pasos_impl.py` (`_run_organos_resolve`)
- Test: `tests/test_adscripcion_ingesta.py`

**Interfaces:**
- Consumes: Task 1 y Task 2.
- Produces: `adscripcion_de_entry(entry, clave: str) -> FilaAdscripcion | None` en `scraper/codice_parser.py`; `ParsedTender.adscripcion: FilaAdscripcion | None = None`.

- [ ] **Step 1: Escribir los tests**, con fixtures reales

```python
def test_lee_la_cadena_de_abajo_arriba_y_la_actividad():
    # tests/fixtures/placsp/09_deadline_hora_local.xml
    fila = adscripcion_de_entry(entry, "10000380051262")
    assert fila.cadena == (
        "Servicio de Gestión Económica", "Agencia Estatal de Administración Tributaria",
        "Secretaría de Estado de Hacienda", "Ministerio de Hacienda",
        "ADMINISTRACIÓN GENERAL DEL ESTADO", "Sector Público")
    assert (fila.actividades, fila.ministerio, fila.sector) == ((4,), "Ministerio de Hacienda", "economia")
    assert fila.visto_en == "2026-10-23T14:05:36.408+02:00"

def test_agregadas_trae_cadena_sin_actividad():
    # tests/fixtures/placsp_sindicaciones/agregadas_1044.atom, ID_OC_PLAT 24446_24448_25089
    assert fila.cadena == ("Ayuntamiento de Bilbao", "Área de Cultura y Gobernanza")
    assert fila.actividades == ()

def test_sin_cadena_ni_actividad_no_hay_fila(): ...          # assert … is None
def test_ingerir_un_anuncio_guarda_su_organismo(tmp_db): ... # run_connector + repo.todas()
def test_un_anuncio_posterior_sin_cadena_no_borra_la_guardada(tmp_db): ...
def test_si_falla_la_adscripcion_la_licitacion_se_guarda(tmp_db): ... # parchea repo.guardar con side_effect
```

- [ ] **Step 2: Ver que fallan.**
- [ ] **Step 3: Implementar.** Se baja por `cacext:ParentLocatedParty` anidado dentro de `cacext:LocatedContractingParty`; nombre en `cac:PartyName/cbc:Name`, espacios colapsados, nodos vacíos fuera; actividades en `cbc:ActivityCode`, sin repetir y en su orden; `visto_en` es el `atom:updated`. Sin cadena **y** sin actividad, o sin `atom:updated`, devuelve `None`. La clave es `lic.organo_ref_fuente` tras `acotar_por_organo`. `_LoteDeIngesta` acumula por clave quedándose con el `visto_en` mayor y guarda al final de `_flush_once`; si falla, `_contar_error("adscripcion")` y aviso, como `_persist_documentos`. `_run_organos_resolve` llama a `vincular_organos()` tras resolver.
- [ ] **Step 4: Ver que pasan**, más `pytest tests/test_codice_parser_golden.py tests/test_placsp_connector_parity.py tests/test_connectors_placsp_sindicaciones.py`.
- [ ] **Step 5: Commit** — `feat(ingesta): PLACSP guarda de quién depende cada organismo`

### Task 4: PSCP también

**Files:**
- Modify: `scraper/connectors/pscp.py`
- Test: `tests/test_connectors_pscp.py`

**Interfaces:**
- Produces: `adscripcion_de_registro(record: Mapping[str, object], visto_en: str) -> FilaAdscripcion | None`; `leer_organismos(session: requests.Session | None = None) -> list[FilaAdscripcion]`.

- [ ] **Step 1: Escribir los tests**

```python
def test_adscripcion_pscp():
    fila = adscripcion_de_registro({
        "nom_organ": "Institut Català de la Salut", "nom_departament_ens": "Departament de Salut",
        "nom_ambit": "Departaments i sector públic de la Generalitat de Catalunya"}, "2026-12-30T00:00:00+00:00")
    assert fila.clave == "pscp:Institut Català de la Salut"
    assert fila.cadena == ("Departament de Salut", "Departaments i sector públic de la Generalitat de Catalunya")
    assert fila.sector == "sanidad"

def test_adscripcion_pscp_sin_departamento():  # solo nom_ambit → cadena de un nodo
def test_adscripcion_pscp_sin_nom_organ_devuelve_none():
def test_parse_lleva_la_adscripcion():         # _pscp_record() → parsed.adscripcion.clave
def test_leer_organismos_pide_una_consulta_agrupada():
    # sesión falsa: params == {"$select": "nom_organ,nom_departament_ens,nom_ambit",
    #   "$group": "nom_organ,nom_departament_ens,nom_ambit", "$limit": "50000"}
def test_leer_organismos_se_queda_con_la_fila_que_trae_departamento():
    # dos filas del mismo nom_organ, una sin nom_departament_ens
```

- [ ] **Step 2: Ver que fallan.**
- [ ] **Step 3: Implementar.** `leer_organismos` reutiliza el envío con reintento, el dominio, el dataset y el token del conector. En `parse`, `visto_en` es `lic.fecha_actualizacion_fuente` (sin ella no hay fila). La clave usa **el mismo texto** que se guarda en `organo_contratacion`: si no salió de `nom_organ`, no hay fila.
- [ ] **Step 4: Ver que pasan.** `pytest tests/test_connectors_pscp.py`
- [ ] **Step 5: Commit** — `feat(ingesta): PSCP guarda departamento y ámbito de cada organismo`

### Task 5: El histórico, solo y de noche

**Files:**
- Create: `scraper/reproceso_adscripcion.py`
- Modify: `scheduler/reprocesos.py`, `.github/workflows/reprocesos.yml` (opción `adscripcion-organos` al final de la lista)
- Test: `tests/test_reproceso_adscripcion.py`

**Interfaces:**
- Consumes: `repo.claves_pendientes`, `repo.guardar`, `repo.todas`, `adscripcion_de_entry`, `leer_organismos`.
- Produces: `recalcular() -> int` (vuelve a aplicar la regla a las filas guardadas), `completar_pscp() -> int`, `completar_mes(mes: str) -> Resumen` con `Resumen(pendientes: int, escritas: int)`.

El reproceso `adscripcion-organos` se registra con `version=1, hecha_al_estrenar=0`: arranca solo la primera noche tras el despliegue. Trozos: cursor `""` → `recalcular()` y `completar_pscp()`, y deja como cursor el mes actual más uno; después, un mes por trozo **del más nuevo al más viejo**, leyendo los dos ZIP (643 y 1044). Termina cuando no quedan pendientes de PLACSP o pasa de `2025-01`. No necesita que nadie lo lance y se puede repetir con `--rehacer`.

- [ ] **Step 1: Escribir los tests** (con `download_month` e `iter_xml_files` parcheados sobre fixtures)

```python
def test_sin_pendientes_no_descarga_nada(tmp_db): ...
def test_solo_guarda_organismos_que_ya_estan_en_el_corpus(tmp_db): ...
def test_dentro_de_un_mes_gana_el_anuncio_mas_reciente(tmp_db): ...
def test_un_mes_sin_publicar_se_salta(tmp_db): ...          # download_month → None: sigue
def test_un_zip_caido_conserva_el_cursor(tmp_db): ...       # ConnectionError: se reintenta ese mes
def test_repetir_el_mes_no_escribe(tmp_db): ...             # escritas == 0
def test_recalcular_corrige_una_fila_con_regla_vieja(tmp_db): ...  # sector "x" → "sanidad"
```

- [ ] **Step 2: Ver que fallan.**
- [ ] **Step 3: Implementar.** Sin parsear la licitación: por entry, primero `identificador_organo(entry, esquemas=…)` y solo si está pendiente, `adscripcion_de_entry`. `recalcular` conserva el `visto_en` de cada fila. Regla del registro: `services.organos_adscripcion:ministerio_de`, `services.organos_adscripcion:sector_de`, `scraper.codice_parser:adscripcion_de_entry`; la huella la da `huella_de`.
- [ ] **Step 4: Ver que pasan**, más `pytest tests/test_unit_reprocesos.py tests/test_reprocesos.py`.
- [ ] **Step 5: Commit** — `feat(reprocesos): completa la jerarquía de los organismos ya guardados`

### Task 6: Documentar, revisar y dejar la medida

**Files:**
- Modify: `docs/adr/ADR-032-semantica-del-importe-y-maestro-de-organos.md` (addendum)
- Create: `scripts/medir_adscripcion.py` (solo lectura) y `cobertura() -> list[Cobertura]` en el repositorio

- [ ] **Step 1: Test de `cobertura()`**: por fuente, contratos con clave, con cadena, con ministerio y con sector; dos licitaciones y una fila de adscripción dan `(2, 1, 1, 1)`.
- [ ] **Step 2: Implementar** la consulta y el script, que imprime esa tabla y el ministerio de INTA e ISDEFE.
- [ ] **Step 3: Addendum del ADR-032**: qué se guarda, por qué la clave es la de la fuente y no `organo_id` (543 organismos del maestro juntan varios identificadores), y que un organismo con varias actividades sin cadena queda sin sector.
- [ ] **Step 4: Controles**: `make lint typecheck test-unit gates check-layers check-agent-docs`, `make diff-cover`.
- [ ] **Step 5: Subagente `revisor`** sobre el rango; verificar y aplicar sus hallazgos.
- [ ] **Step 6: Commit y push.**

**Cierra la entrega, ya en producción** (lectura con `scripts/medir_adscripcion.py`):
al menos el 95 % de los contratos de PLACSP y el 95 % de los de PSCP con cadena;
INTA e ISDEFE en «Ministerio de Defensa»; y «SAP en sanidad», con el sector de la
fuente, al menos 115 de los 128 contratos de la lista hecha a mano. Si no llega,
se corrige la regla antes de empezar la entrega 2.
