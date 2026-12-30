# Reparaciones protegidas y separación de empresas: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que las fichas de empresa mezcladas se separen solas, de noche, con ensayo, comprobaciones y vuelta atrás, y que la cola de empresas dudosas se vacíe sin nadie.

**Architecture:** Unos triggers que solo actúan cuando la transacción lo pide anotan en `diario_reparaciones` cada fila creada, cambiada o borrada. `scheduler/reparacion_protegida.py` envuelve una operación por lotes de ids en un `trozo` de los que ya corre `scheduler/reprocesos.py`: cada lote se comprueba dentro de su transacción, y el diario permite deshacer los ya confirmados.

**Tech Stack:** Python 3.14, Postgres (triggers plpgsql), Alembic, GitHub Actions, pytest.

**Spec:** [diseño de operación sin intervención](../specs/2026-12-30-operacion-sin-intervencion-design.md), lote C, reparaciones 1 a 3. Las reparaciones 4 a 9 y los lotes A, B y D a H llevan su propio plan.

## Global Constraints

- Ensayo con el **1 %**; dos ensayos deshechos dejan la reparación **descartada**.
- El diario se vacía a los **30 días**, salvo las filas borradas sin datos personales.
- Cola de empresas: a los **30 días** sin decidir, separar.
- Tope por noche: **3.000 fichas**. Hay 13.263 (2026-12-30): el ensayo y cinco noches.
- Todo el SQL y toda conexión en `db/`. Sin `Any` ni `type: ignore` nuevos sin motivo.
- Los tests corren con `env -i PATH="$PWD/.venv/bin:$PATH" HOME="$HOME" ENV=dev python -m pytest …`.
- Skills antes de editar: `ponytail` (lite), `supabase-postgres-best-practices` en `db/`, `sqlalchemy-alembic-expert-best-practices-code-review` en `db/alembic/`.
- [dkalds/tenderflow#980](https://github.com/dkalds/tenderflow/pull/980) trae `v230` y `v231`. Si se fusiona antes, la migración de este plan se renumera a `v232`.

## Review Focus

1. Una persona corrige a mano una ficha entre la reparación y el deshacer: su cambio se queda (tarea 2).
2. Una sola ficha imposible en un lote de cien: las otras 99 se separan y esa queda apartada (tarea 4).
3. Se corta la conexión a mitad: no cuenta como ficha mala; se reintenta la noche siguiente (tarea 4).
4. Escrituras normales de la aplicación e ingesta: no dejan rastro en el diario ni cambian de resultado (tarea 1).
5. Un commit anterior a la migración corre de noche, o la migración aún no está: el workflow no escribe nada (tarea 5; ya lo cubre la elección de generación de ADR-041).

---

### Task 1: El diario

**Files:**
- Create: `db/alembic/versions/v230_diario_reparaciones.py`, `db/diario_reparaciones.py`
- Modify: `mcp_server/catalogo.py` (oculta: lleva nombres y NIF), `scripts/setup_pg_role_mcp.sql` (con `python scripts/gen_mcp_grants.py`), `scheduler/retention.py`, `config/settings_retencion.py`, `db/retention.py`, `docs/SECURITY.md` (con `scripts/gen_retention_doc.py`), `docs/database-schema.md` (generado)
- Test: `tests/test_diario_reparaciones.py`

**Interfaces — Produces:**

```python
@dataclass(frozen=True)
class Cambio:
    id: int
    tabla: str
    op: Literal["I", "U", "D"]
    antes: dict[str, object] | None
    despues: dict[str, object] | None

    def columnas(self) -> frozenset[str]: ...   # las que difieren en una "U"

def activar(conn: _PgConnAdapter, corrida: str) -> None: ...  # set_config('tenderflow.reparacion', corrida, true)
def cambios(conn: _PgConnAdapter) -> list[Cambio]: ...         # los de esta transacción, por id
```

Tabla `diario_reparaciones`: `id BIGINT` identidad y clave primaria, `corrida TEXT`, `tx BIGINT DEFAULT txid_current()`, `tabla TEXT`, `clave JSONB`, `op TEXT CHECK (op IN ('I','U','D'))`, `antes JSONB`, `despues JSONB`, `registrado_at TIMESTAMPTZ DEFAULT now()`, `deshecho_at TIMESTAMPTZ`. Índices `(corrida, id)` y `(tx)`. RLS y permisos como en `v217`, más la secuencia.

Función `anotar_reparacion()`, sin `SECURITY DEFINER`, con las columnas de la clave en `TG_ARGV`. Trigger `trg_anotar_reparacion`, `AFTER INSERT OR UPDATE OR DELETE … FOR EACH ROW WHEN (COALESCE(current_setting('tenderflow.reparacion', true), '') <> '')`, en `empresas`, `adjudicaciones`, `empresa_aliases`, `ute_miembros`, `empresa_review_queue`, `predicciones_retencion` y `predicciones_retencion_historico`.

- [ ] **Step 1: Tests que fallan**

```python
def test_sin_activar_no_anota_nada(tmp_db): ...
    # create_empresa + UPDATE + DELETE en connect(); SELECT count(*) FROM diario_reparaciones == 0

def test_activado_anota_alta_cambio_y_borrado(tmp_db): ...
    # en una transacción con activar(conn, "prueba:v1"):
    assert [(c.tabla, c.op) for c in cambios(conn)] == [("empresas", "I"), ("empresas", "U"), ("empresas", "D")]
    assert cambios(conn)[1].columnas() == {"nombre_canonico"}

def test_no_se_queda_activado_en_la_conexion_del_pool(tmp_db): ...
    # tras confirmar, otra escritura con connect() no anota

def test_la_purga_conserva_lo_borrado_sin_datos_personales(tmp_db): ...
    # cuatro filas de hace 31 días: D de licitaciones_history, D de empresa_aliases, U de empresas, I de empresas
    # purga aplicada: solo queda la D de licitaciones_history
```

- [ ] **Step 2:** `pytest tests/test_diario_reparaciones.py -q` → FAIL, no existe `db.diario_reparaciones`.
- [ ] **Step 3: Migración, módulo y retención.** Ajuste `RETENTION_DIARIO_REPARACIONES_DAYS: int = 30`, fila en `POLITICA_RETENCION` y `COLUMNA_FECHA["diario_reparaciones"] = "registrado_at"`. El filtro va donde `db/retention.py` ya filtra `jobs` y `domain_events`: se conserva `op = 'D'` si `tabla` no está en `TABLAS_PERSONALES = ("empresas", "adjudicaciones", "empresa_aliases", "ute_miembros", "empresa_review_queue")`, constante de `db/diario_reparaciones.py`.
- [ ] **Step 4:** Los tests nuevos, `tests/test_retention_*.py` y los del catálogo del MCP → PASS. `python scripts/clasificar_migracion.py v230` → **no aditiva** («cambia el comportamiento de la base»). Es lo esperado: ver «Entrega».
- [ ] **Step 5: Commit** `feat(datos): diario de reparaciones por fila`

### Task 2: Deshacer

**Files:** Modify `db/diario_reparaciones.py`; Test `tests/test_diario_reparaciones.py`

**Interfaces — Produces:**

```python
@dataclass(frozen=True)
class Deshecho:
    revertidas: int
    conservadas: int   # alguien las tocó después, o algo ajeno ya depende de ellas

def deshacer(corrida: str) -> Deshecho: ...
```

Del último cambio al primero, y marca `deshecho_at`. Una `U` devuelve solo las columnas que cambió, y solo si siguen valiendo lo que dejó la reparación. Una `D` se reinserta con `jsonb_populate_record` y `ON CONFLICT DO NOTHING`. Una `I` se borra si la fila sigue igual; una empresa, además, solo si nada la referencia ya. Las claves foráneas se leen de `pg_constraint`: varias llevan `ON DELETE CASCADE` y se llevarían seguimientos de usuarios. Las tablas salen de la lista cerrada de la migración, nunca del texto del diario sin comprobar.

- [ ] **Step 1: Tests que fallan**

```python
def test_deshacer_deja_las_tablas_como_estaban(tmp_db): ...
    # foto de las siete tablas; alta, cambio, borrado y traslado en dos transacciones de "prueba:v1"
    assert deshacer("prueba:v1").conservadas == 0
    assert foto() == antes

def test_deshacer_respeta_lo_que_alguien_cambio_despues(tmp_db): ...
    # la reparación cambia nif_canonico y nombre_canonico de A y B; una persona cambia el nombre de A
    assert deshacer("prueba:v1") == Deshecho(revertidas=1, conservadas=1)

def test_no_borra_una_empresa_creada_que_alguien_ya_sigue(tmp_db): ...
    # watchlist sobre la empresa creada: la empresa y el seguimiento siguen

def test_deshacer_dos_veces_no_hace_nada(tmp_db): ...
    assert deshacer("prueba:v1") == Deshecho(0, 0)   # la segunda
```

- [ ] **Step 2:** FAIL, no existe `deshacer`.
- [ ] **Step 3:** Implementarlo.
- [ ] **Step 4:** PASS.
- [ ] **Step 5: Commit** `feat(datos): deshacer una reparación desde el diario`

### Task 3: La separación, comprobable por lotes

**Files:** Modify `services/empresas_mezcladas.py`, `db/empresas_mezcladas.py`; Test `tests/test_empresas_dudosas_integration.py`

**Interfaces:**
- Consumes: `Cambio`, `cambios`.
- Produces, en `services/empresas_mezcladas.py`:

```python
def pendientes() -> list[int]: ...                                          # todas, por empresa_id
def separar_lote(conn: _PgConnAdapter, ids: list[int]) -> dict[str, int]: ...
def comprobar_lote(conn: _PgConnAdapter, ids: list[int], hechos: list[Cambio]) -> list[str]: ...
```

`separar_lote` es el `_separar_lote` actual sin el parámetro `aplicar`. `comprobar_lote` devuelve los motivos de rechazo; vacío es que está bien:

1. En `adjudicaciones` solo hay `U`, solo de `empresa_id`, y nunca a `NULL`. Así se conservan contratos e importes.
2. En `empresas` no hay `D`, y las `U` solo tocan `nif_canonico`, `es_ute`, `updated_at`.
3. Ninguna ficha del lote conserva un NIF de relleno, y volver a repartirla no saca a nadie.
4. Toda empresa creada tiene algún contrato o es socia de una UTE.

- [ ] **Step 1: Tests que fallan**

```python
def test_el_lote_separado_pasa_la_comprobacion(): ...
    # mezcla(); activar, separar_lote, comprobar_lote en una transacción
    assert motivos == []

@pytest.mark.parametrize("estropicio", [
    "UPDATE adjudicaciones SET importe_adjudicado = 1",
    "UPDATE adjudicaciones SET empresa_id = NULL",
    "DELETE FROM adjudicaciones WHERE licitacion_id = 'L4'",
    "INSERT INTO empresas (nombre_canonico, es_ute, created_at, updated_at) VALUES ('Nadie', 0, '2026-01-01', '2026-01-01')",
])
def test_la_comprobacion_ve_cada_estropicio(estropicio): ...
    assert len(motivos) >= 1
```

- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implementar. Los tests existentes que llaman a `separar_empresas_mezcladas(aplicar=True)` pasan a un ayudante del propio test que recorre `pendientes()`. Sus aserciones no cambian, salvo `test_el_recuento_no_escribe`, que comprueba que `pendientes()` cuenta 1 y no escribe.
- [ ] **Step 4:** El fichero entero → PASS.
- [ ] **Step 5: Commit** `refactor(empresas): separación por lotes con comprobación propia`

### Task 4: El motor protegido

**Files:**
- Create: `scheduler/reparacion_protegida.py`
- Modify: `scheduler/reprocesos.py` (`Avance.pausa: bool = False`; con `pausa`, `correr` guarda el cursor y pasa al siguiente reproceso), `db/registros_mantenimiento.py` (`REPARACION: Final = "reparacion"`, `leer(tipo, periodo) -> Registro | None`)
- Test: `tests/test_reparacion_protegida.py`

**Interfaces:**
- Consumes: `activar`, `cambios`, `deshacer`.
- Produces:

```python
@dataclass(frozen=True)
class Protegida:
    nombre: str
    version: int
    pendientes: Callable[[], list[int]]
    aplicar: Callable[[_PgConnAdapter, list[int]], dict[str, int]]
    comprobar: Callable[[_PgConnAdapter, list[int], list[Cambio]], list[str]]
    lote: int = 100
    tope_noche: int = 3000

    def trozo(self, cursor: str) -> Avance: ...

@dataclass
class Estado:                       # `datos` de registros_mantenimiento, periodo "<nombre>:v<version>"
    contadas: int
    hechas: int = 0
    ensayada: bool = False
    ensayos_fallidos: int = 0
    descartada: bool = False
    dia: str = ""                   # AAAA-MM-DD en UTC
    hechas_hoy: int = 0
    apartadas: dict[str, int] = field(default_factory=dict)   # id → intentos
```

Reglas de un `trozo`:

- El primero cuenta y guarda `contadas`. Con cero, termina.
- Cada lote es una transacción: `activar`, `aplicar`, `cambios`, `comprobar`. Con motivos lanza `ComprobacionFallida` y no queda nada escrito.
- Si el lote falla, se repite **id a id**. El que falla solo pasa a `apartadas` con un intento; al acabar los demás se prueba otra vez, otra noche, y con dos intentos ya no se toca.
- `psycopg.OperationalError` no cuenta como ficha mala y sube a `correr`, salvo `QueryCanceled`, que sí: es la ficha que no cabe en el tiempo.
- La primera noche solo procesa `ceil(contadas * 0.01)` y pausa. Si más del 10 % acabó en `apartadas`, `deshacer(corrida)`, `ensayos_fallidos += 1` y vuelta a empezar la noche siguiente; con dos, `descartada = True`, un aviso `WARNING` y termina.
- Las demás noches paran en `tope_noche`.
- `corrida` es `"<nombre>:v<version>"`, y con `ensayos_fallidos` 1 lleva `":2"` detrás.

- [ ] **Step 1: Tests que fallan** (con una operación de juguete sobre `empresas` y el día inyectado)

```python
def test_la_primera_noche_solo_ensaya_el_uno_por_ciento(bd): ...      # 250 pendientes → 3 hechas y pausa
def test_despues_respeta_el_tope_por_noche(bd): ...                    # tope 100 → 103 y luego 203
def test_un_lote_malo_no_deja_nada_y_solo_aparta_al_culpable(bd): ...  # 99 hechas, apartadas == {"7": 1}
def test_la_apartada_se_reintenta_una_vez_y_se_deja(bd): ...           # {"7": 2}, terminado
def test_un_corte_de_conexion_no_aparta_a_nadie(bd): ...               # sube OperationalError, apartadas == {}
def test_dos_ensayos_malos_la_descartan_y_deshacen(bd): ...            # tablas como al principio, descartada, un notify
def test_rehacer_empieza_de_cero(bd): ...                              # cursor "" con estado terminado → estado nuevo
```

- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** PASS, junto con `tests/test_reprocesos.py`.
- [ ] **Step 5: Commit** `feat(scheduler): reparaciones con ensayo, tope por noche y vuelta atrás`

### Task 5: Encenderlo: separar, enlazar y vaciar la cola

**Files:**
- Modify: `scheduler/reprocesos.py`, `services/empresas_dudosas.py`, `scheduler/pipeline_pasos_impl.py`, `.github/workflows/reprocesos.yml`, `.github/workflows/operaciones-datos.yml`
- Delete: `scripts/separar_empresas_mezcladas.py` y su operación en `operaciones-datos.yml`
- Test: `tests/test_unit_reprocesos.py`, `tests/test_reprocesos.py`, `tests/test_empresas_dudosas_integration.py`

**Interfaces — Produces:**

- `Reproceso.despues_de: str = ""`: no corre mientras el nombrado siga pendiente. En `REPROCESOS`, `separar-empresas` (versión 1, `hecha_al_estrenar=0`, regla `services.empresas_mezcladas:repartir`) va antes de `empresas`, que sube a versión 2 con `despues_de="separar-empresas"`.
- `terminado(nombre: str) -> bool` en `scheduler/reprocesos.py`.
- `resolver_cola(*, presupuesto_s: float | None = 60.0, separar_tras: timedelta | None = None)`. Una fila en espera más vieja que `separar_tras` se separa con la regla `mezcla_sin_separar`.
- `_run_empresas_dudosas_resolve` pasa `timedelta(days=30)` **solo si** `terminado("separar-empresas")`. La cola espera desde el 2026-10-06: sin esa condición se separarían las 93 antes de arreglar su ficha.

- [ ] **Step 1: Tests que fallan**

```python
def test_empresas_espera_a_que_acabe_la_separacion(bd): ...
    # separar-empresas en pausa → "empresas" no llama a su trozo; terminada → sí

def test_de_punta_a_punta_la_mezcla_acaba_separada_y_la_cola_vacia(bd): ...
    # mezcla() + encolar(MARCOS…); correr(REPROCESOS de empresas) las noches que hagan falta; resolver_cola()
    assert pendientes() == [] and list_reviews() == []

def test_la_cola_no_caduca_antes_de_terminar_la_separacion(bd): ...    # fila de hace 60 días: en_espera == 1
def test_a_los_30_dias_sin_decidir_se_separa(bd): ...                  # decisiones() == [("rejected", "auto:mezcla_sin_separar")]
```

- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implementar. En `reprocesos.yml` se añade `separar-empresas` a `rehacer` y una entrada nueva `deshacer` con las mismas opciones, que llama a `python -m scheduler.reprocesos --deshacer <nombre>`. Es la salida si un defecto se ve semanas después; en marcha normal no la usa nadie.
- [ ] **Step 4:** Los tres ficheros → PASS; `python -m scheduler.reprocesos --huellas` coincide con lo escrito.
- [ ] **Step 5: Commit** `feat(empresas): las fichas mezcladas se separan solas`

### Task 6: Que se vea, y los documentos

**Files:**
- Create: `docs/adr/ADR-043-reparaciones-sin-ok-previo.md`
- Modify: `scheduler/jobs/informe_mensual.py`, `docs/runbooks/{empresas-dudosas,reprocesos}.md`, `docs/IMPROVEMENT_BACKLOG.md`, `docs/adr/README.md` y `docs/STATUS.md` (generados)
- Test: `tests/test_mantenimiento_mensual.py`

- [ ] **Step 1: Test que falla**

```python
def test_el_informe_cuenta_lo_que_no_se_pudo_reparar(...): ...
    # un Estado con dos apartadas de dos intentos
    assert metrica("reparaciones_apartadas").valor == 2
    assert metrica("reparaciones_apartadas").nota == "separar-empresas:v1: 2 de 13263"
```

- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Una fuente más en `medir`: «Filas que una reparación no pudo arreglar», sin objetivo.
- [ ] **Step 4:** PASS.
- [ ] **Step 5: Documentos.** El ADR recoge la decisión del propietario del 2026-12-30: una reparación masiva se aplica sin OK previo si está protegida, con las reglas de la tarea 4. El runbook de empresas pierde «Una sola vez» y gana cómo mirar el estado y cómo deshacer. En el backlog, la línea del propietario desaparece y el **Estado actual** se reescribe.
- [ ] **Step 6: Cierre.** `make lint typecheck test-unit gates check-agent-docs`, los tests de integración tocados y `make diff-cover`. Después, el subagente `revisor` con el rango del diff.
- [ ] **Step 7: Commit** `docs: reparaciones sin OK previo (ADR-043)`

## Entrega

La migración crea triggers sobre tablas en uso, y la entrega automática se para ante eso. **Hay que lanzar `migrate.yml` una vez** tras fusionar; mientras tanto producción sigue con el código anterior. El lote G quita ese paso.

Después, sin nadie: esa noche el ensayo (133 fichas), cinco noches más de separación, luego el enlace de las 104 adjudicaciones sin empresa, y la cola en la primera pasada de ingesta posterior.

## Fuera de este plan

- El aviso «no confirmado» en la ficha de las empresas apartadas: solo si queda alguna al terminar, y entonces antes de cerrar el lote C.
- Las reparaciones 4 a 9: reutilizan este motor.
