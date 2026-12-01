"""Adaptadores de correo de SAMUAPP (HU-04).

El envio de la prediccion al despachador esta aislado detras de
`TransporteCorreo`, de modo que el entorno local, las pruebas y Render usen el
mismo caso de uso con distinto transporte:

* `consola` (por defecto): no envia nada; registra el correo en el log. Es el
  modo seguro para desarrollo y pruebas.
* `smtp`: envia por SMTP con `smtplib` (util en local con una cuenta de
  pruebas). Ojo: el plan gratuito de Render no permite salir por los puertos
  SMTP habituales (25/465/587).
* `api`: envia por HTTP con un proveedor transaccional (Resend o Brevo). Es el
  transporte recomendado en Render, porque usa HTTPS.

Ningun secreto se escribe en el log: la clave API y la contrasena SMTP solo se
leen de variables de entorno.
"""

from __future__ import annotations

import json
import logging
import smtplib
import ssl
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from email.message import EmailMessage
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

__all__ = [
    "ConfiguracionCorreo",
    "ErrorDeCorreo",
    "MensajeCorreo",
    "TransporteAPI",
    "TransporteConsola",
    "TransporteCorreo",
    "TransporteSMTP",
    "crear_transporte",
]

logger = logging.getLogger(__name__)

#: URL por defecto de cada proveedor transaccional.
URLS_API = {
    "resend": "https://api.resend.com/emails",
    "brevo": "https://api.brevo.com/v3/smtp/email",
}

#: Transportes admitidos.
TRANSPORTES = frozenset({"consola", "smtp", "api"})

#: Formatos de API admitidos.
FORMATOS_API = frozenset(URLS_API)


class ErrorDeCorreo(Exception):
    """No fue posible configurar o enviar el correo."""


@dataclass(frozen=True)
class MensajeCorreo:
    """Correo ya compuesto, listo para cualquier transporte."""

    destinatario: str
    remitente: str
    asunto: str
    texto: str
    html: str


@dataclass(frozen=True)
class ConfiguracionCorreo:
    """Configuracion del envio, leida de variables `SAMUAPP_MAIL_*`."""

    transporte: str = "consola"
    destino: str = "moiselias7@gmail.com"
    remitente: str = "SAMUAPP <no-reply@samuapp.cl>"
    smtp_host: str = ""
    smtp_puerto: int = 587
    smtp_usuario: str = ""
    smtp_contrasena: str = ""
    smtp_tls: bool = True
    api_url: str = ""
    api_clave: str = ""
    api_formato: str = "resend"
    timeout_segundos: float = 10.0


class TransporteCorreo(ABC):
    """Contrato de envio de un correo."""

    #: Nombre corto del transporte, publicado en la respuesta de la API.
    nombre: str = "desconocido"

    @abstractmethod
    def enviar(self, mensaje: MensajeCorreo) -> str:
        """Envia el correo y devuelve su identificador de mensaje."""


class TransporteConsola(TransporteCorreo):
    """Transporte de desarrollo: registra el correo y no envia nada."""

    nombre = "consola"

    def enviar(self, mensaje: MensajeCorreo) -> str:
        """Registra el correo en el log y devuelve un id local."""
        identificador = f"consola:{uuid.uuid4()}"
        logger.info(
            "Correo registrado en consola (no se envio)",
            extra={
                "evento": "correo_consola",
                "destinatario": mensaje.destinatario,
                "transporte": self.nombre,
                "mail_message_id": identificador,
                "detalle": mensaje.asunto,
            },
        )
        logger.debug(
            "Contenido del correo",
            extra={"evento": "correo_consola_contenido", "detalle": mensaje.texto},
        )
        return identificador


class TransporteSMTP(TransporteCorreo):
    """Envio por SMTP con la biblioteca estandar."""

    nombre = "smtp"

    def __init__(
        self,
        host: str,
        puerto: int = 587,
        usuario: str = "",
        contrasena: str = "",
        tls: bool = True,
        timeout: float = 10.0,
    ) -> None:
        if not host:
            raise ErrorDeCorreo("SAMUAPP_MAIL_SMTP_HOST es obligatorio para el transporte smtp.")
        self._host = host
        self._puerto = int(puerto)
        self._usuario = usuario
        self._contrasena = contrasena
        self._tls = tls
        self._timeout = timeout

    def _conectar(self) -> smtplib.SMTP:
        """Abre la conexion SMTP, con TLS implicito en el puerto 465."""
        if self._puerto == 465:
            contexto = ssl.create_default_context()
            return smtplib.SMTP_SSL(
                self._host, self._puerto, timeout=self._timeout, context=contexto
            )
        return smtplib.SMTP(self._host, self._puerto, timeout=self._timeout)

    def enviar(self, mensaje: MensajeCorreo) -> str:
        """Envia el correo por SMTP y devuelve un id local."""
        correo = EmailMessage()
        correo["Subject"] = mensaje.asunto
        correo["From"] = mensaje.remitente
        correo["To"] = mensaje.destinatario
        correo.set_content(mensaje.texto)
        correo.add_alternative(mensaje.html, subtype="html")

        try:
            with self._conectar() as servidor:
                servidor.ehlo()
                if self._tls and self._puerto != 465:
                    servidor.starttls(context=ssl.create_default_context())
                    servidor.ehlo()
                if self._usuario:
                    servidor.login(self._usuario, self._contrasena)
                servidor.send_message(correo)
        except (smtplib.SMTPException, OSError) as exc:
            raise ErrorDeCorreo(f"Fallo el envio por SMTP: {exc}") from exc

        return f"smtp:{uuid.uuid4()}"


