# Claudia News Fast Watch — piloto Fed + BCE

Worker independiente del scheduler y BTCm. Cron cada minuto, sin URL pública.
Lee RSS de la Fed y BCE, exige fecha reciente y URL oficial fechada,
abre el documento y verifica una declaración inequívoca de subida o recorte de tasa.
No detecta todavía guerras, resultados macro, decisiones de otros bancos centrales,
earnings o movimientos de ballenas. No garantiza entrega instantánea.
El impacto es condicional, no una predicción ni una orden de trading.

## Pruebas
node --test ops/news-fast-watch/worker.test.mjs

## Despliegue de observación
Desde esta carpeta, con Wrangler autenticado:
1. Crear KV: npx wrangler kv namespace create NEWS_STATE
2. Sustituir REPLACE_WITH_KV_ID en wrangler.jsonc.
3. npx wrangler deploy (mantener ALERTS_ENABLED=false).
4. Revisar Observability: news_tick, verified_dry_run, candidate_failed.
No se precisa configurar ntfy en modo observación.
El plan gratuito tiene límites de CPU y KV compartidos con BTCm. Medir consumo y acceso
a la fuente antes de habilitar envío. Cron cada minuto implica 1.440 invocaciones/día;
se escribe KV solamente al verificar un documento nuevo.

## Activación futura
No activar simultáneamente el envío de la Fed del agente Python y este piloto:
se requiere traspaso de responsabilidad y verificación de deduplicación. KV limita
repeticiones dentro del Worker pero es eventualmente consistente y no garantiza
exactamente una entrega si hay fallos tras aceptación de ntfy.
Para pruebas reales, usar un tema ntfy de prueba separado. Guardar NTFY_TOPIC y,
si corresponde, NTFY_TOKEN como secretos Wrangler, no en el repositorio.
Confirmar entrega Android y revisar latencia desde publicación. No tocar el scheduler.

## Coordinación de emisores (preparada, no activada)
La variable FED_CUTOVER_UTC admite exclusivamente YYYY-MM-DDTHH:MM:SSZ.
Sin ella, GitHub sigue siendo el emisor de decisiones verificadas de la Fed.
Para una transición futura, ambos lados deben usar exactamente el mismo instante UTC
y el Worker debe tener ALERTS_ENABLED=true antes del instante acordado. Las publicaciones
anteriores corresponden a GitHub y las posteriores al Worker. No configurar este valor
mientras el Worker está en observación ni mientras el agente anterior esté en producción.
El despliegue automatizado actual fuerza ALERTS_ENABLED=false y no configura el corte.
El BCE permanece en observación incluso si se habilita la Fed.
No hay failover automático ni garantía de entrega exactamente una vez; se necesita
validar disponibilidad, recepción y rollback coordinado antes de cambiar el propietario.
Los errores de una fuente no cancelan la comprobación de la otra.
