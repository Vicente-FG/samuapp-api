"""Composicion del correo de comparticion al despachador (HU-04).

El correo incluye, como exige la historia de usuario:

* datos de la prediccion: probabilidad de fatalidad, victimas graves, nivel de
  alerta y resumen de recursos;
* datos del usuario que solicito la prediccion (nombre e identificador);
* fecha y hora exacta del envio;
* trazabilidad: version del modelo, version de artefactos, modo, `trace_id` y
  el identificador de la prediccion.

Se genera una version en texto plano y otra en HTML. Todo valor dinamico se
escapa en el HTML para que un texto libre del formulario no pueda inyectar
marcado.
"""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any, Mapping

from adapters.mail.correo import MensajeCorreo

__all__ = ["componer_correo"]

#: Texto que se muestra cuando un dato no viene en el registro.
NO_INFORMADO = "No informado"


def _porcentaje(valor: object) -> str:
    """Formatea una probabilidad [0, 1] como porcentaje chileno."""
    try:
        numero = float(valor)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return NO_INFORMADO
    return f"{numero * 100:.1f} %".replace(".", ",")


def _decimal(valor: object, decimales: int = 2) -> str:
    """Formatea un numero con coma decimal."""
    try:
        numero = float(valor)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return NO_INFORMADO
    return f"{numero:.{decimales}f}".replace(".", ",")


def _si_no(valor: object) -> str:
    """Traduce un booleano a texto legible."""
    return "Si" if bool(valor) else "No"


def _texto(valor: object) -> str:
    """Normaliza un valor opcional a texto."""
    if valor is None or valor == "":
        return NO_INFORMADO
    return str(valor)


def _limpiar_asunto(texto: str) -> str:
    """Evita saltos de linea en la cabecera Subject."""
    return " ".join(texto.replace("\r", " ").replace("\n", " ").split())