class TransporteAPI(TransporteCorreo):
    """Envio por la API HTTPS de un proveedor transaccional."""

    nombre = "api"

    def __init__(
        self,
        url: str,
        clave: str,
        formato: str = "resend",
        timeout: float = 10.0,
    ) -> None:
        formato_normalizado = (formato or "resend").strip().lower()
        if formato_normalizado not in FORMATOS_API:
            raise ErrorDeCorreo(
                f"SAMUAPP_MAIL_API_FORMATO debe ser uno de {sorted(FORMATOS_API)}."
            )
        if not clave:
            raise ErrorDeCorreo("SAMUAPP_MAIL_API_CLAVE es obligatoria para el transporte api.")
        self._url = url or URLS_API[formato_normalizado]
        self._clave = clave
        self._formato = formato_normalizado
        self._timeout = timeout

    @staticmethod
    def _partir_remitente(remitente: str) -> tuple[str, str]:
        """Separa `Nombre <correo>` en (nombre, correo)."""
        if "<" in remitente and remitente.endswith(">"):
            nombre, _, correo = remitente.partition("<")
            return nombre.strip().strip('"'), correo.rstrip(">").strip()
        return "", remitente.strip()

    def _cuerpo(self, mensaje: MensajeCorreo) -> dict[str, object]:
        """Construye el JSON que espera el proveedor."""
        if self._formato == "brevo":
            nombre, correo = self._partir_remitente(mensaje.remitente)
            return {
                "sender": {"name": nombre or "SAMUAPP", "email": correo},
                "to": [{"email": mensaje.destinatario}],
                "subject": mensaje.asunto,
                "htmlContent": mensaje.html,
                "textContent": mensaje.texto,
            }
        return {
            "from": mensaje.remitente,
            "to": [mensaje.destinatario],
            "subject": mensaje.asunto,
            "html": mensaje.html,
            "text": mensaje.texto,
        }

    def _cabeceras(self) -> dict[str, str]:
        """Cabeceras de autenticacion del proveedor."""
        # Cloudflare (delante de Resend) bloquea el User-Agent por defecto de
        # `urllib` con un 403/1010. Se identifica el cliente explicitamente.
        cabeceras = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "SAMUAPP/1.0 (+https://samuapp.cl)",
        }
        if self._formato == "brevo":
            cabeceras["api-key"] = self._clave
        else:
            cabeceras["Authorization"] = f"Bearer {self._clave}"
        return cabeceras

    def enviar(self, mensaje: MensajeCorreo) -> str:
        """Envia el correo por HTTPS y devuelve el id del proveedor."""
        solicitud = Request(
            self._url,
            data=json.dumps(self._cuerpo(mensaje)).encode("utf-8"),
            headers=self._cabeceras(),
            method="POST",
        )
        try:
            with urlopen(solicitud, timeout=self._timeout) as respuesta:
                crudo = respuesta.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            detalle = exc.read().decode("utf-8", errors="replace")[:300]
            raise ErrorDeCorreo(
                f"La API de correo respondio {exc.code}: {detalle}"
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ErrorDeCorreo(f"No se pudo contactar la API de correo: {exc}") from exc

        try:
            cuerpo = json.loads(crudo) if crudo else {}
        except json.JSONDecodeError:
            cuerpo = {}
        identificador = str(cuerpo.get("id") or cuerpo.get("messageId") or "").strip()
        return identificador or f"api:{uuid.uuid4()}"


def crear_transporte(config: ConfiguracionCorreo) -> TransporteCorreo:
    """Construye el transporte segun la configuracion.

    Lanza `ErrorDeCorreo` si la configuracion esta incompleta, para que el
    arranque pueda registrar el problema sin tumbar el servicio.
    """
    transporte = (config.transporte or "consola").strip().lower()
    if transporte not in TRANSPORTES:
        raise ErrorDeCorreo(
            f"SAMUAPP_MAIL_TRANSPORTE debe ser uno de {sorted(TRANSPORTES)}."
        )
    if "@" not in config.destino:
        raise ErrorDeCorreo("SAMUAPP_MAIL_DESTINO no es una direccion valida.")

    if transporte == "consola":
        return TransporteConsola()
    if transporte == "smtp":
        return TransporteSMTP(
            host=config.smtp_host,
            puerto=config.smtp_puerto,
            usuario=config.smtp_usuario,
            contrasena=config.smtp_contrasena,
            tls=config.smtp_tls,
            timeout=config.timeout_segundos,
        )
    return TransporteAPI(
        url=config.api_url,
        clave=config.api_clave,
        formato=config.api_formato,
        timeout=config.timeout_segundos,
    )
