<div align="center">

<img src="images/main_window/main_icon.png" width="120" alt="PlayIt">

# PlayIt

**Reproductor de audio con separación de pistas integrada · Audio player with built-in stem separation**

[![Versión](https://img.shields.io/badge/versión-2.7.4-blueviolet)](https://github.com/RavilesX/playit/releases/latest)
[![Licencia](https://img.shields.io/badge/licencia-GPL--3.0-blue)](LICENSE)
[![Plataformas](https://img.shields.io/badge/plataformas-Windows%20%7C%20Linux%20%7C%20macOS-informational)](#sistemas-soportados)

[Español](#español) · [English](#english)

<img src="screenshots/playit-main-playing-v2.webp" width="800" alt="PlayIt reproduciendo una canción con letras sincronizadas · PlayIt playing a song with synced lyrics">

</div>

---

## Capturas · Screenshots

<div align="center">

| Ventana principal · Main window | Letras en pantalla completa · Fullscreen lyrics |
|:---:|:---:|
| <img src="screenshots/playit-main-stop.webp" width="400" alt="Ventana principal · Main window"> | <img src="screenshots/playit-fullscreen.webp" width="400" alt="Letras en pantalla completa · Fullscreen lyrics"> |

| Separar canción · Split song | Cola de separación · Split queue | Modo remoto · Remote mode |
|:---:|:---:|:---:|
| <img src="screenshots/playit-split.webp" width="260" alt="Separar canción · Split song"> | <img src="screenshots/playit-split-queue.webp" width="260" alt="Cola de separación · Split queue"> | <img src="screenshots/playit-remote_mode.webp" width="260" alt="Modo remoto · Remote mode"> |

| Cola de reproducción · Playback queue | Acerca de · About |
|:---:|:---:|
| <img src="screenshots/playit-reproduction-queue.webp" width="480" alt="Cola de reproducción · Playback queue"> | <img src="screenshots/playit-about.webp" width="300" alt="Acerca de · About"> |

| Buscar canción · Song search | Buscar actualizaciones · Check for updates |
|:---:|:---:|
| <img src="screenshots/playit-search.webp" width="260" alt="Buscar canción · Song search"> | <img src="screenshots/playit-check-for-updates.webp" width="260" alt="Buscar actualizaciones · Check for updates"> |

</div>

---

# Español

## Descripción

PlayIt es un reproductor de audio de escritorio que separa canciones en cuatro pistas independientes (batería, voz, bajo y otros instrumentos) usando [Demucs](https://github.com/facebookresearch/demucs), y las reproduce de forma simultánea con volumen y silencio independientes por pista. Ideal para practicar un instrumento, hacer karaoke o estudiar mezclas.

### Características

- **Separación de pistas** con Demucs (modelo `htdemucs_ft`), con aceleración GPU (CUDA en NVIDIA, MPS en Apple Silicon) y cola de procesamiento, **de a una canción o por lote** (varios archivos sueltos o una carpeta entera). Acepta entrada en mp3, wav, flac, ogg, opus, m4a, aac, aiff, wma y wv; la salida siempre es mp3.
- **Reproducción multi-pista**: 4 stems sincronizados con control de volumen/mute individual.
- **Letras sincronizadas (LRC)**: descarga automática, offset ajustable, colores por intérprete y editor visual de sincronización sobre la forma de onda de la voz.
- **Acordes**: detecta los acordes (tríadas y séptimas) y la tonalidad de cada canción a partir de las pistas separadas (bajo + otros) y los muestra en un carrusel arriba de las letras —anterior, actual y siguiente, con el **diagrama de guitarra** del acorde que suena—, sincronizado con el audio. Notación americana (C, Am) o latina (Do, Lam).
- **Auto-unmute**: reactiva la voz con fundido en las secciones sin letra (modo karaoke inteligente).
- **Visualizador de audio** tipo CAVA renderizado en NumPy.
- **Entrada externa**: escuchá tu micrófono o instrumento (por una interfaz USB o la entrada de la PC) mezclado con la canción, con baja latencia, para tocar o cantar encima.
- **Modo remoto**: controlá la reproducción y el mezclador de pistas desde el teléfono con [PlayIt Mobile](https://github.com/RavilesX/playit_mobile) por Wi-Fi (emparejamiento por QR, sin salir de la red local).
- **Playlists** `.mlst` con ordenamiento por artista/título y modo aleatorio.
- **Información del archivo original**: metadata (artista, álbum, año, género, formato, kbps) guardada al separar y consultable desde la playlist.
- **Instalador de dependencias integrado**: la app detecta e instala lo que falta desde su propio menú.
- **Idioma de la interfaz**: español, inglés y portugués (Brasil), desde Opciones → Idioma. Se aplica al reiniciar y se guarda en `settings.json`; la primera vez usa el idioma del sistema (inglés si no es ninguno de los tres).

### Modo remoto (PlayIt Mobile)

Para el músico que ensaya lejos de la PC: el teléfono controla la reproducción del escritorio por Wi-Fi.

1. En el escritorio: **Opciones → Modo remoto (PlayIt Mobile)…**
2. En [PlayIt Mobile](https://github.com/RavilesX/playit_mobile): escaneá el QR que aparece (o escribí a mano la dirección y el código).
3. Desde el teléfono: play/pausa, detener, anterior, siguiente, repetir, elegir cualquier canción de la lista y mover el mezclador (volumen general, y volumen y silencio de cada pista). Lo que tocás en el teléfono se ve moverse en la ventana de la PC.

Detalles que conviene saber:

- **El audio nunca sale de la PC.** Por la red viajan la lista de canciones (texto), las carátulas y comandos de pocos bytes.
- **Sólo red local.** Ambos equipos tienen que estar en la misma Wi-Fi; el servidor rechaza conexiones que no vengan de una dirección privada. No funciona con datos móviles ni fuera de la red, y las redes de invitados con aislamiento de clientes lo bloquean.
- **El código se conserva entre reinicios**, así el teléfono se reconecta solo; si el router le cambia la IP a la PC, la vuelve a encontrar sola. **"Generar nuevo código"** desempareja cualquier teléfono anterior.
- **Sin cifrado**: el código viaja en claro por la red local. En una red doméstica o de sala de ensayo es aceptable —lo peor que puede pasar es que alguien te cambie la canción—; en una red pública, conviene generar un código nuevo al terminar.
- Windows puede pedir permiso de firewall dos veces (TCP y UDP): hay que permitirlo en **redes privadas**.
- **A la espera del teléfono**: desde la v2.2.0 el escritorio expone el control completo de la **cola de reproducción** por API (agregar, quitar, reordenar y tags); la pantalla que lo usa todavía no llega a PlayIt Mobile.

### Entrada externa (micrófono o instrumento)

Para tocar o cantar encima de la canción: PlayIt mezcla en vivo lo que entra por la interfaz de audio (o la entrada de la PC) con las pistas que tengas activas.

1. **Opciones → Entrada externa → Configurar…**
2. Elegí el dispositivo y los canales: **Entrada N (mono)** para un mic o una guitarra, **Entradas 1+2 (estéreo)** para un teclado o pedalera estéreo, o **Entradas 1+2 (mono, suma)** para mic y guitarra a la vez. El medidor muestra la señal de cada canal; si se pone **rojo**, la interfaz satura: bajá la ganancia en la perilla de la interfaz.
3. Marcá **Escuchar entrada**, o usá **Alt+5** (también en pantalla completa). El volumen de la entrada se ajusta con la **perilla chica** a la derecha del volumen general, sin abrir el diálogo; un **doble clic** sobre ella enciende o apaga la entrada.

Detalles que conviene saber:

- **Usá audífonos.** Con bocinas, un micrófono se acopla. Por eso la entrada arranca siempre apagada.
- **Perilla Mixer / Direct Monitor de la interfaz**: llevala hacia la computadora (USB / Playback / VSL) para oír solo la mezcla de PlayIt. Hacia Input oís la entrada directo por hardware, sin ningún retraso.
- **Latencia**: unos 12 ms de ida y vuelta medidos en Linux. Si oís clics, subí el **tamaño de bloque** en el mismo diálogo (más grande = algo más de retraso, más estable). Por Bluetooth (150-300 ms) no se puede tocar en vivo.
- **Linux (PipeWire)**: el diálogo lista la entrada del sistema y cada interfaz conectada, con sus canales reales. Si oís clics, agregá tu usuario al grupo `pipewire` (`sudo usermod -aG pipewire $USER`) y volvé a iniciar sesión: la entrada corre así con prioridad de tiempo real.
- **macOS**: la primera vez pide permiso de micrófono (Configuración del Sistema → Privacidad y seguridad → Micrófono).
- **Windows**: Configuración → Privacidad → Micrófono tiene que permitir el acceso a las apps de escritorio, o llega silencio. El diálogo lista las entradas **WASAPI** y **ASIO**:
  - **ASIO** (el driver de tu interfaz) es lo de menor latencia (~10 ms), pero suena por las salidas de la interfaz: usalo con los audífonos conectados a ella. El tamaño de búfer se elige en el panel del driver; quitar su "Safe Mode" baja algo más.
  - **WASAPI** suena por la salida que elijas en Windows y la sigue si la cambiás, pero el mezclador de Windows trabaja en ciclos de 10 ms: el piso queda en ~40 ms. PlayIt toma la entrada en modo exclusivo para recortar lo que se puede.
- **No graba**: solo escucha. La entrada se ve en el visualizador, pero no se guarda en ningún archivo.

## Sistemas soportados

| Sistema | Estado |
|---|---|
| Windows 10 / 11 | ✅ Probado |
| Linux (Mint, Ubuntu, openSUSE) | ✅ Probado |
| macOS (Apple Silicon) | ✅ Probado en Mac Mini M2 |
| macOS (Intel) | ⚠️ Sin binario oficial; posible desde código fuente |

## Requisitos de hardware

|  | Mínimo | Recomendado |
|---|---|---|
| CPU | Doble núcleo 64 bits | 4+ núcleos |
| RAM | 4 GB (solo reproducción) / 8 GB (separación) | 16 GB |
| GPU | No requerida | NVIDIA con CUDA, o Apple Silicon (MPS) |
| Disco | ~1 GB (app + modelos) | 3 GB+ (biblioteca separada crece ~40 MB por canción) |

Tiempos de referencia separando una canción de ~4:30 con `htdemucs_ft`:

- Apple M2 (MPS): **~3 min**
- CPU moderna sin GPU: **~12 min**

## Instalación (ejecutables)

Descarga la última versión desde [Releases](https://github.com/RavilesX/playit/releases/latest).

**Windows** — descarga `PlayIt-vX.Y.Z-windows.exe` y ejecútalo.

**Linux** — descarga `PlayIt-vX.Y.Z-linux.tar.gz`:

```bash
tar -xzf PlayIt-vX.Y.Z-linux.tar.gz
./PlayIt
```

**macOS** — descarga `PlayIt-vX.Y.Z-macos.zip`, descomprime y, como la app no está firmada, autorízala la primera vez:

```bash
xattr -cr PlayIt.app
open PlayIt.app
```

(o clic derecho sobre `PlayIt.app` → Abrir → Abrir).

#### Crear y anclar un lanzador al panel (Linux Mint)

1. Crea un archivo `PlayIt.desktop` en el escritorio con este contenido:

```ini
[Desktop Entry]
Version=1.0
Name=PlayIt
Comment=Reproductor de Audio con Demucs Integrado
Exec=/ruta/completa/hacia/PlayIt
Path=/ruta/completa/hacia/la/carpeta/donde/esta/PlayIt
Icon=/ruta/completa/hacia/el/main_icon.png
Type=Application
Terminal=false
StartupWMClass=PlayIt
```

2. Ejecuta:

```bash
mv ~/Escritorio/PlayIt.desktop ~/.local/share/applications/
```

3. Abre PlayIt desde el menú principal de Linux.
4. Clic derecho sobre el icono en el panel de tareas → "Añadir/Agregar/Anclar al panel".

### Dependencias externas

La app las detecta y ofrece instalarlas desde **Opciones → Dependencias**:

| Dependencia | Para qué | Notas |
|---|---|---|
| Python 3.10+ | Demucs | |
| FFmpeg | Decodificar/convertir audio | |
| Demucs (+ PyTorch) | Separación de pistas | En Linux y Apple Silicon se instala en un entorno propio (en Mac, nativo con MPS) automáticamente |
| CUDA (PyTorch) | Aceleración NVIDIA | Opcional; requiere GPU NVIDIA |
| Visual C++ Redistributable | Solo Windows | |

En macOS el instalador integrado requiere [Homebrew](https://brew.sh).

## Ejecución desde código fuente

**Linux**

```bash
sudo apt update
sudo apt install python3 python3-pip python3-venv ffmpeg portaudio19-dev libsndfile1 libxcb-cursor0
git clone https://github.com/RavilesX/playit.git && cd playit
python3 -m venv venv && source venv/bin/activate
pip install PyQt6 sounddevice soundfile numpy requests mutagen Pillow psutil syncedlyrics qrcode onnxruntime
python3 main.py
```

`portaudio19-dev` y `libsndfile1` son el backend de audio de `sounddevice`/`soundfile`; en Windows y macOS los wheels de pip ya los incluyen. `qrcode` es opcional: sin él, el modo remoto se empareja escribiendo la dirección y el código a mano. `onnxruntime` también: sin él no se detectan acordes (un `chords.json` existente se sigue mostrando).

**macOS**

```bash
brew install ffmpeg
git clone https://github.com/RavilesX/playit.git && cd playit
python3 -m venv venv && source venv/bin/activate
pip install PyQt6 sounddevice soundfile numpy requests mutagen Pillow psutil syncedlyrics qrcode onnxruntime
python3 main.py
```

**Windows** (con [Python 3.10+](https://www.python.org/downloads/) y [FFmpeg](https://ffmpeg.org) instalados)

```powershell
git clone https://github.com/RavilesX/playit.git; cd playit
python -m venv venv; .\venv\Scripts\activate
pip install PyQt6 sounddevice soundfile numpy requests mutagen Pillow psutil syncedlyrics qrcode onnxruntime
python main.py
```

### Tests y build

```bash
pip install pytest pytest-qt pyinstaller
pytest                      # suite de pruebas (headless)
pyinstaller PlayIt.spec     # genera el ejecutable (PlayIt.app en macOS)
```

## Versión actual

**v2.7.4** — **Linux: instalar Demucs y CUDA desde la app vuelve a funcionar**: en distribuciones recientes (Mint 22, Ubuntu 24.04) la instalación fallaba porque el sistema no permite `pip install` sobre su Python. Ahora PlayIt instala en un entorno propio (`~/.local/share/PlayIt/demucs_env`) y pide la contraseña en una ventana cuando necesita instalar paquetes del sistema.

**v2.7.3** — **Linux: el binario vuelve a abrir**: el de v2.7.2 exigía glibc 2.43 y no arrancaba en distribuciones anteriores (Ubuntu 24.04, Mint 22).

**v2.7.2** — **Corrección al cargar carpetas**: al seleccionar una carpeta con canciones que ya tienen acordes, PlayIt ya no muestra errores al leer `chords.json`.

**v2.7.1** — **Windows: audio que sigue a la salida y entrada externa sin ruido**: al cambiar la salida de audio en Windows (por ejemplo, de la interfaz a los audífonos de la laptop) PlayIt ahora la sigue, también a mitad de canción; antes se quedaba en la que estaba al abrir. La entrada externa dejaba de sonar con ruido: usa **WASAPI**, que sigue a la salida de Windows (~40 ms, el piso del mezclador de Windows), o **ASIO** con audífonos en la interfaz (~10 ms). El diálogo muestra la latencia de la entrada y de la salida por separado.

**v2.7.0** — **toca encima de la canción**: nueva **entrada externa** para escuchar tu micrófono o instrumento (por una interfaz USB o la entrada de la PC) mezclado con las pistas que tengas activas, con baja latencia (~12 ms en Linux). En **Opciones → Entrada externa** eliges dispositivo y canales (mono, par estéreo o suma de dos) y ves el nivel de cada canal; **Alt+5** la enciende, y una **perilla** junto al volumen general ajusta su nivel (doble clic para encender o apagar). La entrada se ve en el visualizador y arranca siempre apagada para evitar acoples. Probada en Linux; en Windows y macOS todavía sin probar con hardware.

**v2.6.1** — **acordes mejor sincronizados y sin ruido**: el acorde nuevo ahora aparece en el carrusel justo cuando suena (se quitó la animación de deslizamiento y se compensa la latencia de la salida de audio). Los cambios de acorde demasiado rápidos para tocarlos —casi siempre adornos del bajo, no cambios reales— ya no se muestran: por defecto se ocultan los menores de 0.8 s, y el umbral se ajusta en **Opciones → Acordes → Ocultar cambios rápidos** (de "No ocultar" a 1.5 s). Funciona con las canciones ya analizadas, sin volver a detectar.

**v2.6.0** — **carrusel de acordes renovado y con séptimas**: el carrusel deja la esquina —donde se encimaba con el título— y ocupa el lugar del encabezado de artista y canción (que ya se ven en la barra de título), más compacto, sobre todo en pantalla completa. Muestra la tonalidad, tarjetas para el acorde anterior, el actual y el siguiente, y un **diagrama de guitarra** del acorde que suena, con cejillas, cuerdas al aire y sin tocar. La detección ahora distingue **acordes con séptima** (G7, Cmaj7, Am7, Bm7b5, Bdim7), cada uno con su diagrama. Las canciones analizadas con la versión anterior conservan sus tríadas hasta usar **"Detectar acordes de nuevo"** en el clic derecho de la playlist.

**v2.5.0** — **acordes junto a las letras**: al separar una canción, PlayIt detecta sus acordes básicos y su tonalidad a partir del bajo y los demás instrumentos (sin la batería ni la voz), y los muestra en un **carrusel en la esquina de la pantalla de letras** con el acorde anterior, el actual y el siguiente, sincronizado con el audio (también en pantalla completa). Las reglas de teoría musical simplifican el resultado: tríadas, nombres según la tonalidad (Sib en Fa mayor, no La#) y sin cambios fugaces. Se activa o desactiva desde **Opciones → Acordes**, donde también se elige la notación **americana (C, Am) o latina (Do, Lam)**. Las canciones separadas antes se analizan solas la primera vez que suenan (~2 s), y el clic derecho en la playlist ofrece **"Detectar acordes de nuevo"**. Usa el modelo ChordNet de [ChordMini](https://github.com/ptnghia-j/ChordMini) (MIT) con `onnxruntime`, incluido en los ejecutables; el resultado se guarda en `chords.json` junto a la letra.

**v2.4.4** — **el editor de letras abre donde ibas**: al abrir el editor de sincronización, el cursor y la vista quedan en la posición exacta de la reproducción, listos para continuar con la barra espaciadora. Además se **retira la descarga desde YouTube (yt-dlp)** por su inconsistencia (depende de un tercero que cambia seguido); los demás flujos no cambian.

**v2.4.3** — **instalación de Demucs más robusta**: la versión nueva de Demucs (4.1.0) ya no trae `numpy`, y la instalación terminaba en error al descargar el modelo; ahora PlayIt lo instala junto con Demucs. Reintentar una instalación (o una descarga de YouTube) que había fallado ya no cierra la aplicación de golpe, y el menú **Dependencias** espera a que termine la comprobación inicial en vez de ofrecer por unos segundos instalar lo que ya está instalado.

**v2.4.2** — **instalador de Python en Windows**: en un Windows recién instalado, **"Instalar Python"** aparecía deshabilitado aunque no hubiera Python —el alias `python.exe` de la Microsoft Store que trae winget se tomaba por una instalación real— y eso impedía instalar Demucs. Ahora se comprueba que Python de verdad funcione, y lo que se instala desde **Opciones → Dependencias** queda disponible sin tener que reiniciar PlayIt.

**v2.4.1** — **ayuda en el editor de letras**: un botón **"?"** abre el resumen de todos los atajos y gestos del editor (reproducción, líneas, selección, navegación y búsqueda, historial). En la cola de separación, el clic derecho sobre un trabajo pendiente permite **eliminarlo de la cola** o **moverlo al principio**. Además, en "Administrar cola" Enter ya solo confirma la tag (antes abría el diálogo de guardar playlist) y elegir una sugerencia no descarta lo escrito.

**v2.4.0** — **PlayIt en tres idiomas**: la interfaz ahora está en **español, inglés y portugués (Brasil)**, y se elige desde **Opciones → Idioma** (se aplica al reiniciar). La primera vez arranca en el idioma del sistema, o en inglés si no es ninguno de los tres; también se traducen los botones propios de Qt (Sí/No/Cancelar), la fecha de la barra de estado y las tags sugeridas de la cola, que el auto-mute entiende en cualquier idioma. El diálogo de dividir se renovó: **iconos de archivo y carpeta lado a lado** y un formulario más compacto. Además, los diálogos ya se pueden **mover fuera de la ventana principal**, el selector de archivos muestra los que tienen la extensión en mayúsculas (`.MP3`, `.WAV`…), y se corrigieron un cierre inesperado en el diálogo de la cola y el desplazamiento horizontal con la rueda del mouse.

**v2.3.0** — **más fluida y liviana**: la reproducción ya no carga las pistas completas en memoria, las lee del disco mientras suenan. Cambiar de canción pasa de congelar la ventana ~1 s a ser instantáneo, cada canción deja de ocupar ~270 MB de RAM y arrastrar la barra de progreso responde al momento. Al terminar cada separación se agrega solo la canción nueva, sin re-escanear toda la biblioteca (con bibliotecas grandes eso también congelaba la ventana). La barra de estado muestra las operaciones largas —instalar una dependencia, descargar, buscar letras o actualizaciones— **mientras duran**, sin tapar el resto, y la hora ahora avanza sola. En el diálogo de dividir, **un solo botón** sirve para elegir uno o varios archivos (varios arrancan el lote). Por dentro, el código principal se reorganizó en módulos más chicos.

**v2.2.0** — **separación por lote**: el diálogo de dividir suma **"Varios archivos…"** y **"Carpeta…"** (recursiva), para encolar una biblioteca entera de una sentada. El artista y la canción salen solos del nombre de cada archivo (`Artista - Canción`); por los que no cumplen el patrón se pregunta **antes de arrancar**, uno por uno, con la opción de omitir ese archivo o cancelar el lote —así nadie tiene que quedarse frente a la pantalla mientras corre—. Avisa también cuando dos archivos del lote resuelven al mismo nombre, porque uno pisaría al otro. Con **"Cronometrar proceso"** marcado, el lote ya no saca un aviso por canción: al terminar muestra un único resumen con el tiempo de cada una, el total, el promedio y el dispositivo usado. Incluye además el **punto morado** en la playlist para las canciones encoladas y el arreglo del arrastre de la barra de progreso.

**v2.1.1** — **cola de reproducción**: clic derecho en la playlist para "Agregar a la cola" o "Eliminar de la cola" (funciona también con varias canciones seleccionadas a la vez), y "Administrar cola" abre un grid donde se reordena arrastrando filas, se quitan canciones sin tocar la playlist, y cada una puede llevar **tags** editables (Batería/Bajo/Voz/Otros o texto libre, con un desplegable de sugerencias). Si una canción encolada tiene alguna de esas tags, al reproducirse **mutea automáticamente esa pista y enciende las demás**. La cola también se puede **exportar** a una playlist `.mlst` con un clic. Historial completo en [Releases](https://github.com/RavilesX/playit/releases).

## Contacto

- **Autor**: Ricardo Aviles Sanders (RavilesX)
- **Email**: ravilesx@gmail.com
- **GitHub**: [github.com/RavilesX](https://github.com/RavilesX)

Reportes de bugs y sugerencias: [Issues](https://github.com/RavilesX/playit/issues).

## Licencia

[GPL-3.0](https://www.gnu.org/licenses/gpl-3.0.html) © 2025-2026 Ricardo Aviles Sanders

---

# English

## Overview

PlayIt is a desktop audio player that splits songs into four independent stems (drums, vocals, bass and other instruments) using [Demucs](https://github.com/facebookresearch/demucs), and plays them back simultaneously with per-stem volume and mute. Great for practicing an instrument, karaoke, or studying mixes.

### Features

- **Stem separation** with Demucs (`htdemucs_ft` model), GPU-accelerated (CUDA on NVIDIA, MPS on Apple Silicon), with a processing queue, **one song at a time or in batches** (many files or a whole folder). Input can be mp3, wav, flac, ogg, opus, m4a, aac, aiff, wma or wv; output is always mp3.
- **Multi-stem playback**: 4 synchronized stems with individual volume/mute.
- **Synced lyrics (LRC)**: automatic fetching, adjustable offset, per-singer colors, and a visual sync editor over the vocals waveform.
- **Chords**: detects each song's chords (triads and sevenths) and key from the separated stems (bass + other) and shows them in a carousel above the lyrics —previous, current and next, with a **guitar diagram** of the chord being played—, synced to the audio. American (C, Am) or Latin (Do, Lam) notation.
- **Auto-unmute**: fades vocals back in during sections without lyrics (smart karaoke mode).
- **CAVA-style audio visualizer** rendered in NumPy.
- **External input**: hear your microphone or instrument (through a USB interface or the computer's input) mixed with the song, at low latency, to play or sing along.
- **Remote mode**: control playback and the stem mixer from your phone with [PlayIt Mobile](https://github.com/RavilesX/playit_mobile) over Wi-Fi (QR pairing, never leaves the local network).
- **`.mlst` playlists** with artist/title sorting and a random mode.
- **Source file info**: metadata (artist, album, year, genre, format, kbps) saved at split time and viewable from the playlist.
- **Built-in dependency installer**: the app detects and installs what's missing from its own menu.
- **Interface language**: Spanish, English and Portuguese (Brazil), from Options → Language ("Opciones → Idioma" in a Spanish UI). It applies on restart and is stored in `settings.json`; on first launch it follows the system language (English if it is none of the three).

### Remote mode (PlayIt Mobile)

For the musician rehearsing away from the computer: the phone drives desktop playback over Wi-Fi.

1. On the desktop: **Opciones → Modo remoto (PlayIt Mobile)…**
2. In [PlayIt Mobile](https://github.com/RavilesX/playit_mobile): scan the QR code shown (or type the address and code by hand).
3. From the phone: play/pause, stop, previous, next, repeat, pick any song in the list, and work the mixer (master volume, plus per-stem volume and mute). What you touch on the phone moves on the PC window too.

Worth knowing:

- **Audio never leaves the PC.** Only the track list (text), cover art and a few bytes of commands travel over the network.
- **Local network only.** Both devices must be on the same Wi-Fi; the server rejects connections from non-private addresses. It won't work over mobile data or outside the network, and guest networks with client isolation block it.
- **The code survives restarts**, so the phone reconnects on its own; if the router changes the PC's IP, it finds it again by itself. **"Generar nuevo código"** unpairs any previously paired phone.
- **No encryption**: the code travels in the clear over the local network. Fine at home or in a rehearsal room —worst case someone skips your song—; on a public network, generate a new code when you're done.
- Windows may ask for firewall permission twice (TCP and UDP); allow it on **private networks**.
- **Waiting on the phone**: as of v2.2.0 the desktop exposes full **playback queue** control over the API (add, remove, reorder, tags); the screen that uses it hasn't shipped in PlayIt Mobile yet.

### External input (microphone or instrument)

To play or sing along: PlayIt mixes, live, whatever comes in through your audio interface (or the computer's input) with the stems you have active.

1. **Opciones → Entrada externa → Configurar…** ("Options → External input → Configure…" in an English UI)
2. Pick the device and channels: **Input N (mono)** for a mic or a guitar, **Inputs 1+2 (stereo)** for a stereo keyboard or pedalboard, or **Inputs 1+2 (mono, summed)** for mic and guitar together. The meter shows each channel's signal; if it turns **red**, the interface is clipping: lower the gain knob on the interface.
3. Check **Monitor input**, or press **Alt+5** (works in fullscreen too). The input volume is on the **small knob** right of the master volume, no need to open the dialog; **double-click** it to turn the input on or off.

Worth knowing:

- **Use headphones.** With speakers, a microphone will feed back. That's why the input always starts off.
- **The interface's Mixer / Direct Monitor knob**: turn it toward the computer (USB / Playback / VSL) to hear only PlayIt's mix. Toward Input you hear the input directly in hardware, with no delay at all.
- **Latency**: about 12 ms round trip, measured on Linux. If you hear clicks, raise the **block size** in the same dialog (bigger = slightly more delay, more stable). Over Bluetooth (150-300 ms) live playing isn't possible.
- **Linux (PipeWire)**: the dialog lists the system input and every connected interface, with its real channels. If you hear clicks, add your user to the `pipewire` group (`sudo usermod -aG pipewire $USER`) and log in again: the input then runs at real-time priority.
- **macOS**: asks for microphone permission the first time (System Settings → Privacy & Security → Microphone).
- **Windows**: Settings → Privacy → Microphone must allow desktop apps, or you get silence. The dialog lists **WASAPI** and **ASIO** inputs:
  - **ASIO** (your interface's driver) has the lowest latency (~10 ms), but plays through the interface's outputs: use it with headphones plugged into the interface. The buffer size is set in the driver's control panel; turning off its "Safe Mode" lowers it a bit more.
  - **WASAPI** plays through the output you pick in Windows and follows it if you change it, but the Windows mixer works in 10 ms cycles: the floor is ~40 ms. PlayIt opens the input in exclusive mode to trim what it can.
- **It doesn't record**: it only monitors. The input shows in the visualizer, but nothing is saved to a file.

## Supported systems

| System | Status |
|---|---|
| Windows 10 / 11 | ✅ Tested |
| Linux (Mint, Ubuntu, openSUSE) | ✅ Tested |
| macOS (Apple Silicon) | ✅ Tested on a Mac Mini M2 |
| macOS (Intel) | ⚠️ No official binary; possible from source |

## Hardware requirements

|  | Minimum | Recommended |
|---|---|---|
| CPU | 64-bit dual core | 4+ cores |
| RAM | 4 GB (playback only) / 8 GB (separation) | 16 GB |
| GPU | Not required | NVIDIA with CUDA, or Apple Silicon (MPS) |
| Disk | ~1 GB (app + models) | 3 GB+ (separated library grows ~40 MB per song) |

Reference times separating a ~4:30 song with `htdemucs_ft`:

- Apple M2 (MPS): **~3 min**
- Modern CPU, no GPU: **~12 min**

## Installation (binaries)

Download the latest version from [Releases](https://github.com/RavilesX/playit/releases/latest).

**Windows** — download `PlayIt-vX.Y.Z-windows.exe` and run it.

**Linux** — download `PlayIt-vX.Y.Z-linux.tar.gz`:

```bash
tar -xzf PlayIt-vX.Y.Z-linux.tar.gz
./PlayIt
```

**macOS** — download `PlayIt-vX.Y.Z-macos.zip`, unzip it and, since the app is unsigned, authorize it on first launch:

```bash
xattr -cr PlayIt.app
open PlayIt.app
```

(or right-click `PlayIt.app` → Open → Open).

#### Create and pin a launcher to the panel (Linux Mint)

1. Create a `PlayIt.desktop` file on the desktop with this content:

```ini
[Desktop Entry]
Version=1.0
Name=PlayIt
Comment=Audio Player with Integrated Demucs
Exec=/full/path/to/PlayIt
Path=/full/path/to/the/folder/containing/PlayIt
Icon=/full/path/to/main_icon.png
Type=Application
Terminal=false
StartupWMClass=PlayIt
```

2. Run:

```bash
mv ~/Desktop/PlayIt.desktop ~/.local/share/applications/
```

3. Open PlayIt from the Linux main menu.
4. Right-click the icon in the taskbar panel → "Add/Pin to panel".

### External dependencies

The app detects them and offers to install them from **Opciones → Dependencias**:

| Dependency | Purpose | Notes |
|---|---|---|
| Python 3.10+ | Demucs | |
| FFmpeg | Audio decoding/conversion | |
| Demucs (+ PyTorch) | Stem separation | On Linux and Apple Silicon it installs into its own venv (native with MPS on Mac) automatically |
| CUDA (PyTorch) | NVIDIA acceleration | Optional; requires an NVIDIA GPU |
| Visual C++ Redistributable | Windows only | |

On macOS the built-in installer requires [Homebrew](https://brew.sh).

## Running from source

**Linux**

```bash
sudo apt update
sudo apt install python3 python3-pip python3-venv ffmpeg portaudio19-dev libsndfile1 libxcb-cursor0
git clone https://github.com/RavilesX/playit.git && cd playit
python3 -m venv venv && source venv/bin/activate
pip install PyQt6 sounddevice soundfile numpy requests mutagen Pillow psutil syncedlyrics qrcode onnxruntime
python3 main.py
```

`portaudio19-dev` and `libsndfile1` are the audio backend for `sounddevice`/`soundfile`; on Windows and macOS the pip wheels already bundle them. `qrcode` is optional: without it, remote mode is paired by typing the address and code by hand. `onnxruntime` is optional too: without it chords are not detected (an existing `chords.json` is still shown).

**macOS**

```bash
brew install ffmpeg
git clone https://github.com/RavilesX/playit.git && cd playit
python3 -m venv venv && source venv/bin/activate
pip install PyQt6 sounddevice soundfile numpy requests mutagen Pillow psutil syncedlyrics qrcode onnxruntime
python3 main.py
```

**Windows** (with [Python 3.10+](https://www.python.org/downloads/) and [FFmpeg](https://ffmpeg.org) installed)

```powershell
git clone https://github.com/RavilesX/playit.git; cd playit
python -m venv venv; .\venv\Scripts\activate
pip install PyQt6 sounddevice soundfile numpy requests mutagen Pillow psutil syncedlyrics qrcode onnxruntime
python main.py
```

### Tests and build

```bash
pip install pytest pytest-qt pyinstaller
pytest                      # test suite (headless)
pyinstaller PlayIt.spec     # builds the executable (PlayIt.app on macOS)
```

## Current version

**v2.7.4** — **Linux: installing Demucs and CUDA from the app works again**: on recent distributions (Mint 22, Ubuntu 24.04) installation failed because the system does not allow `pip install` on its Python. PlayIt now installs into its own environment (`~/.local/share/PlayIt/demucs_env`) and asks for your password in a window when it needs to install system packages.

**v2.7.3** — **Linux: the binary opens again**: the v2.7.2 one required glibc 2.43 and did not start on older distributions (Ubuntu 24.04, Mint 22).

**v2.7.2** — **Folder loading fix**: selecting a folder with songs that already have chords no longer shows errors from reading `chords.json`.

**v2.7.1** — **Windows: audio follows the output, and the external input is noise-free**: when you change the audio output in Windows (say, from the interface to the laptop's headphones) PlayIt now follows it, even mid-song; before, it stayed on the one active at startup. The external input no longer sounds noisy: it uses **WASAPI**, which follows the Windows output (~40 ms, the Windows mixer's floor), or **ASIO** with headphones on the interface (~10 ms). The dialog shows input and output latency separately.

**v2.7.0** — **play along with the song**: new **external input** to hear your microphone or instrument (through a USB interface or the computer's input) mixed with the stems you have active, at low latency (~12 ms on Linux). Under **Options → External input** you pick the device and channels (mono, stereo pair or two summed) and see each channel's level; **Alt+5** turns it on, and a **knob** next to the master volume sets its level (double-click to turn it on or off). The input shows in the visualizer and always starts off to avoid feedback. Tested on Linux; not yet tested with hardware on Windows and macOS.

**v2.6.1** — **chords better in sync and less noisy**: the new chord now shows up in the carousel right as it sounds (the slide animation was removed and audio output latency is compensated). Chord changes too fast to play —mostly bass embellishments, not real changes— are no longer shown: changes shorter than 0.8 s are hidden by default, and the threshold is set in **Options → Chords → Hide quick changes** (from "Don't hide" to 1.5 s). It works with already-analyzed songs, no re-detection needed.

**v2.6.0** — **redesigned chord carousel, now with sevenths**: the carousel leaves the corner —where it overlapped the title— and takes the place of the artist/song header (already shown in the title bar), more compact, especially in fullscreen. It shows the key, cards for the previous, current and next chord, and a **guitar diagram** of the chord being played, with barres, open and muted strings. Detection now tells apart **seventh chords** (G7, Cmaj7, Am7, Bm7b5, Bdim7), each with its own diagram. Songs analyzed with the previous version keep their triads until you use **"Detect chords again"** from the playlist's right-click menu.

**v2.5.0** — **chords next to the lyrics**: when a song is separated, PlayIt detects its basic chords and key from the bass and the other instruments (no drums or vocals) and shows them in a **carousel in the corner of the lyrics view** with the previous, current and next chord, synced to the audio (fullscreen too). Music-theory rules keep it simple: triads, names spelled for the key (Bb in F major, not A#) and no fleeting changes. Toggle it from **Options → Chords**, where you also pick **American (C, Am) or Latin (Do, Lam)** notation. Songs separated earlier are analyzed automatically the first time they play (~2 s), and right-clicking the playlist offers **"Detect chords again"**. It uses the ChordNet model from [ChordMini](https://github.com/ptnghia-j/ChordMini) (MIT) with `onnxruntime`, bundled in the binaries; the result is saved as `chords.json` next to the lyrics.

**v2.4.4** — **the lyrics editor opens where you were**: opening the sync editor now puts the cursor and the view at the exact playback position, ready to continue with the space bar. Also, **YouTube download (yt-dlp) was removed** because it was unreliable (it depends on a third party that changes often); everything else is unchanged.

**v2.4.3** — **sturdier Demucs installation**: the new Demucs release (4.1.0) no longer pulls in `numpy`, so the installation ended with an error while downloading the model; PlayIt now installs it alongside Demucs. Retrying an installation (or a YouTube download) that had failed no longer makes the app close abruptly, and the **Dependencies** menu waits for the startup check to finish instead of briefly offering to install what is already there.

**v2.4.2** — **Python installer on Windows**: on a fresh Windows install, **"Install Python"** showed up disabled even with no Python present —the Microsoft Store `python.exe` alias that ships with winget was mistaken for a real installation— which blocked installing Demucs. PlayIt now checks that Python actually runs, and whatever is installed from **Options → Dependencies** is available without restarting PlayIt.

**v2.4.1** — **help in the lyrics editor**: a **"?"** button opens a summary of every editor shortcut and gesture (playback, lines, selection, navigation and search, history). In the separation queue, right-clicking a pending job lets you **remove it from the queue** or **move it to the front**. Also, in "Manage queue" Enter now only confirms the tag (it used to open the save-playlist dialog) and picking a suggestion no longer discards what was typed.

**v2.4.0** — **PlayIt in three languages**: the interface is now available in **Spanish, English and Portuguese (Brazil)**, selectable from **Options → Language** (applies on restart). On first launch it follows the system language, or English if it is none of the three; Qt's own buttons (Yes/No/Cancel), the status bar date and the queue's suggested tags are translated too, and auto-mute understands those tags in any language. The split dialog was redesigned: **file and folder icons side by side** and a more compact form. Dialogs can now also be **moved outside the main window**, the file picker shows files with upper-case extensions (`.MP3`, `.WAV`…), and a crash in the queue dialog and horizontal mouse-wheel scrolling were fixed.

**v2.3.0** — **smoother and lighter**: playback no longer loads whole stems into memory, it reads them from disk as they play. Switching songs goes from freezing the window for ~1 s to instant, each song no longer takes ~270 MB of RAM, and dragging the progress bar responds right away. When a separation finishes only the new song is added, instead of rescanning the whole library (which also froze the window on large libraries). The status bar shows long operations —installing a dependency, downloading, looking up lyrics or updates— **for as long as they run**, without hiding the rest, and the clock now ticks on its own. In the split dialog, **a single button** picks one or many files (many start a batch). Under the hood, the main code was reorganized into smaller modules.

**v2.2.0** — **batch separation**: the split dialog gains **"Varios archivos…"** and **"Carpeta…"** (recursive), so a whole library can be queued in one sitting. Artist and song are taken from each filename (`Artista - Canción`); the ones that don't match the pattern are asked for **before anything starts**, one by one, with the option to skip that file or cancel the batch —so nobody has to sit in front of the screen while it runs—. It also warns when two files in the batch resolve to the same name, since one would overwrite the other. With **"Cronometrar proceso"** checked, a batch no longer pops a dialog per song: when it finishes it shows a single summary with each song's time, the total, the average and the device used. Also included: the **purple dot** marking queued songs in the playlist, and a fix for dragging the progress bar.

**v2.1.1** — **playback queue**: right-click a playlist entry for "Agregar a la cola" / "Eliminar de la cola" (works with multiple songs selected at once), and "Administrar cola" opens a grid where you reorder by dragging rows, remove songs without touching the playlist, and tag each one (Batería/Bajo/Voz/Otros or free text, with a suggestion dropdown). If a queued song carries one of those tags, playing it **automatically mutes that stem and unmutes the rest**. The queue can also be **exported** to a `.mlst` playlist with one click. Full history in [Releases](https://github.com/RavilesX/playit/releases).

## Contact

- **Author**: Ricardo Aviles Sanders (RavilesX)
- **Email**: ravilesx@gmail.com
- **GitHub**: [github.com/RavilesX](https://github.com/RavilesX)

Bug reports and suggestions: [Issues](https://github.com/RavilesX/playit/issues).

## License

[GPL-3.0](https://www.gnu.org/licenses/gpl-3.0.html) © 2025-2026 Ricardo Aviles Sanders
