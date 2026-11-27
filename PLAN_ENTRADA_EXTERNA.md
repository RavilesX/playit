# Plan: entrada de audio externa (micrófono / guitarra por interfaz USB)

Objetivo: elegir un dispositivo de entrada (interfaz USB, mic de la laptop…) y uno o más de sus
canales, y escucharlo mezclado con lo que suena en PlayIt, con volumen y mute propios.

Uso: **tocar o cantar encima de la canción**. Prioridad uno: **la menor latencia posible**.
La entrada también se ve en el visualizador, pero solo porque eso no agrega latencia (§3).

Fuera de alcance: grabar o exportar la mezcla, efectos (simulador de amplificador, reverb) y
compensar latencia contra la canción. Se pueden sumar después sin rehacer esto.

---

## 1. ¿Quién administra los canales? (SO, driver o aplicación)

Son tres capas y cada una hace una cosa distinta:

| Capa | Qué hace | Ejemplos |
|---|---|---|
| **Hardware + driver** | Decide **cuántos canales expone** la interfaz y cómo se llaman. Algunas traen un mezclador propio que enruta y hace *direct monitoring*. | Scarlett 2i2: 2 entradas (mic en 1, guitarra en 2). Algunos drivers de Windows la muestran como un solo dispositivo estéreo, otros como "Mic 1" y "Mic 2" por separado. Focusrite Control, MOTU CueMix. |
| **SO / servidor de audio** | Publica el dispositivo hacia las apps, **remuestrea** y **mezcla** varias apps hacia la misma salida. Puede limitar o reagrupar canales. | Linux: PipeWire (perfil "Pro Audio" = canales sueltos, "Estéreo analógico dúplex" = 1→L, 2→R). Windows: MME (máximo 2 canales), WASAPI, ASIO (en el driver, sin pasar por el SO). macOS: CoreAudio expone todos; en "Configuración de Audio MIDI" se arman dispositivos agregados. |
| **Aplicación (DAW)** | **Elige qué canales usar y cómo combinarlos**: "Entrada 1 (mono)", "Entradas 1/2 (estéreo)" o sumarlas. La "fusión" de canales que ves en un DAW la hace el DAW, no el driver. | Lo que vamos a hacer en PlayIt. |

Conclusión: PlayIt recibe del SO un dispositivo con N canales (`max_input_channels`) y la
selección y mezcla de canales es nuestra. Lo que no podemos controlar es cuántos canales
expone el driver ni el perfil del SO; eso va documentado en el README (§7).

### Antes de programar: direct monitoring

Casi todas las interfaces USB traen una perilla o botón **Direct Monitor** que mezcla la
entrada con la salida de la computadora **dentro del hardware, sin latencia**. Si PlayIt ya
sale por la interfaz (audífonos conectados ahí), eso basta para tocar encima de la canción.

La mezcla por software vale la pena cuando:
- la salida no es la interfaz (bocinas de la laptop, otra tarjeta);
- quieres volumen o mute de la entrada desde PlayIt (y algún día desde el móvil);
- la interfaz no trae direct monitor (pasa con mics USB baratos).

Bluetooth agrega 150-300 ms: con esa salida no se puede tocar en vivo, haga lo que haga PlayIt.

---

## 2. Estado actual del motor

- Un solo `sd.OutputStream` en modo **bloqueante** (`stream.write` desde `_stream_writer`),
  latencia por defecto de PortAudio (`'high'`, decenas a cientos de ms), bloques de 1024 frames.
- El stream se **destruye y recrea** en cada canción, seek, stop o pausa larga
  (`_start_streams` / `_stop_streams`). La tasa de muestreo es la de la canción (`self._sr`).
- No existe ninguna entrada de audio. `sounddevice` 0.5.5 ya está instalado y soporta
  `InputStream` y `Stream` (dúplex) con callback, así que no hace falta otra dependencia.

## 3. Decisión de arquitectura

**Stream de monitoreo independiente, no mezclarlo dentro de `_stream_writer`.**

```
 interfaz USB ──► sd.Stream dúplex (callback, latency='low') ──► salida por defecto
                     out = mezclar(in[:, canales]) * ganancia       ▲
                                                                     │ el SO suma
 stems ──► _stream_writer (bloqueante, sin cambios) ──► OutputStream ┘
```

