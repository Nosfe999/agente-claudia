# Lectura móvil y observación prospectiva

La fuente de verdad del resumen es el registro estructurado por símbolo. La IA clasifica noticias. El texto del aviso se genera de forma determinista, incluso si los proveedores de IA fallan. El primer resumen de esta versión establece la referencia para los cambios posteriores. Los avisos históricos sin campos suficientes se conservan en data.

## Evidencia

Confirmada exige un documento original con decisión explícita, URL admisible y fecha coincidente. El verificador automático actual admite decisiones de suba o recorte de la Fed. También confirma la publicación de resultados de Apple y NVIDIA y de informes de PIB e ingresos/gastos de BEA cuando coinciden el título completo del documento, el feed oficial fechado, el dominio y la ruta del emisor. La publicación de un informe no confirma una sorpresa frente al consenso. Una petición pública solo acredita la declaración. Los titulares con atribución tienen la etiqueta «reportada por una fuente». Rumores y atribuciones desconocidas quedan «sin verificar». El número de republicaciones no aumenta la cantidad de confirmaciones. Un retorno observado requiere dos cierres fechados del mismo instrumento. Una coincidencia temporal no acredita causalidad. Las comparaciones de porcentajes automáticas cubren BTC y titulares con ventana explícita de 1, 4 o 24 horas. Los precios de referencia de futuros deben contrastarse con el rango equivalente del CFD.

## Selección y horarios

La versión sweep-m5-v1 exige un documento material reciente (10 h), precio de hasta 30 minutos, lectura de fuentes de hasta 30 minutos, impulso de cuatro horas y un extremo previo dentro de dos ATR15. Una lectura macro contemporánea en sentido contrario veta la prioridad. Hasta dos instrumentos se ordenan por distancia al extremo en ATR. Los umbrales son hipótesis sin calibrar. La fecha del nivel es el corte de las velas de la sesión de referencia. Asia conserva cobertura. El estudio usa Londres y Nueva York.

## Tres mediciones

- Calidad informativa: distribución de estados del archivo reciente, enlace documental, tiempos de verificación, publicaciones rectificadas y fuente. La etiqueta de verificación no estima probabilidad.
- Sesgo: cada prioridad aceptada congela dirección, precio disponible, fuente y hora. bias_evaluation.json compara el mismo instrumento con el cierre exacto al fin de sesión. Una observación sin cierre comparable vence como «sin datos». Este retorno bruto no es una operación.
- Ejecución: en Estudio se registra en vivo la primera oportunidad discrecional diaria tras barrido, rechazo y cierre M5 dentro del rango. El operador consigna precio de entrada del CFD, stop tras el extremo y costo estimado de ida y vuelta en unidades de precio. Para spread ya incorporado en precios bid/ask, registrar solo el costo adicional. Ambas ramas usan esos mismos valores y objetivo 3R. Se registra la primera barrera tocada o el precio al vencer la sesión, también para señales descartadas. En caso de hueco registrar el precio ejecutable. Una señal descartada consume la oportunidad de ambas ramas. No sustituirla por otra operación. La confirmación y el orden de toques requieren observación del operador; si se desconocen, dejar el caso abierto.
- Expectativa por operación = suma de R netas / operaciones cerradas del grupo. Diferencia pareada por oportunidad incluye cero para una operación filtrada. Drawdown medido en R desde el máximo acumulado. Los vencimientos entran en la expectativa. El diario prospectivo reside en el navegador. Una sola instalación y reloj correcto son necesarios para el límite diario. El contador experimental histórico 1:2 sigue en scorecard.json. No combinar versiones ni inferir rentabilidad de planes históricos.

## Entrega

Cloudflare solicita la ejecución de GitHub sobre main. El Worker no publica en ntfy. Actions serializa el ciclo y reserva cada sesión o versión del hecho mediante una referencia Git atómica antes del POST. Un conflicto con una reserva existente detiene el reenvío. El proceso libera la reserva ante un rechazo explícito de ntfy (por ejemplo, HTTP 429) para permitir el siguiente intento. Si el proceso cae entre la reserva y la publicación de data, la aceptación puede quedar desconocida. Esta política prefiere una omisión auditable a repetir el aviso; no ofrece entrega exactamente una vez. No limpiar reservas recientes. El historial de sesiones usa una ventana de 14 días; los eventos urgentes auditados se acumulan desde el despliegue. En los percentiles de sesiones, negativo significa anticipación. La aceptación es la respuesta HTTP de ntfy. El proyecto no recibe acuses del teléfono.

## Regresión

tests/fixtures/ny_20261203.json conserva el texto de producción. tests/test_decisions.py simula el POST final y dos ejecutores sobre la misma reserva. Usar python -m pytest -q, node --test tests/test*.js y python -m agent.digest_pilot. El piloto sin --send es local.
