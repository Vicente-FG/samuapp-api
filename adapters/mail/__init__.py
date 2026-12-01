"""Adaptadores de infraestructura de correo (HU-04)."""

from __future__ import annotations

from adapters.mail.correo import (
    ConfiguracionCorreo,
    ErrorDeCorreo,
    MensajeCorreo,
    TransporteAPI,
    TransporteConsola,
    TransporteCorreo,
    TransporteSMTP,
    crear_transporte,
)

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
