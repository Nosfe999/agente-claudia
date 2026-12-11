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

## Almacenamiento y despliegue aislado

El Worker consulta las tres fuentes cada minuto y conserva hasta 13 muestras (ventana
de 12 minutos) en un Durable Object SQLite privado. Guarda también un máximo de tres
marcas de cooldown. No realiza escrituras en Workers KV. Durante la migración consulta el KV anterior solo para lectura. Se estima 1.440 escrituras de historial/día
más las de alertas, dentro del límite gratuito de 100.000 filas escritas/día.
Las cuotas reales son compartidas en la cuenta; medir en Cloudflare.

El workflow Deploy BTCm SQLite comprueba las pruebas y el Worker existente,
preserva los umbrales y el modo de alertas existente. Importa el historial reciente
si está disponible y consulta las marcas de cooldown anteriores durante 35 minutos.
Si no hay historial recuperable, necesita 4–7 minutos para una nueva base.
El namespace KV anterior no se elimina. No cambiar el modo durante la migración.
No se garantiza entrega exactamente una vez si falla el almacenamiento tras ntfy.

En Observability comprobar eventos btcm_tick, storage=durable-object-sqlite,
sourceCount y errores de ejecución. El despliegue conserva el estado activo/inactivo configurado anteriormente.
Las lecturas de KV son eventualmente consistentes; durante el cambio no existe
garantía de cero duplicados si una ejecución de la versión anterior sigue en curso.