Por qué así:
1. **Latencia.** Para tocar hacen falta menos de ~15-20 ms ida y vuelta. Meter la entrada en
   `_stream_writer` la ataría a su buffer (1024 frames + latencia `'high'`), o sea 50-200 ms:
   inservible. Un stream dúplex con callback y `latency='low'` queda en el orden de 5-20 ms
   según el SO.
2. **Sigue sonando sin canción.** Con la canción en pausa, detenida o entre temas, la entrada
   sigue sonando (para afinar o practicar). Dentro de `_stream_writer` se cortaría en cada
   seek o cambio de canción.
3. **Sin conflicto de tasas.** El monitor corre a la tasa del dispositivo (`default_samplerate`,
   casi siempre 48 kHz) y la canción a la suya (44.1 kHz). Quien mezcla los dos streams es el
   SO (PipeWire, WASAPI compartido, CoreAudio), que ya remuestrea.
4. **Sin deriva de relojes.** En dúplex PortAudio sincroniza entrada y salida en un solo
   callback. Con dos streams separados (Input + Output) haría falta un ring buffer que
   descarte o rellene muestras cuando los relojes se separan: más código y clics.
5. **Diff chico.** `_stream_writer`, que ya tiene tests, no se toca.

La entrada no pasa por el volumen maestro de PlayIt; tiene su propio control.

### Visualizador sin costo de latencia

El visualizador **no toca el camino del audio**. El callback solo copia su bloque (en mono) a
un ring buffer chico, unos 4096 samples de `np.float32`: es copiar un slice, microsegundos con
bloques de 256. La FFT nunca corre en el callback:
- **Con canción sonando:** `_stream_writer` ya llama `analyzer.process(chunk)`. Ahí se le suma
  la cola del ring **solo a lo que ve el analizador**; lo que se escribe al stream queda igual.
- **Sin canción** (pausa, detenido): un `QTimer` de ~30 ms en el hilo GUI alimenta el analizador
  solo con el ring, así se ven las barras al tocar la guitarra sola.
- Dos productores posibles en los cambios de estado, así que `process()` lleva un `Lock`.
  Sin contención casi nunca hay espera, y de todos modos no está en el camino del audio de
  entrada.
- `ponytail:` el ring se lee sin lock; una lectura a medio escribir solo afecta un cuadro del
  visualizador. La diferencia de tasa (48 kHz de la entrada contra 44.1 kHz de la canción)
  corre las barras de la entrada ~9 % en frecuencia: no se nota y no vale remuestrear para eso.

Lo que oyes no cambia. Las barras de la entrada llegan con la latencia del callback más un
cuadro de pintado, igual que las de la canción.

### Latencia mínima: perillas por SO

Prioridad del feature: **la menor latencia ida y vuelta posible**. Todo se mide con
`stream.latency` y de oído en la fase 1; no hay que adivinar.

- **Común:** `latency='low'` y `blocksize` 128/256/512 (por defecto el menor que no chasquee).
  Dentro del callback solo indexar, multiplicar, `clip` y copiar al ring.
- **Linux (PipeWire):** el quantum por defecto del grafo (1024/48000 ≈ 21 ms) puede dominar
  aunque PortAudio pida poco. Probar `PIPEWIRE_LATENCY=128/48000` en el entorno antes de
  inicializar PortAudio y medir si el plugin ALSA lo respeta. La otra opción es `hw:X,Y`
  directo para la entrada: sin pasar por PipeWire, pero toma el dispositivo en exclusiva.
- **macOS (CoreAudio):** ya es de baja latencia; basta con el `blocksize`.
- **Windows:** WASAPI compartido, ~10-30 ms. El modo **exclusivo** de WASAPI bajaría más, pero
  toma la salida para un solo stream, y la canción (que va en otro stream) dejaría de sonar.
  Usarlo obligaría a mezclar la canción dentro del callback del monitor: `_stream_writer`
  dejaría de escribir al stream y empujaría a un ring, el callback sumaría canción + entrada, y
  habría que remuestrear la canción o abrir el dispositivo a 44.1 kHz. Es un refactor grande
  del motor. **Solo si la medición en Windows con WASAPI compartido no alcanza para tocar.**
  Sin ASIO en la rueda de `sounddevice`, eso sigue siendo el techo.

