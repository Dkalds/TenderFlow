"""Tests de la auditoría de verdad del dato (``scripts/audit_domain_truth.py``).

La auditoría se escribió para medir cuatro defectos de dominio y hasta ahora
solo se ejecutaba a mano, sin ninguna prueba: nadie sabía si sus números eran
correctos. Al pasar a correr desatendida en un workflow programado, sus
umbrales deciden cuándo despertar a alguien, así que necesitan cobertura.

Estos tests siembran casos conocidos y verifican que la medición los reconoce
(no solo que la llamada no lanza).
"""

from __future__ import annotations

from typing import Any

from scripts.audit_domain_truth import (
    MAX_FECHAS_NO_ISO,
    MIN_LICITACIONES_PARA_EVALUAR,
    UMBRAL_BAJAS_EXCLUIDAS,
    UMBRAL_FOLLOWS_HUERFANOS,
    UMBRAL_UTE,
    evaluar,
)


def _insertar_licitacion(
    conn: Any,
    id_externo: str,
    *,
    fuente: str = "test",
    importe: float = 100000.0,
    fecha_limite: str | None = "2026-07-01",
) -> None:
    conn.execute(
        "INSERT INTO licitaciones (id_externo, titulo, organo_contratacion, importe, estado, "
        "fuente, analysis_universe, fecha_limite, fecha_extraccion) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            id_externo,
            f"Licitación {id_externo}",
            "Órgano de prueba",
            importe,
            "ADJ",
            fuente,
            "technology_observed",
            fecha_limite,
            "2026-06-01T00:00:00+00:00",
        ),
    )


def _insertar_adjudicacion(conn: Any, licitacion_id: str, nif: str, importe: float) -> None:
    conn.execute(
        "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
        "fecha_adjudicacion, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s)",
        (licitacion_id, f"Empresa {nif}", nif, importe, "2026-05-01", "2026-06-01T00:00:00+00:00"),
    )


def test_fecha_limite_gap_distingue_las_fuentes(tmp_db) -> None:
    """La sección (a) reporta el hueco por fuente, no un agregado global."""
    from db.domain_truth_audit import fecha_limite_gap_by_source

    db_mod, _ = tmp_db
    with db_mod.connect() as conn:
        for i in range(3):
            _insertar_licitacion(conn, f"CON-{i}", fuente="con_plazo", fecha_limite="2026-07-01")
        for i in range(2):
            _insertar_licitacion(conn, f"SIN-{i}", fuente="sin_plazo", fecha_limite=None)

    por_fuente = {fila["fuente"]: fila for fila in fecha_limite_gap_by_source()}

    assert por_fuente["con_plazo"]["sin_fecha_limite"] == 0
    assert float(por_fuente["con_plazo"]["pct_sin_fecha_limite"]) == 0.0
    assert por_fuente["sin_plazo"]["sin_fecha_limite"] == 2
    assert float(por_fuente["sin_plazo"]["pct_sin_fecha_limite"]) == 100.0


def test_ute_candidatas_cuenta_filas_y_proporcion(tmp_db) -> None:
    """La sección (c) detecta el grupo con dos NIF y lo expresa como % del total."""
    from db.domain_truth_audit import ute_candidate_stats

    db_mod, _ = tmp_db
    with db_mod.connect() as conn:
        _insertar_licitacion(conn, "LIC-UTE")
        _insertar_licitacion(conn, "LIC-NORMAL")
        # Misma licitación, misma fecha, mismo importe, dos NIF: una UTE
        # expandida en dos filas con el importe repetido entero.
        _insertar_adjudicacion(conn, "LIC-UTE", "A11111111", 50000.0)
        _insertar_adjudicacion(conn, "LIC-UTE", "B22222222", 50000.0)
        # Adjudicación normal: no debe contarse.
        _insertar_adjudicacion(conn, "LIC-NORMAL", "C33333333", 70000.0)

    stats = ute_candidate_stats()

    assert stats["grupos_candidatos"] == 1
    assert stats["filas_afectadas"] == 2
    assert stats["total_filas"] == 3
    assert stats["pct_filas_afectadas"] == round(200.0 / 3, 2)
    assert stats["muestra"][0]["licitacion_id"] == "LIC-UTE"


