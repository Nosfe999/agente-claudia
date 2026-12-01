# Agente Claudia · Auditoría de la rama de noticias

**Fecha:** 2026-12-01. **Base auditada:** `a96bb870abea95813a6e9471e03f1249c8cc8c2d`.
**Estado:** preparación para pruebas aisladas. La ventaja predictiva, las alertas extraordinarias verificadas y la entrega real a Android siguen pendientes.

| Bloque | Implementación y evidencia | Límite |
| --- | --- | --- |
| Noticias y documentación | Diagnóstico de 26 endpoints, 21 accesibles. Recuperación directa de HTML con huella SHA-256 en Nvidia, Apple, Fed y SEC, 4 de 4 en la segunda prueba. Las alertas en revisión enlazan las referencias que ya recopilan OFAC y FDIC. El sistema identifica qué publicaciones atribuyen información a una posible agencia común. | Una coincidencia léxica, una fecha en RSS y distintos dominios aportan indicios. Identidad del evento, momento del hecho e independencia requieren validación adicional. |
| Ponderaciones y BTC | Consulta de Invesco y State Street en eventos corporativos, con fecha y caducidad de siete días. En vivo, al 30/11/2026, Nvidia representó 6,2664 % del fondo QQQ y 5,83 % en la tabla del índice S&P 500. OKX entregó 100 operaciones y Kraken 1.000 en un sondeo. | QQQ aproxima a NAS100. S&P 500 usa el listado de mayores posiciones y las ausencias se conservan como desconocidas. Las muestras BTC tienen coberturas diferentes y se informan por separado, en USDT y USD. |
| Interpretación | Las hipótesis editoriales se etiquetan como sin verificación y quedan fuera de la confluencia. El intérprete macro existente conserva el sesgo condicional para los cinco activos con datos oficiales y consenso previo. `NASDAQ` es el identificador interno de NAS100. | La ingesta de sorpresas macro en vivo todavía carece de una unión verificable entre publicaciones iniciales y consenso previo archivado. |
| Resúmenes y alertas | Se corrigió la marca de sondeo que aplazaba la consulta de noticias en ciclos consecutivos de cinco minutos. Las pruebas simulan Asia, Londres y Nueva York, además de antigüedad, deduplicación por sesión y excepciones de envío. El resumen incluye hasta tres candidatos recientes pendientes. | El filtro de producción exige verificación para el aviso inmediato y actualmente ningún candidato se promueve automáticamente. El cron de GitHub Actions puede llegar tarde y la entrega Android necesita validación real. |
| Historia | El backtest técnico existente recorrió los cinco activos en ~58 días. Señal base, 280 observaciones, 27,9 % aciertos, IC95 % 22,9–33,4 % y retorno medio +0,03 R. El nuevo evaluador de escenarios macro exige un corte cronológico, registros disponibles en su momento y velas alineadas. | Equilibrio teórico del esquema 1:2 de 33,3 %. La muestra técnica no demuestra ventaja. Falta un archivo real de eventos, consensos y precios para medir capacidad predictiva macro. |
| Producción | CI ejecuta la suite Python y la prueba JavaScript. La automatización de publicación del workflow principal exige `refs/heads/main`. | Falta comprobar entrega real, retrasos, observabilidad del cron y comportamiento con fuentes intermitentes. La ejecución de operaciones queda aplazada. |

## Reproducción

```sh
python -m pip install -r requirements.txt pytest
python -m compileall -q agent
python -m pytest -q
node --test tests/test_lib.js
python -m agent.diagnose_sources
python -m agent.diagnose_documents
python -m agent.backtest
```

El diagnóstico de fuentes genera `source-audit.json` en el directorio de trabajo. En esta ejecución respondieron la página de acciones de OFAC y la API de quiebras de FDIC. Fallaron US Defense (403), Treasury RSS (404), FDIC RSS (403), OFAC RSS (404) y GDELT (503). El éxito en una consulta puntual mide acceso durante la ejecución.

Para evaluar el motor macro con un archivo real, ejecutar `python -m agent.news_backtest releases.jsonl --cutoff AAAA-MM-DD`. Cada línea requiere `release_ts`, `forecast_ts`, `actual_available_ts`, `decision_ts`, `event` según `agent/macro_impact.py` y `prices` por activo con `entry`, `exit`, `entry_ts` y `exit_ts`. Usar UTC Unix en segundos, el primer dato oficial disponible y consenso archivado antes de la publicación. Congelar reglas y corte antes de examinar la muestra. El horizonte fijo de una hora y la ventana de entrada de hasta 15 minutos son decisiones de evaluación. El resultado compara dirección con bases siempre alcista y siempre bajista. Es descriptivo y omite costes de ejecución.

El ensayo aislado usa `DATA_DIR` temporal y se ejecuta con el tema ntfy y las claves de modelos ausentes. Los servicios nuevos son endpoints públicos sin credenciales. La configuración de proveedores anterior depende de cuotas y planes de las cuentas; el ensayo aislado usa reglas locales.

## Evidencia del ciclo de prueba

- 119 pruebas Python y la prueba JavaScript pasaron en la ejecución local. [Suite en GitHub Actions](https://github.com/Nosfe999/agente-claudia/actions/runs/46644357198) en verde.
- El ciclo aislado terminó con precios para 5 activos, 34 de 40 feeds de noticias disponibles, 460 titulares en el arranque, 20 referencias FDIC, 10 OFAC y cero avisos enviados.
- El [diagnóstico documental en GitHub Actions](https://github.com/Nosfe999/agente-claudia/actions/runs/46644357414) recuperó Nvidia, Apple y Fed. SEC devolvió HTTP 403 en dos intentos. La comprobación estricta sigue fallando explícitamente en ese entorno. El 4 de 4 de la tabla corresponde a la ejecución local.