**Riesgo conocido:** el dúplex con dispositivos de entrada y salida distintos no anda en todas
las APIs de host (WASAPI lo suele rechazar; MME, DirectSound, CoreAudio y ALSA vía
`pipewire`/`default` sí). Plan: probar dúplex primero; si `sd.Stream(...)` lanza
`PortAudioError`, caer a `InputStream` + `OutputStream` con una cola corta que descarte lo
viejo (`ponytail:` cola simple, con deriva puede chasquear cada tantos minutos). El respaldo
se escribe solo si las pruebas de la fase 1 en Windows lo piden.

## 4. Modelo de canales (lo que ve el usuario)

Con `n = max_input_channels` del dispositivo se genera la lista de opciones:

- `Entrada 1 (mono)`, …, `Entrada n (mono)`: un canal, centrado (va igual a L y R).
- `Entradas 1+2 (estéreo)`, `3+4`, …: par → L/R (teclado o pedalera estéreo).
- `Entradas 1+2 (mono, suma)`: mic + guitarra, ambos al centro. Es el caso de la 2i2.

Se representa como `(canales: tuple[int, ...], estéreo: bool)`. La función pura:

```python
def mix_input(indata: np.ndarray, chans: tuple[int, ...], stereo: bool,
              out_channels: int, gain: float) -> np.ndarray:
    if stereo:                       # (L, R) → columnas 0 y 1
        mixed = indata[:, chans[:2]]
    else:                            # suma de las fuentes, al centro
        mixed = indata[:, chans].sum(axis=1, keepdims=True).repeat(2, axis=1)
    out = mixed * gain
    np.clip(out, -1.0, 1.0, out=out)
    # salida con más de 2 canales: rellenar con ceros; salida mono: promediar
```

Se **suma**, no se promedia: son fuentes independientes, y promediar bajaría 6 dB al mic
cuando la guitarra está callada. El `clip` evita reventar la salida. Las ganancias por fuente
las ponen las perillas de ganancia de la interfaz; en PlayIt hay una sola ganancia de entrada.
Si hace falta balancear mic contra guitarra desde PlayIt, se agrega una ganancia por canal.

Linux: los dispositivos `pipewire` / `pulse` / `default` reportan 32-64 canales que no
significan nada. Ahí la lista se limita a 2 canales y el README explica cómo elegir la fuente
y el perfil en `pavucontrol` / `qpwgraph`. Los `hw:X,Y` exponen los canales reales, pero
toman el dispositivo en exclusiva.

## 5. Implementación por fases

### Fase 1: núcleo sin UI (`audio_input.py`, sin Qt)
- `list_input_devices()` → `[{id, name, hostapi, channels, samplerate}]`, solo los que tienen
  `max_input_channels > 0`. En Windows se filtra o se marca la API de host (el mismo
  dispositivo aparece 3-4 veces: MME, DirectSound, WASAPI, WDM-KS) y se prefiere WASAPI.
- `channel_options(n)` → lista de `(etiqueta, canales, estéreo)` (§4).
- `mix_input(...)` (§4).
- `InputMonitor`: `start(device, chans, stereo, gain, blocksize)`, `stop()`, atributos
  `gain` y `muted` que el callback lee en cada bloque (asignar un float es atómico, no hace
  falta lock), `peak` para el medidor de nivel y `latency_ms` con la latencia real
  (`stream.latency` de entrada + salida). Un `finished_callback` avisa si el dispositivo
  desaparece (USB desconectado).
- Callback mínimo: indexado numpy y multiplicar, nada de logs ni de Qt adentro. Si llega
  `status.input_overflow` / `output_underflow` se cuenta, no se imprime.
- **Perilla de calibración:** `blocksize` elegible entre 128 / 256 / 512 (por defecto 256 ≈
  5 ms a 48 kHz). Un callback Python compite por el GIL con el hilo GUI y `_stream_writer`;
  si la máquina chasquea, se sube el bloque. Eso no se adivina, se prueba en cada equipo.