def test_un_acuerdo_marco_no_cuenta_como_ute(tmp_db) -> None:
    """El mismo importe para cada admitida es como se publica un marco, no una UTE repartida."""
    from db.domain_truth_audit import ute_candidate_stats

    db_mod, _ = tmp_db
    casos = {
        # Lo dice la fuente.
        "MARCO": ("marco", 2),
        "BASADO": ("basado_marco", 2),
        # No lo dice, y son demasiadas empresas para una UTE.
        "MUCHAS": (None, 4),
        # Dice que no lo es: ni con cuatro.
        "UTE-GRANDE": ("ninguno", 4),
    }
    with db_mod.connect() as conn:
        for id_externo, (sistema, empresas) in casos.items():
            _insertar_licitacion(conn, id_externo)
            conn.execute(
                "UPDATE licitaciones SET sistema_contratacion = %s WHERE id_externo = %s",
                (sistema, id_externo),
            )
            for i in range(empresas):
                _insertar_adjudicacion(conn, id_externo, f"A1111111{i}", 50000.0)

    stats = ute_candidate_stats()

    # Un basado se adjudica como cualquier contrato: su repetición sí es sospechosa.
    assert {g["licitacion_id"] for g in stats["muestra"]} == {"BASADO", "UTE-GRANDE"}
    assert (stats["filas_afectadas"], stats["filas_de_marco"]) == (6, 6)


def test_se_vigila_cuantas_adjudicaciones_deja_fuera_la_baja(tmp_db) -> None:
    from services.verdad_dominio import _medir_baja

    db_mod, _ = tmp_db
    assert _medir_baja()["pct_excluidas"] is None

    with db_mod.connect() as conn:
        _insertar_licitacion(conn, "LIC-LOTES", importe=100000.0)
        _insertar_adjudicacion(conn, "LIC-LOTES", "A11111111", 45000.0)
        _insertar_adjudicacion(conn, "LIC-LOTES", "B22222222", 46000.0)
        for n in range(6):
            _insertar_licitacion(conn, f"ENTERA-{n}", importe=100000.0)
            _insertar_adjudicacion(conn, f"ENTERA-{n}", "C33333333", 80000.0)
        # Diez veces su presupuesto: no hay par del que decir nada.
        _insertar_licitacion(conn, "IMPOSIBLE", importe=8000.0)
        _insertar_adjudicacion(conn, "IMPOSIBLE", "C33333333", 80000.0)

    stats = _medir_baja()

    # Las dos parciales (54 y 55 % contra el total) no son la baja de nadie.
    assert float(stats["baja_media_pct"]) == 20
    assert (stats["n_excluidas"], stats["n_pares"], stats["n_adjudicaciones"]) == (2, 8, 9)
    [aviso] = evaluar({"baja": stats})
    assert aviso.startswith("baja: 25.0% de las adjudicaciones con presupuesto")

    # Si una fuente deja de decir el presupuesto, no queda ninguna: también avisa.
    with db_mod.connect() as conn:
        conn.execute("UPDATE licitaciones SET importe = NULL")
    assert _medir_baja()["pct_excluidas"] == 100.0


def test_los_negativos_sembrados_no_son_importes_sin_tipo(tmp_db) -> None:
    from db.domain_truth_audit import importe_sin_base_declarada
    from db.sql_fragments import UNIVERSO_NEGATIVOS_SEMBRADOS

    db_mod, _ = tmp_db
    with db_mod.connect() as conn:
        for id_externo, universo in (
            ("SEMBRADA", UNIVERSO_NEGATIVOS_SEMBRADOS),
            ("REAL", "technology_observed"),
            ("SIN-UNIVERSO", None),
        ):
            _insertar_licitacion(conn, id_externo)
            conn.execute(
                "UPDATE licitaciones SET analysis_universe = %s WHERE id_externo = %s",
                (universo, id_externo),
            )

    assert importe_sin_base_declarada(desde="2026-01-01")["sin_tipo"] == 2


