# Respaldo de Claudia en Cloudflare Workers

El Worker se ejecuta cada cinco minutos. Solicita una ejecución de `agente.yml` en `main` si el último estado público tiene al menos diez minutos o si el aviso de la sesión actual está pendiente. Antes consulta las ejecuciones de GitHub. El flujo existente serializa sus ciclos y conserva el estado de envío de cada sesión. La programación principal de GitHub continúa activa.

El Worker usa los horarios locales de Tokio, Londres y Nueva York. Los cortes deben mantenerse alineados con `agent/sessions.py`.

## Prueba local

Desde esta carpeta, con Node.js reciente:

```sh
node --test worker.test.mjs
```

## Activación

1. En una terminal con acceso a tu cuenta de Cloudflare, ejecuta `npx wrangler login` y luego `npx wrangler deploy` desde esta carpeta. El archivo de configuración instala el cron en modo de observación.
2. En tu cuenta de GitHub, crea un token de acceso personal de granularidad fina con vencimiento. Selecciona solo `Nosfe999/agente-claudia` y dale el permiso de repositorio **Actions: Read and write**. Desde esta carpeta, ejecuta `npx wrangler secret put GITHUB_TOKEN` e introduce el token en el prompt de Wrangler.
3. Cambia `ENABLE_DISPATCH` a `"true"` en tu copia de `wrangler.jsonc` y ejecuta de nuevo `npx wrangler deploy`.
4. Revisa los eventos del Worker y GitHub Actions. `dispatched` significa que GitHub aceptó el disparo. Comprueba el estado final de la ejecución y el valor de `updated` en la rama `data`. En una ventana de sesión, verifica que haya una sola aceptación por ntfy en `alerts.json`.

Para dejar de iniciar ejecuciones desde Cloudflare, vuelve a desplegar con `ENABLE_DISPATCH` en `"false"`.

Si GitHub Actions acepta el disparo y deja el trabajo en cola, el Worker espera. GitHub sigue siendo responsable de ejecutarlo y publicar los datos. Los logs de Cloudflare solo registran el resultado, motivo y sesión de cada comprobación.