- Hotplug: PortAudio solo ve dispositivos nuevos tras `sd._terminate()` + `sd._initialize()`,
  y eso **mata el stream de reproducción**. "Actualizar lista" solo se habilita si no hay
  nada sonando, o se avisa que la canción se va a detener.

### Fase 2: UI
- **Opciones → "Entrada externa…"** abre `ExternalInputDialog(BaseDialog)` en `dialogs.py`:
  combo de dispositivo, combo de canales (se recalcula al cambiar dispositivo), slider de
  ganancia, combo de latencia (bloque), **medidor de nivel** (barra que lee `peak` con un
  QTimer de 50 ms, para ver si llega señal antes de subir el volumen), latencia medida en ms,
  botón "Actualizar lista" y checkbox "Escuchar entrada".
- **Opciones → "Entrada externa activa"**, acción checkable vía `_add_action` con atajo
  **Alt+5** (sigue a Alt+1..4 de las pistas). Va replicado como `QShortcut` local en
  pantalla completa de letras, igual que Alt+1..4, y con el toast `_show_fs_track_toast`.
- Indicador en `update_status` ("Entrada: activa"), igual que "Remoto: activo".
- `closeEvent` → `input_monitor.stop()`.
- Si el dispositivo se desconecta: `finished_callback` → señal o `QTimer.singleShot(0, …)`
  hacia el hilo GUI → apagar la acción y mostrar un aviso. Nunca tocar widgets desde el callback.

### Fase 3: persistencia y seguridad
- `settings.json`: `input_device` (**nombre + hostapi, no índice**: los índices cambian al
  conectar o desconectar USB), `input_channels`, `input_stereo`, `input_gain`, `input_blocksize`.
- **El monitor arranca siempre apagado** aunque la configuración se recuerde: un mic con
  bocinas al iniciar la app es acople (feedback) inmediato. Al activarlo con una salida que no
  parezca de audífonos, se muestra un aviso de acople una vez (`input_feedback_warned`).
- Ganancia inicial baja (0.5).

### Fase 4: empaquetado y plataformas
- **macOS:** agregar `NSMicrophoneUsageDescription` al `info_plist` de `PlayIt.spec`. Sin esa
  clave, macOS entrega silencio (o mata la app) al abrir la entrada. Desde terminal el permiso
  lo pide Terminal/iTerm. Probar en el M2.
- **Windows:** Configuración → Privacidad → Micrófono debe permitir apps de escritorio, si no
  llega silencio. La rueda de `sounddevice` **no trae ASIO**: lo más bajo que hay es WASAPI
  (compartido, ~10-30 ms) o WDM-KS. Para el uso de practicar alcanza; para latencia de DAW, no.
  Documentarlo en vez de pelearlo.
- **Linux:** ninguna dependencia nueva (`portaudio19-dev` ya está). Probar con el dispositivo
  `pipewire`/`default` y con `hw:X,Y`.

### Fase 5 (opcional, más adelante): móvil
Claves aditivas en `/api/state` (`input_volume`, `input_mute`) y comandos `set_input_volume`
/ `set_input_mute`, absolutos y fuera de `NEEDS_PLAYLIST`, igual que el mezclador remoto.
No sube `PROTOCOL_VERSION`. Solo si se usa de verdad.

## 6. Tests
`tests/test_audio_input.py`, sin hardware:
- `channel_options(1)`, `(2)`, `(4)`: etiquetas y tuplas esperadas.
- `mix_input`: mono de un canal centrado, estéreo L/R, suma de dos canales sin promediar,
  `clip` a ±1, salida mono y salida de 4 canales.
- `InputMonitor` con `sd.Stream` mockeado (monkeypatch): `start` y `stop` no dejan streams
  abiertos y `muted` produce ceros.

## 7. Documentación
- README: sección "Entrada externa" con el direct monitoring primero, la tabla de §1 resumida,
  los permisos de mic en macOS y Windows, perfiles de PipeWire y el aviso de Bluetooth.
- CLAUDE.md: subsección en "Playback model" (stream independiente, por qué no va en
  `_stream_writer`, regla de no tocar Qt en el callback).
