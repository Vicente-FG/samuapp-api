"""Pruebas de la composicion del correo al despachador (HU-04)."""

from __future__ import annotations

from datetime import UTC, datetime

from adapters.mail.plantilla import componer_correo

REGISTRO = {
    "prediction_id": "pr_ABC12345",
    "output": {
        "pFatal": 0.4409,
        "victimasGravesPred": 0.45,
        "nivelAlerta": "ALERTA_HOSPITAL",
    },
    "recomendacion": {
        "ambulancias": 3,
        "paramedico": True,
        "helicoptero": False,
        "alertaHospital": True,
        "fundamento": "P(fatal) 44,1 %.",
    },
    "input": {
        "data": {
            "fecha": "2026-11-20",
            "hora": 3,
            "comuna": "Colchane",
            "region": "Tarapaca",
            "urbano": False,
            "involucrados": [{"sexo": "M", "edad": 34, "tipo": "Camioneta"}],
        }
    },
    "model_version": "lgb_es_fatal_1_26M@2026-08-22",
    "artifact_version": "encodings@2026-08-22",
    "code_version": "local",
    "mode": "modelo",
    "trace_id": "traza-123",
    "created_at": "2026-12-01T12:00:00Z",
}


def _correo():
    """Compone el correo con un registro de ejemplo."""
    return componer_correo(
        REGISTRO,
        usuario_uid="operador1",
        usuario_nombre="Operadora Demo",
        usuario_rol="operador",
        enviado_en=datetime(2026, 12, 1, 12, 30, tzinfo=UTC),
        destino="moiselias7@gmail.com",
        remitente="SAMUAPP <no-reply@samuapp.cl>",
    )


def test_el_correo_incluye_los_datos_de_la_prediccion() -> None:
    """El texto trae probabilidad, victimas, alerta y recursos."""
    texto = _correo().texto

    assert "pr_ABC12345" in texto
    assert "44,1 %" in texto
    assert "0,45" in texto
    assert "ALERTA_HOSPITAL" in texto
    assert "Ambulancias: 3" in texto
    assert "Paramedico: Si" in texto
    assert "Helicoptero: No" in texto


def test_el_correo_incluye_usuario_timestamp_y_trazabilidad() -> None:
    """El texto trae el usuario, la marca de tiempo y la version del modelo."""
    enviado_en = datetime(2026, 12, 1, 12, 30, tzinfo=UTC)
    correo = componer_correo(
        REGISTRO,
        usuario_uid="operador1",
        usuario_nombre="Operadora Demo",
        usuario_rol="operador",
        enviado_en=enviado_en,
        destino="moiselias7@gmail.com",
        remitente="SAMUAPP <no-reply@samuapp.cl>",
        compartido_por_uid="supervisor1",
        compartido_por_rol="supervisor",
    )
    texto = correo.texto

    assert "Operadora Demo" in texto
    assert "operador1" in texto
    assert "Compartido por: supervisor1" in texto
    assert enviado_en.astimezone().isoformat(timespec="seconds") in texto
    assert "lgb_es_fatal_1_26M@2026-08-22" in texto
    assert "encodings@2026-08-22" in texto
    assert "traza-123" in texto


def test_el_html_escapa_el_texto_libre() -> None:
    """Un nombre con marcado no inyecta HTML en el cuerpo."""
    registro = dict(REGISTRO)
    registro["input"] = {
        "data": {**REGISTRO["input"]["data"], "comuna": "<script>alert(1)</script>"}
    }

    correo = componer_correo(
        registro,
        usuario_uid="<b>uid</b>",
        usuario_nombre="<i>Nombre</i>",
        usuario_rol="operador",
        enviado_en=datetime(2026, 12, 1, 12, 30, tzinfo=UTC),
        destino="moiselias7@gmail.com",
        remitente="SAMUAPP <no-reply@samuapp.cl>",
    )

    assert "<script>alert(1)</script>" not in correo.html
    assert "&lt;script&gt;" in correo.html
    assert "<i>Nombre</i>" not in correo.html
    assert "&lt;i&gt;Nombre&lt;/i&gt;" in correo.html


def test_el_asunto_no_admite_saltos_de_linea() -> None:
    """El asunto se aplana para evitar inyeccion de cabeceras."""
    correo = componer_correo(
        {**REGISTRO, "prediction_id": "pr_X\r\nBcc: otro@example.com"},
        usuario_uid="operador1",
        usuario_nombre="Operadora",
        usuario_rol="operador",
        enviado_en=datetime(2026, 12, 1, 12, 30, tzinfo=UTC),
        destino="moiselias7@gmail.com",
        remitente="SAMUAPP <no-reply@samuapp.cl>",
    )

    assert "\r" not in correo.asunto
    assert "\n" not in correo.asunto
    assert "Bcc: otro@example.com" in correo.asunto
