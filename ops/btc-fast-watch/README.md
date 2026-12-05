# Claudia BTC Fast Watch (piloto aislado)

Monitor experimental separado del agente principal. Lee precios públicos de Binance, Coinbase y Kraken cada minuto, confirma una variación de 5 minutos en al menos dos fuentes y detecta una cotización que se aparte de la mediana de las fuentes disponibles. Si se habilita, envía una notificación ntfy. No genera entradas, no atribuye causas y no modifica los avisos actuales de Claudia.

## Límites conocidos

- No consume la cotización de tu broker/MT5. Un desvío entre exchanges no prueba que el precio del broker esté mal. Para comparar con MT5 hace falta un feed/API del broker o publicar una cotización del símbolo desde una integración autorizada.
- El umbral inicial de movimiento es 3% en 5 minutos; el desvío entre fuentes, 1,5%. Son umbrales provisionales para el piloto, no calibrados como estrategia.
- Los datos públicos pueden fallar o tener diferencias de USD/USDT. Con menos de dos fuentes, el monitor no clasifica el movimiento.
- Un Cron de Cloudflare puede tardar en propagarse y no es una garantía de latencia de segundos. Se ejecuta cada minuto; la entrega de ntfy también depende de la red y del teléfono.
- No calcula liquidaciones, OI ni transferencias de ballenas. Solo detecta precio y divergencia entre feeds spot.

## Prueba local

```sh
node --test worker.test.mjs
```

## Activación aislada en Cloudflare

1. Crear un namespace KV: `npx wrangler kv namespace create MARKET_WATCH_STATE`.
2. Copiar el ID devuelto en `wrangler.jsonc` en `kv_namespaces[0].id`.
3. Desde esta carpeta, autenticar Wrangler y desplegar: `npx wrangler login` y `npx wrangler deploy`.
4. Guardar el tema ntfy: `npx wrangler secret put NTFY_TOPIC`.
5. Dejarlo en observación con `ALERTS_ENABLED=false`; revisar los eventos y confirmar la entrega simulada.
6. Para recibir avisos, cambiar `ALERTS_ENABLED` a `true` en `wrangler.jsonc` y volver a desplegar.

El Worker tiene nombre y configuración separados; no cambia el scheduler de Claudia ni sus workflows. El tema ntfy debe ser el mismo que ya está suscripto en Android o un tema de prueba separado.