- Claves nuevas en `locales/*.json`.

## 7b. Resultados de la fase 1: Linux Mint + PreSonus AudioBox 44 VSL (2026-11-26)

`probe_entrada.py`, salida en silencio (`--ganancia 0`), 5-8 s por corrida. La latencia es la
**reportada** por PortAudio; la vuelta real falta medirla con cable (`--medir`).

| Ruta | Bloque | `latency` | Reportada | Xruns | Callback máx |
|---|---|---|---|---|---|
| `default` (PipeWire) | 128 | `'low'` | 17.4 ms | 0 | 0.8 ms |
| `default` | 128 | 0.003 | 5.8 ms | **100** | 1.1 ms |
| `default` | 128 | **0.006** | **11.6 ms** | 1 | 1.0 ms |
| `default` + canción | 128 | 0.006 | 11.6 ms | 4 (arranque) | 0.9 ms |
| `default` + canción | 256 | 0.006 | 11.6 ms | 17 | 1.0 ms |
| `hw:2,0` dúplex | 64 | 0.002 | 2.9 ms | **92 / 92** | 0.8 ms |

Conclusiones:
- **Usar PipeWire (`default`), bloque 128, `latency=0.006` explícito.** `'low'` es solo el
  mínimo por defecto de PortAudio (8.7 ms por lado), no el piso real.
- PipeWire baja el quantum del grafo a 128 @ 48 kHz (2.7 ms) cuando el monitor lo pide (visto
  en `pw-top`). `PIPEWIRE_LATENCY` no cambió nada: descartado.
- **`hw:X,Y` directo no sirve:** se abre solo si PipeWire tiene la interfaz suspendida, la toma
  en exclusiva (la canción, que sale por PipeWire, ya no podría usar esa interfaz) y aun así
  da xruns. Fuera del plan.
- El callback en Python cuesta ~1 ms con la canción sonando, contra 2.9 ms disponibles. Hay
  margen, pero una vez llegó a 2.89 ms: el bloque sigue siendo configurable.
- PipeWire publica la AudioBox como fuente de 4 canales "surround 4.0" a 48 kHz (remuestrea a
  44.1 kHz para el stream). Abriendo `default` con 4 canales se ven niveles distintos por canal
  (1 y 2 con ruido de preamplificador, 3 y 4 en silencio), así que los canales llegan separados.
  **Hay que abrir siempre todos los canales del dispositivo y elegir en numpy**: abrir 1 canal
  le deja a PipeWire hacer el downmix.
- **Confirmado con señal real** (mic en la entrada 1, Mixer de la interfaz en VSL): solo sube
  el canal 1, así que las entradas físicas llegan en orden. De oído, con bloque 128 /
  `latency=0.006`: **sin retraso perceptible y sin clics**. Con la entrada 1 saturada, el
  canal 2 sube a -33 dBFS por fuga dentro de la interfaz, algo normal: el medidor del diálogo
  debe marcar el clip en rojo para que el usuario baje la ganancia en la interfaz.
- **Prueba completa** ("Fobia - Dos Corazones", 4 stems decodificándose como en
  `_stream_writer` y voz muteada, mic encima, 40 s): **de oído sin retraso, sin clics ni
  cortes.** La sonda contó 13 xruns de salida y un pico de callback de 5.5 ms (de 2.9 ms). El
  pico coincide con el `sys.setswitchinterval` por defecto (5 ms): el hilo que decodifica
  retiene el GIL. No se oyó, así que no se toca nada.
  - **Perilla si en otra máquina sí chasquea:** primero subir el bloque a 256 (5.8 ms
    aguanta el pico); después `sys.setswitchinterval(0.001)` al activar el monitor
    (afecta a toda la app: medirlo antes de dejarlo fijo).
  - Los contadores de xruns de PortAudio sobre PipeWire cuentan eventos que no se oyen: no
    sirven como indicador para el usuario. No se muestran en la UI.
