"""``agrupadas`` de db/repositories/csp_violations.py contra Postgres.

Lo que el test unitario de la ruta no puede ver: que el SQL agrupa por
directiva y por esquema+host, que deja ``inline``/``eval``/``data`` tal cual,
que la ventana corta por ``created_at`` y que el ejemplo pierde la query.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from db.repositories.csp_violations import agrupadas


def _iso(dias_atras: float) -> str:
    return (datetime.now(UTC) - timedelta(days=dias_atras)).isoformat()


def test_agrupa_por_directiva_y_origen_dentro_de_la_ventana(db) -> None:
    filas = [
        # (blocked_uri, violated_directive, document_uri, hace_dias)
        ("https://www.youtube.com/embed/abc?x=1", "frame-src", "https://app.test/a?token=s", 1),
        ("https://www.youtube.com/embed/def", "frame-src 'self'", "https://app.test/a#f", 2),
        ("https://www.youtube.com/embed/ghi", "frame-src", "https://app.test/b", 3),
        ("inline", "script-src-elem", "https://app.test/c", 1),
        ("data:image/png;base64,AAAA", "img-src", "https://app.test/c", 1),
        ("", "", "", 1),
        # Fuera de la ventana de 30 días: no cuenta.
        ("https://viejo.example/x.js", "script-src", "https://app.test/d", 40),
    ]
    with db.connect() as c:
        for blocked, directiva, documento, hace in filas:
            c.execute(
                "INSERT INTO csp_violations "
                "(blocked_uri, violated_directive, document_uri, source_file, created_at) "
                "VALUES (%s, %s, %s, '', %s)",
                (blocked, directiva, documento, _iso(hace)),
            )

    primera, *resto = agrupadas(desde=_iso(30))
    assert (primera["directiva"], primera["origen"], primera["veces"]) == (
        "frame-src",
        "https://www.youtube.com",
        3,
    )
    assert primera["documento_ejemplo"] in {"https://app.test/a", "https://app.test/b"}
    assert {(f["directiva"], f["origen"]) for f in resto} == {
        ("script-src-elem", "inline"),
        ("img-src", "data:"),
        ("(vacío)", "(vacío)"),
    }

    assert agrupadas(desde=_iso(30), limit=1) == [primera]
    ampliada = {(f["directiva"], f["origen"]) for f in agrupadas(desde=_iso(60))}
    assert ("script-src", "https://viejo.example") in ampliada
