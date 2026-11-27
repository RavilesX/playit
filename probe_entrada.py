"""Sonda de entrada de audio: mide latencia y estabilidad antes de integrar en PlayIt.

Prueba temporal (fase 1 de PLAN_ENTRADA_EXTERNA.md), no es parte de la app.

Ejemplos:
  python3 probe_entrada.py --listar
  python3 probe_entrada.py --entrada UMC --canales 1 --bloque 256
  python3 probe_entrada.py --entrada UMC --canales 1,2 --bloque 128 --cancion ruta/other.mp3
  python3 probe_entrada.py --entrada UMC --canales 1 --medir      # cable salida→entrada 1
  PIPEWIRE_LATENCY=128/48000 python3 probe_entrada.py --entrada pipewire --canales 1

  --canales 1,2           suma mono al centro (mic + guitarra)
  --canales 1,2 --estereo  1→L, 2→R
"""
import argparse
import os
import sys
import threading
import time

import numpy as np
import sounddevice as sd


def listar():
    apis = sd.query_hostapis()
    din, dout = sd.default.device
    print("ENTRADAS:")
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            mark = "*" if i == din else " "
            print(f" {mark}{i:3d}  {d['name']}  [{apis[d['hostapi']]['name']}]  "
                  f"{d['max_input_channels']} canales  {d['default_samplerate']:.0f} Hz")
    print("SALIDAS:")
    for i, d in enumerate(sd.query_devices()):
        if d["max_output_channels"] > 0:
            mark = "*" if i == dout else " "
            print(f" {mark}{i:3d}  {d['name']}  [{apis[d['hostapi']]['name']}]  "
                  f"{d['max_output_channels']} canales  {d['default_samplerate']:.0f} Hz")
    print("(* = por defecto del SO)")


def buscar(spec, kind):
    """Índice numérico o fragmento del nombre (sin mayúsculas)."""
    if spec is None:
        return None
    if spec.isdigit():
        return int(spec)
    key = f"max_{kind}_channels"
    for i, d in enumerate(sd.query_devices()):
        if spec.lower() in d["name"].lower() and d[key] > 0:
            return i
    sys.exit(f"No hay dispositivo de {kind} que contenga '{spec}'. Usa --listar.")


