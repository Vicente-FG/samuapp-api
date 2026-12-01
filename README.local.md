# SAMUAPP — entorno local

Manual para ejecutar **backend + modelo + frontend** en tu máquina sin tocar la
configuración de producción en Render.

> **Idea clave:** el modelo no vive en una API externa. El backend carga los
> artefactos `.joblib` de `modelos/` en memoria y predice en proceso. La
> "conexión con el modelo" es la carga y verificación SHA-256 al arrancar.

---

## 1. Accesos

| Servicio | URL |
| --- | --- |
| SPA (formulario y panel) | <http://localhost:5173> |
| API backend | <http://127.0.0.1:8000> |
| Swagger / OpenAPI | <http://127.0.0.1:8000/docs> |
| Estado del modelo | <http://127.0.0.1:8000/api/v1/health> |

Ambos servicios escuchan **solo en loopback** (`127.0.0.1`). No quedan
expuestos a la red local.

---

## 2. Flujo del sistema en local

```
Navegador (localhost:5173)
        │  POST /api/v1/predictions   (mismo origen, sin CORS)
        ▼
Vite dev server ──proxy /api──► inyecta  Authorization: Bearer dev:operador:local
        │
        ▼
uvicorn 127.0.0.1:8000 → FastAPI (adapters/api/main.py)
        │
        ├─ valida el payload          (core/features/schema.py)
        ├─ construye las 40 features  (core/features/pipeline.py)
        ├─ infiere con los .joblib    (core/models/bundle.py, en memoria)
        ├─ aplica RN-01..RN-08        (core/rules/dispatch_rules.py)
        └─ persiste en SQLite         (./data/local.db)
```

### Por qué hay un proxy de Vite

El adaptador HTTP de la SPA (`SamuAppFront/src/services/adaptadorHttp.js`) **no
envía la cabecera `Authorization`**, y el backend exige token Bearer. El proxy
de `vite.config.local.mjs` resuelve las dos cosas de una vez:

1. Inyecta `Authorization: Bearer dev:operador:local` del lado del servidor de
   desarrollo.
2. Sirve `/api` en el mismo origen, de modo que **no hay CORS**.

No se modificó ningún archivo del código del frontend.

---

## 3. Requisitos

- Linux/macOS (probado en Linux).
- Python 3.11 o superior (en esta máquina se usó 3.11; `pyproject.toml`
  declara `>=3.12`).
- Node.js 18 o superior (probado con v24).
- Dependencias del frontend ya instaladas (`SamuAppFront/node_modules`).

---

## 4. Arranque paso a paso

### 4.1 Backend (primera vez)