def componer_correo(
    registro: Mapping[str, Any],
    *,
    usuario_uid: str,
    usuario_nombre: str,
    usuario_rol: str,
    enviado_en: datetime,
    destino: str,
    remitente: str,
    prefijo_asunto: str = "SAMUAPP",
    compartido_por_uid: str | None = None,
    compartido_por_rol: str | None = None,
) -> MensajeCorreo:
    """Construye el correo de comparticion a partir de una prediccion guardada.

    `registro` es la fila que devuelve `PredictionStore.obtener`: incluye
    `input`, `output`, `recomendacion`, versiones, modo y `trace_id`.

    `usuario_*` describe a quien **solicito** la prediccion (el propietario del
    registro). `compartido_por_*` identifica a quien pulsa el boton cuando es
    otra persona (por ejemplo, un supervisor): queda como dato de auditoria.
    """
    prediccion_id = _texto(registro.get("prediction_id"))
    salida = registro.get("output") or {}
    recomendacion = registro.get("recomendacion") or {}
    entrada = (registro.get("input") or {}).get("data") or {}

    p_fatal = _porcentaje(salida.get("pFatal"))
    victimas = _decimal(salida.get("victimasGravesPred"))
    nivel = _texto(salida.get("nivelAlerta"))
    ambulancias = _texto(recomendacion.get("ambulancias"))
    paramedico = _si_no(recomendacion.get("paramedico"))
    helicoptero = _si_no(recomendacion.get("helicoptero"))
    alerta_hospital = _si_no(recomendacion.get("alertaHospital"))
    fundamento = _texto(recomendacion.get("fundamento"))

    fecha_siniestro = _texto(entrada.get("fecha"))
    hora_siniestro = _texto(entrada.get("hora"))
    comuna = _texto(entrada.get("comuna"))
    region = _texto(entrada.get("region"))
    urbano = _si_no(entrada.get("urbano"))

    modelo = _texto(registro.get("model_version"))
    artefactos = _texto(registro.get("artifact_version"))
    codigo = _texto(registro.get("code_version"))
    modo = _texto(registro.get("mode"))
    trace_id = _texto(registro.get("trace_id"))
    registrada_en = _texto(registro.get("created_at"))
    enviado_iso = enviado_en.astimezone().isoformat(timespec="seconds")

    asunto = _limpiar_asunto(
        f"{prefijo_asunto} - Prediccion {prediccion_id} - {nivel}"
    )

    lineas = [
        "SAMUAPP - Comparticion de prediccion con el despachador",
        "",
        f"Prediccion: {prediccion_id}",
        f"Nivel de alerta: {nivel}",
        "",
        "RESULTADO DEL MODELO",
        f"- Probabilidad de fatalidad: {p_fatal}",
        f"- Victimas graves estimadas: {victimas}",
        f"- Nivel de alerta: {nivel}",
        "",
        "RECURSOS RECOMENDADOS",
        f"- Ambulancias: {ambulancias}",
        f"- Paramedico: {paramedico}",
        f"- Helicoptero: {helicoptero}",
        f"- Alerta hospitalaria: {alerta_hospital}",
        f"- Fundamento: {fundamento}",
        "",
        "SINIESTRO REGISTRADO",
        f"- Fecha: {fecha_siniestro}",
        f"- Hora: {hora_siniestro}",
        f"- Comuna: {comuna}",
        f"- Region: {region}",
        f"- Caracteristica: {'Urbano' if entrada.get('urbano') else 'Rural'} ({urbano})",
        "",
        "SOLICITADA POR",
        f"- Nombre: {_texto(usuario_nombre)}",
        f"- Identificador: {_texto(usuario_uid)}",
        f"- Rol: {_texto(usuario_rol)}",
        f"- Fecha y hora del envio: {enviado_iso}",
    ]
    if compartido_por_uid:
        lineas.extend(
            [
                f"- Compartido por: {_texto(compartido_por_uid)}",
                f"- Rol de quien comparte: {_texto(compartido_por_rol)}",
            ]
        )
    lineas.extend(
        [
            "",
            "TRAZABILIDAD",
            f"- ID de la prediccion: {prediccion_id}",
            f"- Version del modelo: {modelo}",
            f"- Version de artefactos: {artefactos}",
            f"- Version de codigo: {codigo}",
            f"- Modo: {modo}",
            f"- Trace ID: {trace_id}",
            f"- Prediccion registrada en: {registrada_en}",
            "",
            "La recomendacion es un apoyo a la decision del operador y no reemplaza",
            "el juicio clinico ni el protocolo de despacho.",
        ]
    )
    texto = "\n".join(lineas)

    def e(valor: object) -> str:
        """Escapa un valor para el cuerpo HTML."""
        return html.escape(str(valor))

    filas_recursos = "".join(
        f"<tr><th style='text-align:left;padding:4px 8px;'>{e(etiqueta)}</th>"
        f"<td style='padding:4px 8px;'>{e(valor)}</td></tr>"
        for etiqueta, valor in (
            ("Ambulancias", ambulancias),
            ("Paramedico", paramedico),
            ("Helicoptero", helicoptero),
            ("Alerta hospitalaria", alerta_hospital),
        )
    )
    filas_trazabilidad = "".join(
        f"<tr><th style='text-align:left;padding:4px 8px;'>{e(etiqueta)}</th>"
        f"<td style='padding:4px 8px;font-family:monospace;'>{e(valor)}</td></tr>"
        for etiqueta, valor in (
            ("ID de la prediccion", prediccion_id),
            ("Version del modelo", modelo),
            ("Version de artefactos", artefactos),
            ("Version de codigo", codigo),
            ("Modo", modo),
            ("Trace ID", trace_id),
            ("Registrada en", registrada_en),
        )
    )

    cuerpo_html = f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="utf-8"><title>{e(asunto)}</title></head>