def hilo_cancion(path, stop, sin_voz=False):
    """Imita a PlayIt: escritura bloqueante de 1024 frames + FFT tipo visualizador.

    `path` puede ser un archivo o la carpeta de una canción separada (mezcla los 4 stems
    de `separated/`, como `_stream_writer`)."""
    import pathlib

    import soundfile as sf
    p = pathlib.Path(path)
    if p.is_dir():
        sep = p / "separated" if (p / "separated").is_dir() else p
        paths = [sep / f"{t}.mp3" for t in ("drums", "vocals", "bass", "other")]
    else:
        paths = [p]
    files = [sf.SoundFile(str(x)) for x in paths]
    st = sd.OutputStream(samplerate=files[0].samplerate, channels=files[0].channels,
                         dtype="float32")
    st.start()
    try:
        while not stop.is_set():
            blocks = [f.read(1024, dtype="float32", always_2d=True) for f in files]
            n = min(len(b) for b in blocks)
            if n == 0:
                for f in files:
                    f.seek(0)
                continue
            # Como PlayIt: la voz muteada se lee igual (todos avanzan juntos), no se suma
            mix = sum(b[:n] for x, b in zip(paths, blocks)
                      if not (sin_voz and x.stem == "vocals")) * (0.5 / len(blocks) ** 0.5)
            np.abs(np.fft.rfft(np.resize(mix.mean(axis=1), 2048)))
            st.write(mix)
    finally:
        st.stop()
        st.close()
        for f in files:
            f.close()


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--listar", action="store_true")
    p.add_argument("--entrada", help="índice o parte del nombre")
    p.add_argument("--salida", help="índice o parte del nombre (por defecto la del SO)")
    p.add_argument("--canales", default="1", help="1-based, separados por coma")
    p.add_argument("--estereo", action="store_true")
    p.add_argument("--abrir", type=int, help="canales a abrir del dispositivo (para ver"
                   " el nivel de cada uno; por defecto el mayor de --canales)")
    p.add_argument("--bloque", type=int, default=256)
    p.add_argument("--latencia", default="low", help="low | high | segundos")
    p.add_argument("--tasa", type=float, help="Hz (por defecto la de la entrada)")
    p.add_argument("--ganancia", type=float, default=0.5)
    p.add_argument("--cancion", help="archivo de audio a reproducir en paralelo")
    p.add_argument("--sin-voz", action="store_true", help="con --cancion carpeta: mutea vocals")
    p.add_argument("--medir", action="store_true",
                   help="manda clics y mide la vuelta real (cable salida→entrada)")
    p.add_argument("--umbral", type=float, default=0.1)
    p.add_argument("--segundos", type=float, default=0, help="0 = hasta Ctrl+C")
    a = p.parse_args()

    if a.listar:
        listar()
        return

    din = buscar(a.entrada, "input")
    dout = buscar(a.salida, "output")
    info_in = sd.query_devices(din, "input")
    info_out = sd.query_devices(dout, "output")
    chans = [int(c) - 1 for c in a.canales.split(",")]
    if max(chans) >= info_in["max_input_channels"] or min(chans) < 0:
        sys.exit(f"'{info_in['name']}' tiene {info_in['max_input_channels']} canales.")
    if a.estereo and len(chans) != 2:
        sys.exit("--estereo necesita exactamente 2 canales.")
    n_in = max(max(chans) + 1, a.abrir or 0)
    n_out = min(2, info_out["max_output_channels"])
    sr = a.tasa or info_in["default_samplerate"]
    lat = a.latencia if a.latencia in ("low", "high") else float(a.latencia)
    clk_len = 32

    st = {"peak": 0.0, "chpk": np.zeros(n_in), "cb_max": 0.0, "in_over": 0, "out_under": 0, "calls": 0,
          "pos": 0, "next_click": int(sr // 2), "waiting": None, "delays": [], "lost": 0}

    def callback(indata, outdata, frames, time_info, status):
        t0 = time.perf_counter()
        if status.input_overflow:
            st["in_over"] += 1
        if status.output_underflow:
            st["out_under"] += 1
        base = st["pos"]

        if a.medir:
            outdata.fill(0)
            if st["waiting"] is None and base <= st["next_click"] < base + frames:
                off = st["next_click"] - base
                outdata[off:off + clk_len] = 0.8
                st["waiting"] = st["next_click"]
            elif st["waiting"] is not None:
                hits = np.nonzero(np.abs(indata[:, chans[0]]) > a.umbral)[0]
                if len(hits):
                    st["delays"].append(base + hits[0] - st["waiting"])
                    st["waiting"] = None
                    st["next_click"] = base + frames + int(sr)
                elif base - st["waiting"] > sr / 2:
                    st["lost"] += 1
                    st["waiting"] = None
                    st["next_click"] = base + frames + int(sr)
        else:
            if a.estereo:
                mixed = indata[:, chans]
            else:
                mixed = indata[:, chans].sum(axis=1, keepdims=True)
            mixed = np.clip(mixed * a.ganancia, -1.0, 1.0)
            if mixed.shape[1] == 1 or mixed.shape[1] == n_out:
                outdata[:] = mixed
            else:
                outdata[:] = mixed.mean(axis=1, keepdims=True)

        st["peak"] = max(st["peak"], float(np.max(np.abs(indata[:, chans]))))
        np.maximum(st["chpk"], np.abs(indata).max(axis=0), out=st["chpk"])
        st["pos"] = base + frames
        st["calls"] += 1
        st["cb_max"] = max(st["cb_max"], time.perf_counter() - t0)

    try:
        stream = sd.Stream(device=(din, dout), samplerate=sr, blocksize=a.bloque,
                           channels=(n_in, n_out), dtype="float32", latency=lat,
                           callback=callback)
    except Exception as e:
        sys.exit(f"No se pudo abrir el dúplex: {e}")

    apis = sd.query_hostapis()
    l_in, l_out = stream.latency
    print(f"Entrada : {info_in['name']} [{apis[info_in['hostapi']]['name']}]  canales {a.canales}"
          f"{' estéreo' if a.estereo else ' mono'}")
    print(f"Salida  : {info_out['name']} [{apis[info_out['hostapi']]['name']}]")
    print(f"Tasa {stream.samplerate:.0f} Hz | bloque {a.bloque} "
          f"({a.bloque / stream.samplerate * 1000:.1f} ms) | latencia pedida {a.latencia}")
    print(f"Latencia REPORTADA: entrada {l_in * 1000:.1f} ms + salida {l_out * 1000:.1f} ms"
          f" = {(l_in + l_out) * 1000:.1f} ms")
    if os.environ.get("PIPEWIRE_LATENCY"):
        print(f"PIPEWIRE_LATENCY={os.environ['PIPEWIRE_LATENCY']}")
    print("Ctrl+C para terminar.\n")

    stop = threading.Event()
    if a.cancion:
        threading.Thread(target=hilo_cancion, args=(a.cancion, stop, a.sin_voz),
                         daemon=True).start()

    budget_ms = a.bloque / stream.samplerate * 1000
    t_end = time.monotonic() + a.segundos if a.segundos else None
    try:
        with stream:
            while t_end is None or time.monotonic() < t_end:
                time.sleep(1)
                pk = st["peak"]
                st["peak"] = 0.0
                db = 20 * np.log10(pk) if pk > 0 else -120
                bar = "#" * int(max(0, db + 60) / 2)
                line = (f"nivel {db:6.1f} dBFS {bar:<30} | callback máx "
                        f"{st['cb_max'] * 1000:5.2f}/{budget_ms:.1f} ms | "
                        f"xruns in {st['in_over']} out {st['out_under']}")
                if n_in > 1:
                    cp = st["chpk"].copy()
                    st["chpk"][:] = 0
                    line += " | por canal " + " ".join(
                        f"{i + 1}:{20 * np.log10(v) if v > 0 else -120:.0f}"
                        for i, v in enumerate(cp))
                if a.medir:
                    d = st["delays"]
                    if d:
                        ms = np.array(d) / stream.samplerate * 1000
                        line += (f" | vuelta REAL {ms[-1]:.1f} ms (mediana {np.median(ms):.1f},"
                                 f" n={len(d)}, perdidos {st['lost']})")
                    else:
                        line += f" | sin eco aún (perdidos {st['lost']}; ¿cable/umbral?)"
                print(line, flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        time.sleep(0.2)  # deja que el hilo de la canción cierre su stream
    print(f"\nResumen: {st['calls']} callbacks, xruns in {st['in_over']} / out {st['out_under']},"
          f" callback máx {st['cb_max'] * 1000:.2f} ms de {budget_ms:.1f} ms disponibles.")
    if a.medir and st["delays"]:
        ms = np.array(st["delays"]) / stream.samplerate * 1000
        print(f"Vuelta REAL: mediana {np.median(ms):.1f} ms, mín {ms.min():.1f}, máx {ms.max():.1f}"
              f" (reportada {(l_in + l_out) * 1000:.1f} ms)")


if __name__ == "__main__":
    main()
