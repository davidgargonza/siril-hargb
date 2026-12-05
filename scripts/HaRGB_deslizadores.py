# HaRGB_deslizadores.py
# Ventana de revelado para Siril 1.4+ (menú Scripts).
#
# Parte de rgb.fit y ha.fit (salidas de los scripts 01 y 02) en la carpeta de
# trabajo de Siril.
#
# 1. Preparar (una vez, ~1 min; queda guardado en la carpeta "revelado"):
#    alinea el Ha con el RGB, recorta a la zona común, separa las estrellas
#    con StarNet sobre los datos lineales y quita el fondo (RBF) de las
#    imágenes sin estrellas.
# 2. Deslizadores con vista previa en vivo: Ha, estirado, color, ruido y
#    estrellas. Ninguno obliga a repetir el paso 1.
# 3. Guardar: fusiona nebulosa y estrellas a resolución completa y crea
#    final.fit/.tif/.jpg, más nebulosa.tif y estrellas.tif por separado.
#
# Si no hay ha.fit, funciona solo con el RGB (deslizador Ha desactivado).

import glob
import math
import os
import shutil
import time

import sirilpy as s

try:
    s.ensure_installed("numpy", "pillow")
except Exception:
    pass

import numpy as np
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk

PREVIEW_MAX = 900   # px de lado mayor en la vista previa
ZOOMS = ("Ajustar", "100 %", "200 %", "400 %")
CARPETA = "revelado"  # archivos intermedios y caché del paso 1
VERSION_CACHE = "3"   # cambiarla obliga a rehacer el paso 1

siril = s.SirilInterface()
siril.connect()


# ---------------------------------------------------------------- Siril
def cmd(*args):
    siril.cmd(*args)
    if args[0] in ("load", "save", "crop", "starnet", "subsky"):
        # Estos comandos refrescan la ventana de Siril en segundo plano. Si el
        # siguiente llega antes de que termine, Siril 1.4 puede cerrarse
        # (signal 11 en display_filename_idle): se le deja un momento.
        time.sleep(0.3)


def load_px(name):
    """Lee un FITS como float32 0..1 sin cambiar la imagen abierta en Siril."""
    if not name.lower().endswith((".fit", ".fits")):
        name += ".fit"
    path = os.path.join(siril.get_siril_wd(), name)
    a = np.asarray(siril.load_image_from_file(path).data, dtype=np.float32)
    if a.max() > 1.5:  # imagen de 16 bits
        a /= 65535.0
    return a


def guardar_px(img, plantilla, nombre, formatos):
    """Pone img en la imagen 'plantilla' de Siril y la guarda."""
    cmd("load", plantilla)
    with siril.image_lock():  # Siril exige reservar el hilo para cambiar la imagen
        siril.set_image_pixeldata(np.ascontiguousarray(img, dtype=np.float32))
    for f in formatos:
        if f == "fit":
            cmd("save", nombre)
        elif f == "tif":
            cmd("savetif", nombre)
        elif f == "jpg":
            cmd("savejpg", nombre, "95")


# ---------------------------------------------------------------- información
def leer_cabecera(path):
    """Tarjetas de la cabecera FITS (sin leer los píxeles)."""
    cab = {}
    try:
        with open(path, "rb") as f:
            while True:
                bloque = f.read(2880)
                if len(bloque) < 2880:
                    break
                for i in range(0, 2880, 80):
                    tarjeta = bloque[i:i + 80].decode("ascii", "replace")
                    clave = tarjeta[:8].strip()
                    if clave == "END":
                        return cab
                    if tarjeta[8:10] == "= ":
                        valor = tarjeta[10:]
                        if valor.strip().startswith("'"):
                            valor = valor.strip()[1:].split("'")[0].strip()
                        else:
                            valor = valor.split("/")[0].strip()
                        cab[clave] = valor
    except OSError:
        pass
    return cab


def leer_secuencia(carpeta):
    """Fotos y calidad del registro, de la secuencia r_*.seq más reciente."""
    seqs = sorted(glob.glob(os.path.join(carpeta, "r_*.seq")), key=os.path.getmtime)
    if not seqs:
        return None
    total = usadas = None
    fwhm, redondez, estrellas = [], [], []
    with open(seqs[-1]) as f:
        for linea in f:
            p = linea.split()
            if not p:
                continue
            if p[0] == "S":
                total, usadas = int(p[3]), int(p[4])
            elif p[0].startswith("R") and len(p) > 6:
                fwhm.append(float(p[1]))
                redondez.append(float(p[3]))
                estrellas.append(int(float(p[6])))
    return {"total": total, "usadas": usadas, "fwhm": fwhm,
            "redondez": redondez, "estrellas": estrellas}