<body style="margin:0;padding:24px;background:#f4f5f0;font-family:Arial,Helvetica,sans-serif;color:#1c2733;">
  <div style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid #cfd8e3;border-radius:10px;padding:24px;">
    <p style="margin:0 0 4px;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#5a6b7b;">SAMUAPP &middot; Despacho asistido</p>
    <h1 style="margin:0 0 4px;font-size:20px;">Comparticion de prediccion</h1>
    <p style="margin:0 0 16px;font-size:13px;color:#5a6b7b;">Prediccion <strong>{e(prediccion_id)}</strong> &middot; {e(nivel)}</p>

    <h2 style="font-size:14px;margin:18px 0 6px;">Resultado del modelo</h2>
    <table style="border-collapse:collapse;width:100%;font-size:14px;">
      <tr><th style="text-align:left;padding:4px 8px;">Probabilidad de fatalidad</th><td style="padding:4px 8px;font-weight:bold;">{e(p_fatal)}</td></tr>
      <tr><th style="text-align:left;padding:4px 8px;">Victimas graves estimadas</th><td style="padding:4px 8px;font-weight:bold;">{e(victimas)}</td></tr>
      <tr><th style="text-align:left;padding:4px 8px;">Nivel de alerta</th><td style="padding:4px 8px;font-weight:bold;">{e(nivel)}</td></tr>
    </table>

    <h2 style="font-size:14px;margin:18px 0 6px;">Recursos recomendados</h2>
    <table style="border-collapse:collapse;width:100%;font-size:14px;">{filas_recursos}</table>
    <p style="margin:10px 0 0;font-size:13px;line-height:1.5;"><strong>Fundamento:</strong> {e(fundamento)}</p>

    <h2 style="font-size:14px;margin:18px 0 6px;">Siniestro registrado</h2>
    <table style="border-collapse:collapse;width:100%;font-size:14px;">
      <tr><th style="text-align:left;padding:4px 8px;">Fecha y hora</th><td style="padding:4px 8px;">{e(fecha_siniestro)} {e(hora_siniestro)}</td></tr>
      <tr><th style="text-align:left;padding:4px 8px;">Comuna</th><td style="padding:4px 8px;">{e(comuna)}</td></tr>
      <tr><th style="text-align:left;padding:4px 8px;">Region</th><td style="padding:4px 8px;">{e(region)}</td></tr>
      <tr><th style="text-align:left;padding:4px 8px;">Caracteristica</th><td style="padding:4px 8px;">{'Urbano' if entrada.get('urbano') else 'Rural'}</td></tr>
    </table>

    <h2 style="font-size:14px;margin:18px 0 6px;">Solicitada por</h2>
    <table style="border-collapse:collapse;width:100%;font-size:14px;">
      <tr><th style="text-align:left;padding:4px 8px;">Nombre</th><td style="padding:4px 8px;">{e(usuario_nombre)}</td></tr>
      <tr><th style="text-align:left;padding:4px 8px;">Identificador</th><td style="padding:4px 8px;">{e(usuario_uid)}</td></tr>
      <tr><th style="text-align:left;padding:4px 8px;">Rol</th><td style="padding:4px 8px;">{e(usuario_rol)}</td></tr>
      <tr><th style="text-align:left;padding:4px 8px;">Fecha y hora del envio</th><td style="padding:4px 8px;">{e(enviado_iso)}</td></tr>
      {f'<tr><th style="text-align:left;padding:4px 8px;">Compartido por</th><td style="padding:4px 8px;">{e(compartido_por_uid)} ({e(compartido_por_rol)})</td></tr>' if compartido_por_uid else ''}
    </table>

    <h2 style="font-size:14px;margin:18px 0 6px;">Trazabilidad</h2>
    <table style="border-collapse:collapse;width:100%;font-size:13px;">{filas_trazabilidad}</table>

    <p style="margin:18px 0 0;font-size:12px;line-height:1.5;color:#5a6b7b;">
      La recomendacion es un apoyo a la decision del operador y no reemplaza el
      juicio clinico ni el protocolo de despacho.
    </p>
  </div>
</body>
</html>
"""

    return MensajeCorreo(
        destinatario=destino,
        remitente=remitente,
        asunto=asunto,
        texto=texto,
        html=cuerpo_html,
    )