# ── Umbrales: `evaluar()` es lógica pura sobre el dict de mediciones ─────────


def _datos(**secciones: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "fecha_limite": {"por_fuente": []},
        "multi_lote": {"disponible": False, "motivo": "sin ZIP"},
        "ute": {"pct_filas_afectadas": 0.0, "filas_afectadas": 0, "total_filas": 0},
        "baja": {"pct_excluidas": 0.0},
    }
    base.update(secciones)
    return base


def test_evaluar_no_reporta_nada_en_rango() -> None:
    assert evaluar(_datos()) == []


def test_json_con_alerta_deja_en_stdout_solo_el_json(monkeypatch, capsys) -> None:
    """El workflow mide una vez: ``--json --check --alert > fichero`` tiene que dar JSON válido.

    La medición real loguea (``pg_pool_created``, secciones fallidas) y structlog
    sin configurar escribe en stdout: el falso ``medir_todo`` loguea igual para
    que el test lo vea.
    """
    import json
    import logging
    import sys

    import structlog

    import scripts.audit_domain_truth as auditoria

    def _medir_logueando(_max_zips: int) -> dict[str, Any]:
        structlog.get_logger("test").warning("verdad_dominio_seccion_fallida")
        return _datos()

    # main() configura el logging global: se restaura al salir.
    config_previa = structlog.get_config()
    raiz = logging.getLogger()
    handlers_previos, nivel_previo = raiz.handlers[:], raiz.level
    structlog.reset_defaults()
    monkeypatch.setattr(auditoria, "medir_todo", _medir_logueando)
    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr(sys, "argv", ["audit_domain_truth.py", "--json", "--check", "--alert"])
    try:
        assert auditoria.main() == 0
    finally:
        structlog.configure(**config_previa)
        raiz.handlers[:] = handlers_previos
        raiz.setLevel(nivel_previo)

    salida = capsys.readouterr()
    assert json.loads(salida.out) == json.loads(json.dumps(_datos(), default=str))
    assert "verdad_dominio_seccion_fallida" in salida.err


def test_evaluar_detecta_fuente_sin_plazo() -> None:
    datos = _datos(
        fecha_limite={
            "por_fuente": [
                {
                    # C4.5: el umbral es POR FUENTE y sale del valor medido.
                    # `ted` está calibrado en 65,9 % (límite 72,49), así que 80
                    # es una regresión de verdad. Las fuentes calibradas cerca
                    # de 100 (`pscp`) tienen el límite topado y no pueden
                    # superarse: usarlas convertiría este test en uno que no
                    # puede fallar.
                    "fuente": "ted",
                    "total": MIN_LICITACIONES_PARA_EVALUAR + 1,
                    "sin_fecha_limite": MIN_LICITACIONES_PARA_EVALUAR,
                    "pct_sin_fecha_limite": 80.0,
                }
            ]
        }
    )
    violaciones = evaluar(datos)
    assert len(violaciones) == 1
    assert "ted" in violaciones[0]


def test_evaluar_ignora_fuentes_con_poco_volumen() -> None:
    """Una fuente con 4 licitaciones al 100% no dispara: el % no es señal."""
    datos = _datos(
        fecha_limite={
            "por_fuente": [
                {
                    "fuente": "regional_rss",
                    "total": MIN_LICITACIONES_PARA_EVALUAR - 1,
                    "sin_fecha_limite": MIN_LICITACIONES_PARA_EVALUAR - 1,
                    "pct_sin_fecha_limite": 100.0,
                }
            ]
        }
    )
    assert evaluar(datos) == []


def test_evaluar_detecta_ute_y_baja() -> None:
    datos = _datos(
        ute={
            "pct_filas_afectadas": UMBRAL_UTE.limite + 1,
            "filas_afectadas": 100,
            "total_filas": 500,
        },
        baja={"pct_excluidas": UMBRAL_BAJAS_EXCLUIDAS.limite + 1},
    )
    violaciones = evaluar(datos)
    assert len(violaciones) == 2
    assert any("UTE" in v for v in violaciones)
    assert any(v.startswith("baja:") for v in violaciones)