- **Valores por defecto elegidos:** `blocksize=128`, `latency=0.006`. Elegibles 64/128/256.
- **Tope de 8 canales verificado**: con `default` abierto a 8 canales y el mic en la entrada 3,
  sube el canal 3 (-6 dBFS); el 5-8 dan **cero digital exacto** (relleno de PipeWire), y las
  entradas reales sin nada conectado dan ruido de -66 a -92 dBFS. PipeWire no reacomoda por
  posición de bocina.
  - Idea para la fase 2: ocultar del combo los canales que den 0.0 exacto tras ~0.5 s. Ojo:
    una entrada digital (S/PDIF) en silencio también da cero exacto. Por eso, si se hace, solo
    se ocultan los canales posteriores al último canal con señal.
- Pendiente: repetir la sonda en Windows (WASAPI) y macOS (M2), y con la UMC404HD.

### Fase 2 en la app (2026-11-26)

- **Dentro del proceso de la app, el callback no alcanza.** Con letras, visualizador y
  acordes compartiendo el GIL, en ~2 min hubo 583 xruns y el callback llegó a 16.5 ms (de
  2.9 ms). Se oían clics, más en fullscreen. La misma sonda corriendo **en otro proceso**
  con la app en fullscreen al lado: 8 xruns en 40 s y 1 clic.
  → **La entrada corre en un proceso aparte** (`multiprocessing` spawn, `audio_input._worker_main`).
  Controles y lecturas van por memoria compartida (`MonitorCore`) y arrancar/parar por un Pipe.
  `main.py` importa Qt y la app dentro de `__main__` (el hijo lo reimporta como `__mp_main__`)
  y llama `freeze_support()` para PyInstaller.
  Resultado: 2 canciones (~8 min) cantando encima, 1 clic; 15 xruns en 6 min, callback máx 3.7 ms.
  Arranque: 224 ms el primero (lanzar el proceso), 60 ms los siguientes.
- **Elegir `hw:2,0` en el diálogo daba clics y "Invalid sample rate" al reconectar el USB.**
  → En Linux con PipeWire solo se ofrece la entrada del sistema, con nombre y canales leídos
  con `pactl`, y se migra lo guardado. Al reconectar, PipeWire la retoma sola.
- **Abierto, probablemente ajeno a PlayIt:** dos veces la canción sonó "hueca" desde el inicio,
  con la entrada apagada, y se corrigió al encender la entrada. La ruta de los stems no cambió.
  Sospecha: la AudioBox (4.0 en PipeWire, implicit feedback USB) arranca la reproducción con los
  canales desalineados y se resincroniza al abrir la captura. La AudioBox nunca se usó antes en
  esta máquina. Para diagnosticar cuando vuelva a pasar: `speaker-test -c 2 -t wav -l 1` sin
  tocar nada, y capturar el estado de PipeWire antes y después de encender la entrada.
- Pendiente: probar el ejecutable de PyInstaller (el proceso aparte depende de `freeze_support`).

## 8. Orden sugerido y verificación
1. Fase 1 + tests → prueba manual con un script de 20 líneas en cada SO: ¿abre el dúplex?,
   ¿qué latencia reporta?, ¿chasquea con bloque de 128/256? En Linux, con y sin
   `PIPEWIRE_LATENCY` y con `hw:X,Y`. Probar también con una canción sonando y el visualizador
   activo: así se cuenta la competencia por el GIL, no solo el monitor aislado.
2. Según eso, decidir si hace falta el respaldo Input + Output (§3).
3. Fases 2-4.
4. Prueba real: guitarra y mic tocando encima de una canción separada, con la voz muteada y
   el carrusel de acordes, en Linux, Windows y macOS. Hardware de prueba disponible: PreSonus
   AudioBox (4 canales) y Behringer U-PHORIA UMC404HD (4 entradas). Las dos sirven para probar
   la selección de canales sueltos, pares estéreo y suma. PlayIt no depende de ningún modelo:
   usa lo que el SO exponga.

Archivos a tocar: `audio_input.py` (nuevo), `tests/test_audio_input.py` (nuevo), `dialogs.py`,
`audio_player.py` (menú, `closeEvent`, `update_status`, atajos de pantalla completa, suma del
ring al analizador en `_stream_writer`, `QTimer` del visualizador sin canción),
`audio_visualizer.py` (`Lock` en `process`),
`PlayIt.spec`, `README.md`, `locales/*.json`, `CLAUDE.md`.
