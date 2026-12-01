"""Arranque del backend de SAMUAPP en el entorno LOCAL.

Este script es la unica pieza pensada para desarrollo en la maquina del
programador. **No lo usa Render**: el despliegue arranca con
`uvicorn adapters.api.main:app --host 0.0.0.0 --port $PORT` (ver
`render.yaml`), de modo que nada de lo que hay aqui altera produccion.

Que hace:

1. Lee `.env.local` (si existe) y lo aplica como *defaults*: una variable ya
   exportada en la shell siempre tiene prioridad.
2. Aplica valores por defecto exclusivos de local (modo `dev`, SQLite en
   `./data/local.db`, CORS del servidor de Vite, etc.).
3. Desempaqueta y verifica los artefactos del modelo si aun no estan.
4. Arranca uvicorn escuchando **solo en loopback** (127.0.0.1) por defecto.

Uso:
    python -m scripts.servir_local
    python -m scripts.servir_local --puerto 8010
    python -m scripts.servir_local --sin-recarga
    python -m scripts.servir_local --expone-red   # 0.0.0.0, solo si se sabe

Guardas de seguridad: el script se niega a arrancar si `SAMUAPP_ENTORNO`
apunta a produccion o si `SAMUAPP_AUTH_MODE` no es `dev`.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

__all__ = ["main"]

#: Raiz del repositorio (el script vive en scripts/).
RAIZ = Path(__file__).resolve().parent.parent

#: Archivo de configuracion local. Esta ignorado por `.gitignore` (`.env.*`),
#: asi que nunca viaja al repositorio ni al despliegue.
ARCHIVO_ENV_LOCAL = RAIZ / ".env.local"

#: Host y puerto por defecto del backend local.
HOST_POR_DEFECTO = "127.0.0.1"
PUERTO_POR_DEFECTO = 8000

#: Valores que SOLO aplican al entorno local, como defaults.
DEFAULTS_LOCALES: dict[str, str] = {
    "SAMUAPP_ENTORNO": "local",
    "SAMUAPP_AUTH_MODE": "dev",
    "SAMUAPP_MODELOS_DIR": "./modelos/",
    "SAMUAPP_DB_PATH": "./data/local.db",
    "SAMUAPP_CORS_ORIGENES": "http://localhost:5173,http://127.0.0.1:5173",
    "SAMUAPP_LOG_LEVEL": "INFO",
    "SAMUAPP_TIMEOUT_MS": "2000",
    "SAMUAPP_MAX_CONCURRENCIA": "32",
    "SAMUAPP_HEALTH_REQUIERE_TOKEN": "false",
    "SAMUAPP_MODO_DEGRADADO": "false",
    "SAMUAPP_VERSION_CODIGO": "local",
    "SAMUAPP_SESION_TTL_MINUTOS": "480",
}

#: Entornos que el script considera produccion y rechaza.
ENTORNOS_PROHIBIDOS = frozenset({"produccion", "production", "prod"})


def cargar_env_local(ruta: Path) -> int:
    """Carga un archivo `CLAVE=valor` sin pisar variables ya exportadas.

    Admite comentarios con `#`, lineas vacias, comillas simples o dobles y el
    prefijo opcional `export`. Devuelve cuantas variables se aplicaron.
    """
    if not ruta.is_file():
        return 0
    aplicadas = 0
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        texto = linea.strip()
        if not texto or texto.startswith("#") or "=" not in texto:
            continue
        if texto.startswith("export "):
            texto = texto[len("export ") :].strip()
        clave, _, valor = texto.partition("=")
        clave = clave.strip()
        valor = valor.strip().strip("'\"")
        if not clave:
            continue
        # `setdefault`: lo que ya venga en la shell manda sobre el archivo.
        if clave not in os.environ:
            os.environ[clave] = valor
            aplicadas += 1
    return aplicadas


def aplicar_defaults_locales() -> None:
    """Aplica los defaults locales sin pisar variables existentes."""
    for clave, valor in DEFAULTS_LOCALES.items():
        os.environ.setdefault(clave, valor)


def preparar_artefactos() -> None:
    """Desempaqueta los artefactos si faltan y verifica su SHA-256."""
    directorio = Path(os.environ["SAMUAPP_MODELOS_DIR"])
    clasificador = directorio / "lgb_es_fatal_1_26M.joblib"
    if clasificador.is_file():
        return
    print("[local] Artefactos sin desempaquetar; reconstruyendo desde modelos/b64 ...")
    # Import local: solo se necesita en el arranque y evita cargar nada extra.
    from scripts.desempaquetar_modelos import desempaquetar

    codigo = desempaquetar(directorio)
    if codigo:
        raise SystemExit(
            "No se pudieron reconstruir los artefactos del modelo. "
            "Revisa modelos/b64 y modelos/MANIFEST.json."
        )


def _validar_entorno(host: str, permitir_red: bool) -> None:
    """Aborta si la configuracion no es la de un entorno local."""
    entorno = os.environ.get("SAMUAPP_ENTORNO", "local").strip().lower()
    if entorno in ENTORNOS_PROHIBIDOS:
        raise SystemExit(
            f"SAMUAPP_ENTORNO={entorno!r}: este script es solo para local. "
            "Produccion se arranca con uvicorn segun render.yaml."
        )
    modo_auth = os.environ.get("SAMUAPP_AUTH_MODE", "").strip().lower()
    if modo_auth != "dev":
        raise SystemExit(
            f"SAMUAPP_AUTH_MODE={modo_auth!r}: el arranque local exige 'dev'. "
            "No se configura Firebase en la maquina de desarrollo."
        )
    if host not in {"127.0.0.1", "localhost", "::1"} and not permitir_red:
        raise SystemExit(
            f"Host {host!r} expone el servicio fuera de la maquina. "
            "Usa --expone-red solo si es intencional."
        )


def _banner(host: str, puerto: int, recarga: bool) -> None:
    """Muestra las URLs utiles del entorno local."""
    base = f"http://{host}:{puerto}"
    print()
    print("=" * 68)
    print(" SAMUAPP - backend en modo LOCAL (no afecta a Render)")
    print("=" * 68)
    print(f" API:        {base}")
    print(f" Swagger:    {base}/docs")
    print(f" Salud:      {base}/api/v1/health")
    print(f" Modelo:     {base}/api/v1/models/current")
    print(f" SQLite:     {os.environ.get('SAMUAPP_DB_PATH')}")
    print(f" Artefactos: {os.environ.get('SAMUAPP_MODELOS_DIR')}")
    print(f" Recarga:    {'activa (uvicorn --reload)' if recarga else 'desactivada'}")
    print()
    print(" Auth de desarrollo: token con forma 'dev:<rol>:<uid>'")
    print("   curl -X POST " + base + "/api/v1/predictions \\")
    print("     -H 'Authorization: Bearer dev:operador:local' \\")
    print("     -H 'Content-Type: application/json' -d @payload.json")
    print()
    print(" Frontend (otro terminal):")
    print("   cd ../SamuAppFront")
    print("   npx vite --mode desarrollo --config vite.config.local.mjs")
    print("   -> http://localhost:5173")
    print("=" * 68)
    print()


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada del arranque local."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=None, help="host de escucha (127.0.0.1)")
    parser.add_argument("--puerto", type=int, default=None, help="puerto (8000)")
    parser.add_argument(
        "--sin-recarga",
        action="store_true",
        help="desactiva la recarga automatica de uvicorn",
    )
    parser.add_argument(
        "--expone-red",
        action="store_true",
        help="permite escuchar en 0.0.0.0 (por defecto solo loopback)",
    )
    args = parser.parse_args(argv)

    # El .env.local manda sobre los defaults, pero nunca sobre la shell.
    cargar_env_local(ARCHIVO_ENV_LOCAL)
    aplicar_defaults_locales()

    host = args.host or os.environ.get("SAMUAPP_HOST", HOST_POR_DEFECTO)
    puerto = args.puerto or int(os.environ.get("SAMUAPP_PORT", PUERTO_POR_DEFECTO))
    recarga = not args.sin_recarga

    _validar_entorno(host, args.expone_red)
    preparar_artefactos()
    _banner(host, puerto, recarga)

    import uvicorn

    uvicorn.run(
        "adapters.api.main:app",
        host=host,
        port=puerto,
        reload=recarga,
        reload_dirs=[str(RAIZ / "adapters"), str(RAIZ / "core")],
        reload_includes=["*.py"],
        log_level=os.environ.get("SAMUAPP_LOG_LEVEL", "INFO").lower(),
    )
    return 0


if __name__ == "__main__":
    # Permite `python scripts/servir_local.py` ademas de `python -m ...`.
    sys.path.insert(0, str(RAIZ))
    raise SystemExit(main())