def test_evaluar_reporta_una_seccion_que_no_pudo_medirse() -> None:
    """Un error de medición es una violación: silenciarlo dejaría el gate verde
    justo cuando la auditoría dejó de funcionar."""
    violaciones = evaluar(_datos(ute={"error": "relation does not exist"}))
    assert len(violaciones) == 1
    assert "no pudo medirse" in violaciones[0]


def test_evaluar_no_dispara_por_la_seccion_de_zips() -> None:
    """(b) depende de que haya ZIP en disco; en un runner efímero no los hay y
    eso no puede convertirse en una alerta sobre el dato."""
    datos = _datos(multi_lote={"disponible": False, "motivo": "Sin ZIP cacheados en /data"})
    assert evaluar(datos) == []


# ── (f) Fechas no ISO ────────────────────────────────────────────────────────


def _fechas_iso(*columnas: tuple[str, str, int]) -> dict[str, Any]:
    """Sección (f) sintética: cada tupla es (tabla, columna, nº no ISO)."""
    return {
        "por_columna": [
            {
                "tabla": tabla,
                "columna": columna,
                "tiene_check": True,
                "total": 1000,
                "no_iso": no_iso,
                "pct_no_iso": round(100.0 * no_iso / 1000, 3),
            }
            for tabla, columna, no_iso in columnas
        ],
        "total_no_iso": sum(no_iso for _, _, no_iso in columnas),
    }


def test_evaluar_no_dispara_con_todas_las_fechas_iso() -> None:
    datos = _datos(fechas_iso=_fechas_iso(("licitaciones", "fecha_publicacion", 0)))
    assert evaluar(datos) == []


def test_evaluar_detecta_una_sola_fecha_no_iso() -> None:
    """El umbral es cero: una fila basta. Las escrituras nuevas ya no pueden
    producirlas, así que cualquier cuenta > 0 es histórico que solo encoge."""
    datos = _datos(fechas_iso=_fechas_iso(("licitaciones", "fecha_limite", 1)))
    violaciones = evaluar(datos)
    assert len(violaciones) == 1
    assert "fechas_iso" in violaciones[0]
    assert "licitaciones.fecha_limite=1" in violaciones[0]
    assert str(MAX_FECHAS_NO_ISO) in violaciones[0]


def test_evaluar_nombra_las_tres_peores_columnas() -> None:
    """El mensaje va a un email: si nombra las diez columnas no se lee. Nombra
    las tres con más filas y deja el total para el resto."""
    datos = _datos(
        fechas_iso=_fechas_iso(
            ("licitaciones", "fecha_publicacion", 5),
            ("licitaciones", "fecha_limite", 90),
            ("licitaciones", "fecha_inicio", 40),
            ("adjudicaciones", "fecha_adjudicacion", 70),
        )
    )
    violaciones = evaluar(datos)
    assert len(violaciones) == 1
    mensaje = violaciones[0]
    assert "205 fechas" in mensaje
    assert "licitaciones.fecha_limite=90" in mensaje
    assert "adjudicaciones.fecha_adjudicacion=70" in mensaje
    assert "licitaciones.fecha_inicio=40" in mensaje
    assert "fecha_publicacion" not in mensaje