```bash
cd ~/Documentos/GitHub/samuapp-api

python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 4.2 Backend (cada vez)

```bash
cd ~/Documentos/GitHub/samuapp-api
source .venv/bin/activate
python -m scripts.servir_local
```

El script:

- carga `.env.local` (si existe) como *defaults*;
- fuerza `SAMUAPP_AUTH_MODE=dev` y `SAMUAPP_DB_PATH=./data/local.db`;
- desempaqueta `modelos/b64/*` y verifica el SHA-256 contra `MANIFEST.json` si
  faltan los `.joblib`;
- arranca uvicorn en `127.0.0.1:8000` con recarga automática.

Opciones:

```bash
python -m scripts.servir_local --puerto 8010
python -m scripts.servir_local --sin-recarga
python -m scripts.servir_local --host 127.0.0.1
```

Guardas de seguridad: el script **se niega a arrancar** si
`SAMUAPP_ENTORNO=produccion`, si `SAMUAPP_AUTH_MODE` no es `dev` o si se pide
`0.0.0.0` sin `--expone-red`.

### 4.3 Frontend (otra terminal)

```bash
cd ~/Documentos/GitHub/SamuAppFront
npx vite --mode desarrollo --config vite.config.local.mjs
```

Abre <http://localhost:5173>, completa el formulario y revisa el panel de
resultados.

### 4.4 Detener

`Ctrl+C` en cada terminal, o:

```bash
pkill -f servir_local
pkill -f "vite --mode desarrollo"
```

---

## 5. Variables de entorno locales

Las variables viven en `samuapp-api/.env.local`, que está ignorado por git
(regla `.env.*`). Render nunca lo lee.

| Variable | Valor local | Nota |
| --- | --- | --- |
| `SAMUAPP_ENTORNO` | `local` | Guarda del script de arranque. |
| `SAMUAPP_AUTH_MODE` | `dev` | Emite/acepta tokens `dev:<rol>:<uid>`. |
| `SAMUAPP_DB_PATH` | `./data/local.db` | Base local, ignorada por git. |
| `SAMUAPP_MODELOS_DIR` | `./modelos/` | Artefactos del modelo. |
| `SAMUAPP_CORS_ORIGENES` | `http://localhost:5173,http://127.0.0.1:5173` | Solo para llamadas directas; el proxy evita CORS. |
| `SAMUAPP_TIMEOUT_MS` | `2000` | Timeout de inferencia. |
| `SAMUAPP_MAX_CONCURRENCIA` | `32` | Inferencias concurrentes antes de 429. |
| `SAMUAPP_MODO_DEGRADADO` | `false` | Si es `true`, responde heurística sin modelo. |
| `SAMUAPP_HEALTH_REQUIERE_TOKEN` | `false` | Health público en local. |
| `SAMUAPP_LOG_LEVEL` | `INFO` | Logs JSON por línea. |
| `SAMUAPP_VERSION_CODIGO` | `local` | Queda persistida con cada predicción. |

Prioridad: **variable exportada en la shell > `.env.local` > defaults del
script**. Si necesitas cambiar algo puntualmente:

```bash
SAMUAPP_DB_PATH=./data/otra.db python -m scripts.servir_local
```

El frontend usa `SamuAppFront/.env.desarrollo.local`, que Vite solo carga con
`--mode desarrollo`:

```dotenv
VITE_ADAPTADOR_PREDICCION=http
VITE_API_BASE_URL=/
VITE_API_PREDICT_PATH=/api/v1/predictions
```

---

## 6. Autenticación de desarrollo

No hay inicio de sesión en la SPA. Para probar con `curl` o Swagger usa
cualquiera de estos tokens (no están firmados, por eso el backend solo escucha
en loopback):

```
dev:operador:local
dev:supervisor:local
dev:admin:local
```

Ejemplo:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/predictions \
  -H 'Authorization: Bearer dev:operador:local' \
  -H 'Content-Type: application/json' \
  -d '{
    "data": {
      "fecha": "2026-11-20",
      "hora": 3,
      "comuna": "Colchane",
      "region": "Tarapaca",
      "urbano": false,
      "involucrados": [
        {"sexo": "M", "edad": 34, "tipo": "Camioneta"},
        {"sexo": "M", "edad": 28, "tipo": "Camion"},
        {"sexo": "F", "edad": 61, "tipo": "Auto"}
      ]
    },
    "notas": "Volcamiento en ruta"
  }'
```

Respuesta esperada (`HTTP 200`):

```json
{
  "predictionId": "pr_XXXXXXXX",
  "pFatal": 0.4409,
  "victimasGravesPred": 0.45,
  "nivelAlerta": "ALERTA_HOSPITAL",
  "recomendacion": {
    "ambulancias": 3,
    "paramedico": true,
    "helicoptero": false,
    "alertaHospital": true,
    "fundamento": "P(fatal) 44,1 % (30–60 %) y 0,4 víctimas graves estimadas (0,3–1,0)."
  },
  "modelVersion": "lgb_es_fatal_1_26M@2026-08-22",
  "artifactVersion": "encodings@2026-08-22",
  "latencyMs": 2,
  "mode": "modelo"
}
```

---

## 6.1 Compartir la predicción con el despachador (HU-04)

Debajo de los recursos recomendados, el panel muestra el botón **“Compartir al
despachador”**. Al pulsarlo, la SPA hace `POST
/api/v1/predictions/{predictionId}/share`; el backend compone el correo, lo
envía y registra la auditoría en la tabla `envios_correo`.

El correo incluye:

- **Predicción**: probabilidad de fatalidad, víctimas graves, nivel de alerta
  y resumen de recursos (ambulancias, paramédico, helicóptero, alerta
  hospitalaria y fundamento).
- **Usuario**: nombre e identificador del operador autenticado (y su rol).
- **Timestamp**: fecha y hora exacta del envío.
- **Trazabilidad**: ID de la predicción, versión del modelo, versión de
  artefactos, versión de código, modo, `trace_id` y fecha de registro.

### Transportes de correo

Se eligen con `SAMUAPP_MAIL_TRANSPORTE`:

| Valor | Comportamiento | Cuándo usarlo |
| --- | --- | --- |
| `consola` *(por defecto)* | No entrega: escribe el correo en el log JSON. | Desarrollo y pruebas sin credenciales. |
| `smtp` | Envía con `smtplib` (587 STARTTLS o 465 TLS). | Pruebas locales con una cuenta real. |
| `api` | Envía por HTTPS (Resend o Brevo). | **Render**, porque el plan gratuito bloquea los puertos SMTP. |

### Activar el envío real en local (SMTP)

1. Crea una **clave de aplicación** en tu cuenta de correo (Gmail exige clave
   de aplicación, no la contraseña normal).
2. Edita `samuapp-api/.env.local`:

```dotenv
SAMUAPP_MAIL_TRANSPORTE=smtp
SAMUAPP_MAIL_SMTP_HOST=smtp.gmail.com
SAMUAPP_MAIL_SMTP_PUERTO=587
SAMUAPP_MAIL_SMTP_USUARIO=tu-cuenta@gmail.com
SAMUAPP_MAIL_SMTP_CONTRASENA=clave-de-aplicacion
SAMUAPP_MAIL_SMTP_TLS=true
```

3. Reinicia el backend y pulsa el botón. El destinatario configurado es
   `moiselias7@gmail.com` (`SAMUAPP_MAIL_DESTINO`).

### Activar el envío real por API (recomendado en Render)

```dotenv
SAMUAPP_MAIL_TRANSPORTE=api
SAMUAPP_MAIL_API_FORMATO=resend
SAMUAPP_MAIL_API_CLAVE=re_xxxxxxxxxxxxxxxx
# SAMUAPP_MAIL_API_URL=            # vacío usa la URL del proveedor
```

En Render basta con definir esas mismas variables en el panel del servicio.
**No se modificó `render.yaml`**: mientras no existan las variables, el
despliegue usa el transporte `consola` y el resto de la aplicación sigue
funcionando igual.

### Probar el endpoint sin la SPA

```bash
curl -X POST http://127.0.0.1:8000/api/v1/predictions/pr_XXXXXXXX/share \
  -H 'Authorization: Bearer dev:operador:local'
```

Respuesta (`HTTP 200`):

```json
{
  "predictionId": "pr_XXXXXXXX",
  "enviado": true,
  "destinatario": "m***@gmail.com",
  "transporte": "consola",
  "enviadoEn": "2026-12-01T17:33:34+00:00",
  "mensajeId": "consola:...",
  "envioId": 1
}
```

El destinatario se devuelve enmascarado y nunca se registra la clave SMTP ni la
clave de API en el log. Si el transporte falla, la API responde `503`
(`service-unavailable`) con el detalle del proveedor y **no** guarda auditoría.

---

## 7. Aislamiento respecto de producción (Render)

- `render.yaml` **no se modificó**: Render sigue arrancando con
  `uvicorn adapters.api.main:app --host 0.0.0.0 --port $PORT` y sus variables
  del panel. `scripts/servir_local.py` no se ejecuta allí.
- `.env.local` está ignorado por `.gitignore` (`.env.*`) y no se despliega.
- No se modificaron `Settings`, `adapters/api/main.py`, `requirements.txt`,
  `pyproject.toml`, `vite.config.js`, `package.json` ni `src/` del frontend.
- `git diff` en `samuapp-api` está vacío: solo hay archivos nuevos locales.
- El frontend local usa `vite.config.local.mjs` y `.env.desarrollo.local`, que
  **no** se cargan en `vite build` (modo `production`). Verificado: el bundle de
  producción no contiene el token ni `localhost:8000`, y mantiene el adaptador
  `mock` por defecto.
- La base local (`data/local.db`) y los binarios desempaquetados
  (`modelos/*.joblib`, `modelos/*.parquet`) están ignorados por git.

### Archivos locales implicados

| Archivo | Función |
| --- | --- |
| `samuapp-api/scripts/servir_local.py` | Arranque local con guardas y auto-desempaque. |
| `samuapp-api/.env.local` | Variables del entorno local. |
| `SamuAppFront/vite.config.local.mjs` | Proxy `/api` + token de desarrollo. |
| `SamuAppFront/.env.desarrollo.local` | Adaptador HTTP y URL relativa. |
| `SamuAppFront/.gitignore` | Protege los dos archivos anteriores. |

---

## 8. Diagnóstico rápido

| Síntoma | Causa probable | Solución |
| --- | --- | --- |
| `HTTP 401 unauthenticated` | Llamada directa a `:8000` sin token, o proxy no usado. | Usa el token `dev:...` o entra por `:5173`. |
| `HTTP 405` en `OPTIONS` | CORS no configurado y llamada cross-origin. | Usa el proxy del frontend o revisa `SAMUAPP_CORS_ORIGENES`. |
| `HTTP 412 failed-precondition` | Faltan o están corruptos los artefactos. | `python -m scripts.desempaquetar_modelos --directorio modelos`. |
| `HTTP 500 internal` | Error no controlado (revisa el log JSON). | Mira el `trace_id` en la respuesta y el log del backend. |
| `Address already in use` | Puerto ocupado. | `--puerto 8010` o libera el puerto. |
| El panel muestra siempre datos de demo | El frontend arrancó sin `--mode desarrollo`. | Repite con `--mode desarrollo --config vite.config.local.mjs`. |
| El botón “Compartir al despachador” está deshabilitado | El adaptador activo es `mock` (sin backend). | Arranca con `--mode desarrollo --config vite.config.local.mjs`. |
| El correo no llega al destinatario | `SAMUAPP_MAIL_TRANSPORTE=consola` o credenciales vacías. | Configura SMTP o API y reinicia el backend; revisa el log `correo_*`. |
| Quiero empezar con la base vacía | Histórico local. | Detén el backend y borra `data/local.db`. |

Logs:

```bash
# backend (si lo lanzaste en segundo plano)
tail -f /tmp/opencode/samuapp-backend.log
# frontend
tail -f /tmp/opencode/samuapp-front.log
```

---

## 9. Advertencias

1. **Los tokens `dev:<rol>:<uid>` no están firmados.** Cualquiera con acceso al
   puerto puede falsificarlos. Por eso el arranque local escucha solo en
   `127.0.0.1`; no uses `--expone-red` en redes compartidas.
2. **El despliegue de Render tiene `SAMUAPP_AUTH_MODE=dev`** en `render.yaml`,
   lo que significa que el sitio desplegado acepta tokens forjados. Antes de
   considerarlo producción real hay que migrar a `firebase` con
   `firebase-admin` y credenciales. Este manual no cambia esa configuración.
3. **El historial local es SQLite y efímero**; no compartas `data/local.db`
   como si fuera el histórico de producción.