def _num(cab, clave):
    try:
        return float(cab[clave])
    except (KeyError, ValueError):
        return None


def _duracion(seg):
    seg = int(round(seg))
    h, m = divmod(seg // 60, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min {seg % 60:02d} s"


def resumen_apilado(fit, carpeta_proceso, nombre):
    cab = leer_cabecera(fit)
    if not cab:
        return f"{nombre}: no encontrado"
    n = _num(cab, "STACKCNT")
    exp = _num(cab, "EXPTIME")
    total = _num(cab, "LIVETIME")
    partes = []
    if n:
        seq = leer_secuencia(carpeta_proceso)
        if seq and seq["total"]:
            partes.append(f"{int(n)} de {seq['total']} fotos")
        else:
            partes.append(f"{int(n)} fotos")
    if exp:
        partes[-1:] = [(partes[-1] + " × " if partes else "") + f"{exp:g} s"]
    if total:
        partes.append(f"total {_duracion(total)}")
    iso = _num(cab, "ISOSPEED")
    if iso:
        partes.append(f"ISO {iso:g}")
    focal, f_num = _num(cab, "FOCALLEN"), _num(cab, "APERTURE")
    if focal:
        partes.append(f"{focal:.0f} mm" + (f" f/{f_num:.1f}" if f_num else ""))
    linea1 = f"{nombre}: " + " · ".join(partes)

    det = []
    seq = leer_secuencia(carpeta_proceso)
    if seq and seq["fwhm"]:
        fw = seq["fwhm"]
        det.append(f"FWHM {np.mean(fw):.1f} px ({min(fw):.1f}–{max(fw):.1f})")
        det.append(f"redondez {np.mean(seq['redondez']):.2f}")
    fecha = cab.get("DATE-OBS", "")
    if fecha:
        det.append(fecha.replace("T", " ")[:16] + " UT")
    return linea1 + ("\n    " + " · ".join(det) if det else "")


# ---------------------------------------------------------------- numpy
def mono(a):
    return np.squeeze(a)


def mtf(x, m):
    return ((m - 1.0) * x) / ((2.0 * m - 1.0) * x - m)


def midtone_for(med, target):
    """Valor de medios tonos que lleva la mediana 'med' al fondo 'target'."""
    med = float(np.clip(med, 1e-6, 0.999))
    return med * (1.0 - target) / (med - 2.0 * target * med + target)


def ajuste_lineal(ha, ref, lo=0.0, hi=0.92):
    """Como linear_match de Siril: recta (a, b) con ha·a + b ≈ ref (mínimos
    cuadrados), usando solo los píxeles de ref dentro de [lo, hi]."""
    h, r = ha[::2, ::2].ravel(), ref[::2, ::2].ravel()
    m = (r >= lo) & (r <= hi)
    a, b = np.polyfit(h[m], r[m], 1)
    return float(a), float(b)


def zona_comun(ha_alineado, margen=16):
    """Rectángulo (y0, y1, x0, x1) en el que el Ha alineado tiene datos.

    El Ha puede cubrir menos cielo que el RGB (otra focal, otro encuadre):
    tras alinearlo, lo que queda fuera de su campo vale 0. Se parte de la
    caja que rodea los datos y se encoge hasta que no queda ningún hueco,
    más un margen para el borde interpolado del registro.
    """
    valido = ha_alineado > 0
    filas = np.where(valido.any(axis=1))[0]
    cols = np.where(valido.any(axis=0))[0]
    y0, y1, x0, x1 = filas[0], filas[-1] + 1, cols[0], cols[-1] + 1
    paso = max(4, (y1 - y0) // 400)
    while y1 - y0 > 2 * paso and x1 - x0 > 2 * paso:
        if valido[y0:y1, x0:x1].all():
            break
        y0, y1, x0, x1 = y0 + paso, y1 - paso, x0 + paso, x1 - paso
    return y0 + margen, y1 - margen, x0 + margen, x1 - margen


def reducir(a, f, modo="media"):
    """Reduce por bloques f×f (media o máximo) los dos últimos ejes."""
    if f == 1:
        return a
    h, w = a.shape[-2:]
    a = a[..., :h // f * f, :w // f * f]
    a = a.reshape(a.shape[:-2] + (h // f, f, w // f, f))
    return a.max(axis=(-3, -1)) if modo == "max" else a.mean(axis=(-3, -1))


def filtro_max(a, r):
    """Máximo en un disco de radio r de una imagen 2D (redondo, para que
    las máscaras de estrellas no salgan cuadradas)."""
    h, w = a.shape
    p = np.pad(a, r, mode="edge")
    out = a.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r + r:
                np.maximum(out, p[r + dy:r + dy + h, r + dx:r + dx + w], out=out)
    return out


def _caja(a, r, eje):
    a = np.moveaxis(a, eje, -1)
    p = np.pad(a, [(0, 0)] * (a.ndim - 1) + [(r + 1, r)], mode="edge")
    c = np.cumsum(p, axis=-1, dtype=np.float64)
    out = (c[..., 2 * r + 1:] - c[..., :-(2 * r + 1)]) / (2 * r + 1)
    return np.moveaxis(out.astype(np.float32), -1, eje)


def desenfocar(a, r):
    """Aproximación de un desenfoque gaussiano: tres pasadas de caja."""
    r = int(round(r))
    if r < 1:
        return a
    for _ in range(3):
        a = _caja(_caja(a, r, -1), r, -2)
    return a


def smoothstep(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def asinh_color(x, beta):
    """Estirado arcsinh sobre la luminancia, conservando el color."""
    lum = np.maximum(x.mean(axis=0), 1e-7)
    y = x * (np.arcsinh(beta * lum) / (np.arcsinh(beta) * lum))
    mx = y.max(axis=0)
    return np.where(mx > 1, y / np.maximum(mx, 1e-7), y)


def contraste(x, c, pivote):
    """Curva en S sobre la luminancia que deja fijo el 'pivote' (el fondo):
    oscurece por debajo y abre los medios tonos por encima."""
    if c <= 0:
        return x
    g = 1.0 + c
    lum = np.clip(x.mean(axis=0), 1e-7, 1)
    p = float(np.clip(pivote, 0.02, 0.9))
    nueva = np.where(lum < p, p * (lum / p) ** g,
                     p + (1 - p) * ((lum - p) / (1 - p)) ** (1 / g))
    return np.clip(x * (nueva / lum), 0, 1)


def saturar(x, s):
    lum = x.mean(axis=0)
    return np.clip(lum + (x - lum) * s, 0, 1)


def screen(base, capa):
    return 1.0 - (1.0 - base) * (1.0 - capa)


# ---------------------------------------------------------------- revelado
DEFAULTS = {
    "ha": 2.0,         # intensidad del H-alpha
    "negro": 0.0,      # punto negro (+ = fondo más oscuro)
    "estirado": 1.5,   # log10 de beta del arcsinh
    "fondo": 0.15,     # nivel del fondo tras estirar
    "contraste": 0.3,
    "saturacion": 1.3,
    "temperatura": 0.0,
    "tinte": 0.0,
    "ruido_fondo": 1.5,  # 0–1: NL-Bayes en el fondo; 1–2: además suavizado grande
    "ruido_neb": 0.4,    # ... y en la nebulosa, donde importa más el detalle
    "ruido_color": 0.5,
    "brillo_est": 0.85,
    "color_est": 0.8,
    "quitar_est": 0.25,
}


def balance(p):
    t, ti = p["temperatura"], p["tinte"]
    return np.array([2 ** (0.4 * t), 2 ** (-0.4 * ti), 2 ** (-0.4 * t)],
                    dtype=np.float32)[:, None, None]


def mezclar(neb, ha, k, bg):
    """Rojo: max(R, Ha·k) sobre el fondo; un 15 % del exceso va al azul
    para que las zonas HII salgan rosadas y no rojo sangre."""
    if ha is None or k <= 0:
        return neb
    r = np.maximum(neb[0], bg["r"] + k * (ha - bg["ha"]))
    exceso = r - neb[0]
    return np.stack([r, neb[1], neb[2] + 0.15 * exceso])


def estadisticas(muestra, p, bg):
    """Punto negro y medios tonos, calculados sobre una muestra a resolución
    completa para que la vista previa y el final coincidan."""
    n = mezclar(muestra["neb"], muestra["ha"], p["ha"], bg) * balance(p)
    meds = np.median(n, axis=(1, 2))
    mads = np.median(np.abs(n - meds[:, None, None]), axis=(1, 2)) * 1.4826
    # Mismo margen en los tres canales: así el fondo queda gris neutro.
    margen = max(0.3, 2.8 - 1.4 * p["negro"]) * float(np.mean(mads))
    bp = np.maximum(meds - margen, 0.0).astype(np.float32)
    x = np.clip((n - bp[:, None, None]) / (1 - bp[:, None, None]), 0, 1)
    x = asinh_color(x, 10 ** p["estirado"])
    m = midtone_for(np.median(x), p["fondo"])
    return {"bp": bp[:, None, None], "m": m,
            "med": float(np.mean(meds)), "sig": float(np.mean(mads))}


def revelar_nebulosa(neb, ha, neb_dn, ha_dn, p, bg, est, escala):
    bal = balance(p)
    n = mezclar(neb, ha, p["ha"], bg) * bal
    nebulosa = None
    if neb_dn is not None:
        # Reducción de ruido: mezcla con la versión limpiada por NL-Bayes en
        # el paso 1. Más fuerte en el fondo que en la nebulosa, separados
        # por una máscara suave hecha con la imagen ya limpia.
        limpia = mezclar(neb_dn, ha_dn, p["ha"], bg) * bal
        nebulosa = smoothstep(limpia.mean(axis=0) - est["med"],
                              2 * est["sig"], 8 * est["sig"])
        fondo = min(p["ruido_fondo"], 1.0)
        cuanto = fondo + (p["ruido_neb"] - fondo) * nebulosa
        n = n + cuanto * (limpia - n)
    x = np.clip((n - est["bp"]) / (1 - est["bp"]), 0, 1)
    x = asinh_color(x, 10 ** p["estirado"])
    x = np.clip(mtf(x, est["m"]), 0, 1)
    x = contraste(x, p["contraste"], p["fondo"])
    x = saturar(x, p["saturacion"])
    x[1] = np.minimum(x[1], (x[0] + x[2]) / 2.0)  # quitar dominante verde
    # Ruido de color: suavizar solo el color, no el detalle.
    if p["ruido_color"] > 0:
        lum = x.mean(axis=0)
        croma = x - lum
        suave = desenfocar(croma, 3.0 / escala)
        x = lum + croma + p["ruido_color"] * (suave - croma)
    # "Ruido del fondo" por encima de 1: además de NL-Bayes, suavizado de
    # escala grande solo en el fondo (la nebulosa y las estrellas no se tocan).
    extra = p["ruido_fondo"] - 1.0
    if extra > 0 and nebulosa is not None:
        suave = desenfocar(x, 3.0 / escala)
        x = x + (extra * (1 - nebulosa)) * (suave - x)
    return np.clip(x, 0, 1)


def umbral_estrellas(picos_log, q):
    """Brillo mínimo (log10) de las estrellas que se conservan. q va de 0
    (todas) a 1 (solo las más brillantes), en escala de brillo (magnitudes),
    no de número de estrellas: así el deslizador responde a lo que se ve."""
    if q <= 0 or picos_log is None or not len(picos_log):
        return None
    lo, hi = np.quantile(picos_log, [0.02, 0.999])
    return lo + q * (hi - lo)


def revelar_estrellas(estrellas, pico, p, est, picos_log, escala):
    x = estrellas * balance(p)
    x = asinh_color(x / (1 - float(est["bp"].mean())), 10 ** p["estirado"])
    x = np.clip(mtf(x, est["m"]), 0, 1)
    # Las estrellas pequeñas salen con píxeles de colores (patrón Bayer):
    # se suaviza solo su color, no su forma.
    lum = x.mean(axis=0)
    x = lum + desenfocar(x - lum, 1.5 / escala)
    x = saturar(x, p["color_est"])
    umbral = umbral_estrellas(picos_log, p["quitar_est"])
    if umbral is not None:
        # Fuera las estrellas cuyo pico no llega al umbral; las brillantes
        # no se tocan. El borde de la máscara se suaviza para no morderlas.
        peso = smoothstep(np.log10(np.maximum(pico, 1e-9)),
                          umbral - 0.08, umbral + 0.08)
        x = x * desenfocar(peso, 1.5 / escala)
    return np.clip(x * p["brillo_est"], 0, 1)


# ---------------------------------------------------------------- aplicación
CONTROLES = [
    ("Nebulosa", [
        ("ha", "Intensidad H-alpha", 0.0, 4.0),
        ("negro", "Punto negro", -1.0, 1.5),
        ("estirado", "Estirado", 0.0, 3.0),
        ("fondo", "Brillo del fondo", 0.05, 0.35),
        ("contraste", "Contraste", 0.0, 1.5),
    ]),
    ("Color", [
        ("saturacion", "Saturación", 0.0, 2.5),
        ("temperatura", "Temperatura (azul ↔ rojo)", -1.0, 1.0),
        ("tinte", "Tinte (magenta ↔ verde)", -1.0, 1.0),
    ]),
    ("Ruido", [
        ("ruido_fondo", "Ruido del fondo", 0.0, 2.0),
        ("ruido_neb", "Ruido de la nebulosa", 0.0, 1.0),
        ("ruido_color", "Ruido de color", 0.0, 1.0),
    ]),
    ("Estrellas", [
        ("brillo_est", "Brillo de estrellas", 0.0, 1.5),
        ("color_est", "Color de estrellas", 0.0, 2.0),
        ("quitar_est", "Quitar estrellas débiles", 0.0, 1.0),
    ]),
]


class App:
    def __init__(self, root):
        self.root = root
        root.title("Revelado HaRGB")
        self.datos = None   # resolución completa
        self.prev = None    # reducido para la vista previa
        self._job = None
        self.vars = {}
        self.escalas = {}

        izq = ttk.Frame(root, padding=8)
        izq.pack(side=tk.LEFT, fill=tk.Y)
        der = ttk.Frame(root, padding=(0, 8, 8, 8))
        der.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        ttk.Button(izq, text="1. Preparar (estrellas y fondo)",
                   command=self.preparar).pack(fill=tk.X)
        self.v_rehacer = tk.BooleanVar(value=False)
        ttk.Checkbutton(izq, text="Rehacer aunque esté guardado",
                        variable=self.v_rehacer).pack(anchor=tk.W, pady=(2, 6))

        for titulo, filas in CONTROLES:
            caja = ttk.LabelFrame(izq, text=titulo, padding=(6, 2))
            caja.pack(fill=tk.X, pady=3)
            for clave, texto, lo, hi in filas:
                self._slider(caja, clave, texto, lo, hi)
            if titulo == "Estrellas":
                self.lbl_est = ttk.Label(caja, text="")
                self.lbl_est.pack(anchor=tk.W)

        fila = ttk.Frame(izq)
        fila.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(fila, text="Valores por defecto",
                   command=self.restablecer).pack(side=tk.LEFT, expand=True, fill=tk.X)
        ttk.Button(fila, text="2. Guardar final",
                   command=self.guardar).pack(side=tk.LEFT, expand=True, fill=tk.X)

        self.status = ttk.Label(izq, text="Pulsa 1 para empezar", wraplength=300)
        self.status.pack(fill=tk.X, pady=8)

        self.info = ttk.Label(der, text=self._texto_info(), justify=tk.LEFT,
                              font=("Menlo", 11))
        self.info.pack(anchor=tk.W, pady=(0, 6))

        barra = ttk.Frame(der)
        barra.pack(anchor=tk.W, pady=(0, 4))
        ttk.Label(barra, text="Zoom:").pack(side=tk.LEFT)
        self.v_zoom = tk.StringVar(value=ZOOMS[0])
        for z in ZOOMS:
            ttk.Radiobutton(barra, text=z, value=z, variable=self.v_zoom,
                            command=self._cambio).pack(side=tk.LEFT, padx=2)
        self.lbl_zoom = ttk.Label(barra, text="", foreground="#888")
        self.lbl_zoom.pack(side=tk.LEFT, padx=8)

        self.canvas = ttk.Label(der, padding=0)
        self.canvas.pack(anchor=tk.NW)
        self.canvas.bind("<ButtonPress-1>", self._pulsar)
        self.canvas.bind("<B1-Motion>", self._arrastrar)
        self.centro = (0, 0)  # centro de la vista con zoom, px de la imagen (y desde arriba)
        self._arrastre = None
        self._activar(False)

    # -------------------------------------------------------------- interfaz
    def _slider(self, parent, clave, texto, lo, hi):
        var = tk.DoubleVar(value=DEFAULTS[clave])
        self.vars[clave] = var
        fila = ttk.Frame(parent)
        fila.pack(fill=tk.X)
        ttk.Label(fila, text=texto, width=24).pack(side=tk.LEFT)
        sc = ttk.Scale(fila, from_=lo, to=hi, variable=var, length=160,
                       command=lambda _v: self._cambio())
        sc.pack(side=tk.LEFT)
        val = ttk.Label(fila, width=5)
        val.pack(side=tk.LEFT)
        var.trace_add("write", lambda *_: val.config(text=f"{var.get():.2f}"))
        val.config(text=f"{var.get():.2f}")
        self.escalas[clave] = sc

    def _activar(self, si):
        for clave, sc in self.escalas.items():
            ok = si and not (clave == "ha" and self.datos and self.datos["ha"] is None)
            sc.state(["!disabled"] if ok else ["disabled"])

    def _msg(self, text):
        self.status.config(text=text)
        self.root.update()

    def params(self):
        return {k: v.get() for k, v in self.vars.items()}

    def restablecer(self):
        for k, v in self.vars.items():
            v.set(DEFAULTS[k])
        self._cambio()

    def _texto_info(self, extra=""):
        wd = siril.get_siril_wd()
        lineas = [
            resumen_apilado(os.path.join(wd, "rgb.fit"),
                            os.path.join(wd, "process"), "RGB"),
            resumen_apilado(os.path.join(wd, "ha.fit"),
                            os.path.join(wd, "Ha", "process"), "Ha "),
        ]
        cam = leer_cabecera(os.path.join(wd, "rgb.fit")).get("INSTRUME")
        if cam:
            lineas.append(f"Cámara: {cam}")
        if extra:
            lineas.append(extra)
        return "\n".join(lineas)

    # -------------------------------------------------------------- paso 1
    def _cache_valida(self, wd, hay_ha):
        d = os.path.join(wd, CARPETA)
        necesarios = ["rgb_c.fit", "neb_rgb.fit", "sl_rgb.fit", "nebdn_rgb.fit"]
        if hay_ha:
            necesarios += ["neb_ha.fit", "nebdn_ha.fit"]
        try:
            with open(os.path.join(d, "version.txt")) as f:
                if f.read().strip() != VERSION_CACHE + ("+ha" if hay_ha else ""):
                    return False
            hecho = min(os.path.getmtime(os.path.join(d, n)) for n in necesarios)
        except OSError:
            return False
        origen = [os.path.join(wd, "rgb.fit")] + ([os.path.join(wd, "ha.fit")] if hay_ha else [])
        return all(os.path.getmtime(o) < hecho for o in origen)

    def _calcular(self, wd, hay_ha):
        d = os.path.join(wd, CARPETA)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        cmd("set32bits")
        caja = None
        if hay_ha:
            self._msg("Alineando el Ha con el RGB...")
            cmd("load", "rgb")
            cmd("split", f"{CARPETA}/r", f"{CARPETA}/g", f"{CARPETA}/b")
            al = os.path.join(d, "alinear")
            os.makedirs(al)
            shutil.copy(os.path.join(d, "r.fit"), os.path.join(al, "01_r.fit"))
            shutil.copy(os.path.join(wd, "ha.fit"), os.path.join(al, "02_ha.fit"))
            cmd("cd", f"{CARPETA}/alinear")
            cmd("convert", "al")
            cmd("setref", "al", "1")
            cmd("register", "al", "-transf=homography")
            cmd("cd", "../..")
            ha_al = mono(load_px(f"{CARPETA}/alinear/r_al_00002"))
            y0, y1, x0, x1 = zona_comun(ha_al)
            alto = ha_al.shape[0]
            # crop cuenta la y desde arriba; el array de numpy va de abajo arriba
            caja = (str(x0), str(alto - y1), str(x1 - x0), str(y1 - y0))

        pasos = [("rgb", "rgb")] + ([(f"{CARPETA}/alinear/r_al_00002", "ha")] if hay_ha else [])
        for origen, nom in pasos:
            cmd("load", origen)
            if caja:
                cmd("crop", *caja)
            cmd("save", f"{CARPETA}/{nom}_c")
            self._msg(f"Separando estrellas del {nom.upper()} con StarNet... (~20 s)")
            cmd("starnet", "-stretch", "-nostarmask")
            cmd("save", f"{CARPETA}/sl_{nom}")
            self._msg(f"Quitando el fondo del {nom.upper()}...")
            cmd("subsky", "-rbf", "-samples=25", "-tolerance=1.0", "-smooth=0.5")
            cmd("save", f"{CARPETA}/neb_{nom}")
            self._msg(f"Reduciendo el ruido del {nom.upper()} (NL-Bayes)... (~10 s)")
            cmd("denoise", "-nocosmetic")
            cmd("save", f"{CARPETA}/nebdn_{nom}")
        for basura in glob.glob(os.path.join(d, "starnet_*")) + glob.glob(os.path.join(wd, "starnet_*")):
            os.remove(basura)
        with open(os.path.join(d, "version.txt"), "w") as f:
            f.write(VERSION_CACHE + ("+ha" if hay_ha else ""))

    def preparar(self):
        wd = siril.get_siril_wd()
        if not os.path.exists(os.path.join(wd, "rgb.fit")):
            messagebox.showerror("Falta rgb.fit", f"No encuentro rgb.fit en:\n{wd}")
            return
        hay_ha = os.path.exists(os.path.join(wd, "ha.fit"))
        t0 = time.time()
        if self.v_rehacer.get() or not self._cache_valida(wd, hay_ha):
            self._calcular(wd, hay_ha)
            origen = f"preparado en {time.time() - t0:.0f} s"
        else:
            origen = "leído de la carpeta revelado"
        self._msg("Leyendo imágenes...")

        rgb = load_px(f"{CARPETA}/rgb_c")
        neb = load_px(f"{CARPETA}/neb_rgb")
        sl = load_px(f"{CARPETA}/sl_rgb")
        neb_dn = load_px(f"{CARPETA}/nebdn_rgb")
        ha = ha_dn = None
        if hay_ha:
            ha = mono(load_px(f"{CARPETA}/neb_ha"))
            ha_dn = mono(load_px(f"{CARPETA}/nebdn_ha"))
            a, b = ajuste_lineal(ha, neb[0])
            ha, ha_dn = a * ha + b, a * ha_dn + b

        self._msg("Separando la capa de estrellas...")
        # Estrellas = original − sin estrellas, enteras (con sus alas), pero
        # solo donde hay estrella: una máscara suave y redonda deja fuera el
        # ruido del fondo, que así no se cuela en la capa de estrellas.
        estrellas = rgb - sl
        del rgb, sl
        lum = desenfocar(estrellas.mean(axis=0), 1)
        sig = float(np.median(np.abs(lum[::4, ::4] - np.median(lum[::4, ::4])))) * 1.4826
        nucleo = smoothstep(lum, 2 * sig, 6 * sig)
        mascara = desenfocar(filtro_max(nucleo, 2), 1.5)
        estrellas = np.clip(estrellas, 0, None) * mascara
        # Las alas débiles llevan el ruido del fondo que las rodea: se
        # suavizan ahí y se deja el núcleo de cada estrella nítido.
        alas = 1 - smoothstep(lum, 6 * sig, 30 * sig)
        estrellas += alas * (desenfocar(estrellas, 1) - estrellas)
        del nucleo, mascara, alas
        pico = filtro_max(lum, 4)  # brillo máximo de la estrella a la que pertenece cada píxel
        maximos = (lum == pico) & (lum > 5 * sig)
        picos_log = np.sort(np.log10(lum[maximos]))

        bg = {"r": float(np.median(neb[0][::4, ::4])),
              "ha": float(np.median(ha[::4, ::4])) if ha is not None else 0.0}
        self.datos = {"neb": neb, "ha": ha, "neb_dn": neb_dn, "ha_dn": ha_dn,
                      "estrellas": estrellas, "pico": pico,
                      "picos_log": picos_log, "bg": bg}
        self.muestra = {"neb": neb[:, ::4, ::4], "ha": ha[::4, ::4] if ha is not None else None}

        h, w = neb.shape[1:]
        f = max(1, int(math.ceil(max(h, w) / PREVIEW_MAX)))
        self.f = f
        self.centro = (w // 2, h // 2)
        red = (lambda a: None if a is None else reducir(a, f))
        self.prev = {"neb": red(neb), "ha": red(ha), "neb_dn": red(neb_dn), "ha_dn": red(ha_dn),
                     "estrellas": red(estrellas), "pico": reducir(pico, f, "max")}

        wd_info = ""
        if hay_ha:
            cab_rgb = leer_cabecera(os.path.join(wd, "rgb.fit"))
            area = 100.0 * h * w / (int(cab_rgb.get("NAXIS1", w)) * int(cab_rgb.get("NAXIS2", h)))
            wd_info = f"Zona común Ha+RGB: {w}×{h} px ({area:.0f} % del RGB)"
        wd_info += f"{' · ' if wd_info else ''}{len(picos_log)} estrellas detectadas"
        self.info.config(text=self._texto_info(wd_info))
        self._activar(True)
        self._msg(f"Listo ({origen}). Mueve los deslizadores.")
        self.update_preview()

    # -------------------------------------------------------------- revelado
    def _revelar(self, d, escala):
        p = self.params()
        est = estadisticas(self.muestra, p, self.datos["bg"])
        neb = revelar_nebulosa(d["neb"], d["ha"], d["neb_dn"], d["ha_dn"], p,
                               self.datos["bg"], est, escala)
        est_capa = revelar_estrellas(d["estrellas"], d["pico"], p, est,
                                     self.datos["picos_log"], escala)
        return neb, est_capa

    def guardar(self):
        if self.datos is None:
            return
        self._msg("Revelando a resolución completa...")
        neb, est = self._revelar(self.datos, 1)
        final = screen(neb, est)
        plantilla = f"{CARPETA}/rgb_c"
        self._msg("Guardando...")
        guardar_px(final, plantilla, "final", ("fit", "tif", "jpg"))
        guardar_px(neb, plantilla, "nebulosa", ("tif",))
        guardar_px(est, plantilla, "estrellas", ("tif",))
        self._msg("Guardado: final.fit/.tif/.jpg, nebulosa.tif y estrellas.tif")

    # -------------------------------------------------------------- previa
    def _cambio(self, espera=120):
        if self.prev is None:
            return
        if self._job:
            self.root.after_cancel(self._job)
        self._job = self.root.after(espera, self.update_preview)

    def _zoom(self):
        """0 = ajustar a la ventana; si no, aumento (1, 2 o 4)."""
        v = self.v_zoom.get()
        return 0 if v == ZOOMS[0] else int(v.split()[0]) // 100

    def _pulsar(self, e):
        if self.prev is None:
            return
        z = self._zoom()
        if z == 0:
            # Clic en la vista completa: ampliar al 100 % centrado ahí.
            self.centro = (e.x * self.f, e.y * self.f)
            self.v_zoom.set(ZOOMS[1])
            self._cambio()
        else:
            self._arrastre = (e.x, e.y, self.centro)

    def _arrastrar(self, e):
        z = self._zoom()
        if self._arrastre is None or z == 0:
            return
        x, y, (cx, cy) = self._arrastre
        self.centro = (cx - (e.x - x) / z, cy - (e.y - y) / z)
        self._cambio(espera=40)

    def _vista_ampliada(self, z):
        """Revela solo el trozo visible, a resolución completa."""
        d = self.datos
        H, W = d["neb"].shape[1:]
        ph, pw = self.prev["neb"].shape[1:]
        cw, ch = min(W, -(-pw // z)), min(H, -(-ph // z))
        x0 = int(np.clip(self.centro[0] - cw / 2, 0, W - cw))
        y0 = int(np.clip(self.centro[1] - ch / 2, 0, H - ch))
        self.centro = (x0 + cw / 2, y0 + ch / 2)
        # y0 cuenta desde arriba; las filas del array van de abajo arriba
        a0, a1 = H - (y0 + ch), H - y0
        m = 16  # margen para que los desenfoques no noten el borde del trozo
        ya0, ya1 = max(0, a0 - m), min(H, a1 + m)
        xa0, xa1 = max(0, x0 - m), min(W, x0 + cw + m)
        trozo = {k: (None if d[k] is None else d[k][..., ya0:ya1, xa0:xa1])
                 for k in ("neb", "ha", "neb_dn", "ha_dn", "estrellas", "pico")}
        neb, est = self._revelar(trozo, 1)
        img = screen(neb, est)[:, a0 - ya0:a0 - ya0 + ch, x0 - xa0:x0 - xa0 + cw]
        self.lbl_zoom.config(text=f"x {x0}–{x0 + cw}, y {y0}–{y0 + ch} · arrastra para moverte")
        return img

    def update_preview(self):
        self._job = None
        z = self._zoom()
        if z == 0:
            neb, est = self._revelar(self.prev, self.f)
            img = screen(neb, est)
            self.lbl_zoom.config(text="clic en la imagen para verla al 100 %")
        else:
            img = self._vista_ampliada(z)
        picos = self.datos["picos_log"]
        umbral = umbral_estrellas(picos, self.vars["quitar_est"].get())
        quedan = len(picos) if umbral is None else int((picos >= umbral).sum())
        self.lbl_est.config(text=f"Quedan {quedan} de {len(picos)} estrellas")
        img = np.flipud(np.transpose(img, (1, 2, 0)))  # FITS va de abajo arriba
        im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
        if z > 1:
            # Píxeles grandes, sin suavizar, para ver el detalle real
            ph, pw = self.prev["neb"].shape[1:]
            im = im.resize((im.width * z, im.height * z), Image.NEAREST).crop((0, 0, pw, ph))
        self._tk = ImageTk.PhotoImage(im)
        self.canvas.config(image=self._tk, cursor="fleur" if z else "crosshair")


def main():
    root = tk.Tk()
    try:
        from sirilpy import tksiril
        tksiril.match_theme_to_siril(root, siril)
    except Exception:
        pass
    App(root)
    root.mainloop()
    try:
        siril.disconnect()
    except Exception:
        pass


if __name__ == "__main__":
    main()