def test_fechas_no_iso_ve_lo_que_el_CHECK_de_v59_no_protege(tmp_db) -> None:
    """`primera_extraccion` no tiene CHECK, así que es la única puerta por la
    que una fecha malformada puede entrar hoy. La sección (f) tiene que verla.

    Las seis columnas con CHECK no se pueden usar en este test: `v59` rechaza
    la escritura, que es justo lo que se quiere. Lo que `v59` NO hizo es
    validar el histórico —la restricción es `NOT VALID`—, y ese histórico es lo
    que esta medición cuenta en producción.
    """
    from db.domain_truth_audit import fechas_no_iso

    db_mod, _ = tmp_db
    with db_mod.connect() as conn:
        _insertar_licitacion(conn, "LIC-ISO-OK")
        _insertar_licitacion(conn, "LIC-ISO-MAL")
        conn.execute(
            "UPDATE licitaciones SET primera_extraccion = %s WHERE id_externo = %s",
            ("01/07/2026", "LIC-ISO-MAL"),
        )
        conn.execute(
            "UPDATE licitaciones SET primera_extraccion = %s WHERE id_externo = %s",
            ("2026-07-01T00:00:00+00:00", "LIC-ISO-OK"),
        )

    resultado = fechas_no_iso()
    por_columna = {(f["tabla"], f["columna"]): f for f in resultado["por_columna"]}
    assert por_columna[("licitaciones", "primera_extraccion")]["no_iso"] == 1
    assert por_columna[("licitaciones", "fecha_publicacion")]["no_iso"] == 0
    assert resultado["total_no_iso"] == 1
    # Un NULL no es una fecha malformada: eso lo mide la sección (a).
    assert por_columna[("licitaciones", "fecha_limite")]["no_iso"] == 0


def test_follows_huerfanos_cuenta_por_tipo_y_no_inventa_los_sin_maestro(tmp_db) -> None:
    """La sección (h) ve el seguimiento cuyo objetivo desapareció, por tipo.

    Un CPV no tiene tabla maestra: sale como «sin comprobar» (``None``), no como
    cero huérfanos, que sería afirmar una comprobación que no se hizo.
    """
    from db.domain_truth_audit import follows_huerfanos

    db_mod, _ = tmp_db
    with db_mod.connect() as conn:
        _insertar_licitacion(conn, "LIC-SEGUIDA")
        empresa_id = conn.execute(
            "INSERT INTO empresas (nif_canonico, nombre_canonico) "
            "VALUES ('B00000001', 'EMPRESA SEGUIDA') RETURNING empresa_id"
        ).fetchone()[0]
        for target_type, target_id in (
            ("licitacion", "LIC-SEGUIDA"),
            ("licitacion", "LIC-PURGADA"),
            ("empresa", str(empresa_id)),
            ("empresa", str(empresa_id + 1000)),
            ("empresa", "no-es-un-numero"),
            ("cpv", "72000000"),
        ):
            conn.execute(
                "INSERT INTO follows (user_key, target_type, target_id) VALUES (%s, %s, %s)",
                ("clave-test", target_type, target_id),
            )

    resultado = follows_huerfanos()

    por_tipo = {f["target_type"]: f for f in resultado["por_tipo"]}
    assert por_tipo["licitacion"] == {"target_type": "licitacion", "total": 2, "huerfanos": 1}
    assert por_tipo["empresa"] == {"target_type": "empresa", "total": 3, "huerfanos": 2}
    assert por_tipo["cpv"] == {"target_type": "cpv", "total": 1, "huerfanos": None}
    assert resultado["total_huerfanos"] == 3


def _follows(huerfanos: int) -> dict[str, Any]:
    return {
        "por_tipo": [
            {"target_type": "empresa", "total": 5, "huerfanos": huerfanos},
            {"target_type": "cpv", "total": 2, "huerfanos": None},
        ],
        "total_huerfanos": huerfanos,
    }


def test_evaluar_no_dispara_sin_follows_huerfanos() -> None:
    assert UMBRAL_FOLLOWS_HUERFANOS.limite == 0
    assert evaluar(_datos(follows_huerfanos=_follows(0))) == []


def test_evaluar_detecta_un_solo_follow_huerfano_con_su_desglose() -> None:
    violaciones = evaluar(_datos(follows_huerfanos=_follows(1)))

    assert violaciones == [
        "follows: 1 seguimientos apuntan a algo que no existe "
        "(empresa 1 de 5 · cpv sin comprobar (2)); umbral 0. "
        "O un borrado no arrastra sus seguimientos, o se siguió un objetivo "
        f"que nunca existió. {UMBRAL_FOLLOWS_HUERFANOS.consecuencia.frase}"
    ]
