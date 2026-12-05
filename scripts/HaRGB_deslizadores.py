# HaRGB_deslizadores.py
# Ventana con deslizadores para Siril 1.4+ (menú Scripts).
#
# Parte de rgb.fit y ha.fit (salidas de los scripts 01 y 02) en la
# carpeta de trabajo de Siril, y permite ajustar con vista previa:
#   - Intensidad del H-alpha
#   - Cantidad de estirado
#   - Cantidad de estrellas (tras separarlas con StarNet)
# Al guardar crea final.fit, final.tif y final.jpg.
#
# Si no hay ha.fit, funciona solo con el RGB (deslizador Ha desactivado).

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

PREVIEW_MAX = 900  # px de lado mayor en la vista previa

siril = s.SirilInterface()
siril.connect()


# ---------------------------------------------------------------- utilidades
def cmd(*args):
    siril.cmd(*args)
    if args[0] in ("load", "save", "crop", "starnet"):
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


def igualar(ha, ref, lo=0.0, hi=0.92):
    """Como linear_match de Siril: ajusta ha ≈ ref con una recta (mínimos
    cuadrados) usando solo los píxeles de ref dentro de [lo, hi]."""
    h, r = ha[::2, ::2].ravel(), ref[::2, ::2].ravel()
    m = (r >= lo) & (r <= hi)
    a, b = np.polyfit(h[m], r[m], 1)
    return (a * ha + b).astype(np.float32)


def mono(a):
    return np.squeeze(a)


def mtf(x, m):
    return ((m - 1.0) * x) / ((2.0 * m - 1.0) * x - m)


def midtone_for(med, target):
    """Valor de medios tonos que lleva la mediana 'med' al fondo 'target'."""
    med = float(np.clip(med, 1e-6, 0.999))
    return med * (1.0 - target) / (med - 2.0 * target * med + target)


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


def mezclar_ha(r, g, b, ha, k):
    """Rojo: max(R, Ha*k). Azul: un poco del exceso de Ha (tono rosado)."""
    if ha is None or k <= 0:
        return np.stack([r, g, b])
    ha_k = ha * k
    r2 = np.maximum(r, ha_k)
    b2 = b + 0.15 * np.maximum(ha_k - r, 0)
    return np.clip(np.stack([r2, g, b2]), 0, 1)


def estirar(rgb, target):
    """Punto negro por canal + estirado MTF común (enlazado)."""
    out = np.empty_like(rgb)
    sub = rgb[:, ::4, ::4]
    meds = np.median(sub, axis=(1, 2))
    mads = np.median(np.abs(sub - meds[:, None, None]), axis=(1, 2)) * 1.4826
    # Mismo margen sobre la mediana en los tres canales: si cada uno usara
    # su propio ruido, el más ruidoso (azul) quedaría con el fondo más alto.
    margen = 2.8 * float(np.mean(mads))
    for c in range(3):
        bp = max(meds[c] - margen, 0.0)
        out[c] = np.clip((rgb[c] - bp) / (1.0 - bp), 0, 1)
    # quitar dominante verde (SCNR neutro medio)
    out[1] = np.minimum(out[1], (out[0] + out[2]) / 2.0)
    m = midtone_for(np.median(out[:, ::4, ::4]), target)
    return np.clip(mtf(out, m), 0, 1)


def screen(starless, stars, k):
    return 1.0 - (1.0 - starless) * (1.0 - stars * k)


# ---------------------------------------------------------------- aplicación
class App:
    def __init__(self, root):
        self.root = root
        root.title("HaRGB + estrellas")
        self.full = None       # dict con r, g, b, ha a resolución completa
        self.prev = None       # lo mismo reducido para la vista previa
        self.stars_prev = None  # (starless, starmask) reducidos
        self.stars_full = None
        self._job = None

        frm = ttk.Frame(root, padding=8)
        frm.pack(side=tk.LEFT, fill=tk.Y)

        ttk.Button(frm, text="1. Preparar (alinear Ha + RGB)",
                   command=self.preparar).pack(fill=tk.X, pady=4)

        self.v_ha = tk.DoubleVar(value=1.0)
        self.v_str = tk.DoubleVar(value=0.20)
        self.v_stars = tk.DoubleVar(value=0.5)

        self.s_ha = self._slider(frm, "Intensidad H-alpha", self.v_ha, 0.0, 2.5)
        self._slider(frm, "Estirado (fondo)", self.v_str, 0.05, 0.40)

        ttk.Button(frm, text="2. Separar estrellas (StarNet)",
                   command=self.separar).pack(fill=tk.X, pady=(12, 4))
        self.s_stars = self._slider(frm, "Estrellas (0 = ninguna)",
                                    self.v_stars, 0.0, 1.0)
        self.s_stars.state(["disabled"])
        self.lbl_stars = ttk.Label(frm, text="", foreground="#c60")
        self.lbl_stars.pack(fill=tk.X)

        ttk.Button(frm, text="3. Guardar final",
                   command=self.guardar).pack(fill=tk.X, pady=(12, 4))

        self.status = ttk.Label(frm, text="Pulsa 1 para empezar", wraplength=230)
        self.status.pack(fill=tk.X, pady=8)

        self.canvas = ttk.Label(root)
        self.canvas.pack(side=tk.RIGHT, padx=8, pady=8)

    def _slider(self, parent, text, var, lo, hi):
        ttk.Label(parent, text=text).pack(anchor=tk.W, pady=(8, 0))
        row = ttk.Frame(parent)
        row.pack(fill=tk.X)
        sc = ttk.Scale(row, from_=lo, to=hi, variable=var, length=200,
                       command=lambda _v, t=text: self._changed(t))
        sc.pack(side=tk.LEFT)
        val = ttk.Label(row, width=5)
        val.pack(side=tk.LEFT)
        var.trace_add("write", lambda *_: val.config(text=f"{var.get():.2f}"))
        val.config(text=f"{var.get():.2f}")
        return sc

    def _msg(self, text):
        self.status.config(text=text)
        self.root.update()

    # -------------------------------------------------------------- pasos
    def preparar(self):
        wd = siril.get_siril_wd()
        if not os.path.exists(os.path.join(wd, "rgb.fit")):
            messagebox.showerror("Falta rgb.fit",
                                 f"No encuentro rgb.fit en:\n{wd}")
            return
        hay_ha = os.path.exists(os.path.join(wd, "ha.fit"))
        self._msg("Quitando gradientes y alineando... (puede tardar)")

        # Se cargan en Siril las menos imágenes posibles (ver cmd()); el resto
        # se lee y se recorta con numpy.
        cmd("set32bits")
        ha = None
        if hay_ha:
            cmd("load", "ha")
            cmd("subsky", "3")
            cmd("save", "ha_bg")
        cmd("load", "rgb")
        cmd("subsky", "3")
        cmd("save", "rgb_bg")
        cmd("split", "r", "g", "b")
        self.base = "rgb_bg"  # plantilla para guardar
        rgb = load_px("rgb_bg")

        if hay_ha:
            al = os.path.join(wd, "alinear")
            shutil.rmtree(al, ignore_errors=True)
            os.makedirs(al)
            shutil.copy(os.path.join(wd, "r.fit"), os.path.join(al, "01_r.fit"))
            shutil.copy(os.path.join(wd, "ha_bg.fit"), os.path.join(al, "02_ha.fit"))
            cmd("cd", "alinear")
            cmd("convert", "al")
            cmd("setref", "al", "1")
            cmd("register", "al", "-transf=homography")
            cmd("cd", "..")

            # Recortar todo a la zona que cubren el Ha y el RGB a la vez:
            # fuera de ella el Ha alineado es 0 y la mezcla dejaría un marco.
            ha = mono(load_px("alinear/r_al_00002"))
            y0, y1, x0, x1 = zona_comun(ha)
            alto = ha.shape[0]
            ha = ha[y0:y1, x0:x1]
            rgb = rgb[:, y0:y1, x0:x1]
            ha = igualar(ha, rgb[0])
            # Plantilla del mismo tamaño para guardar. crop cuenta la y desde
            # arriba; el array de numpy va de abajo arriba.
            cmd("load", "rgb_bg")
            cmd("crop", str(x0), str(alto - y1), str(x1 - x0), str(y1 - y0))
            cmd("save", "rgb_bg_c")
            self.base = "rgb_bg_c"

        self.full = {"r": rgb[0], "g": rgb[1], "b": rgb[2], "ha": ha}
        h, w = self.full["r"].shape
        f = max(1, int(np.ceil(max(h, w) / PREVIEW_MAX)))
        self.prev = {k: (v[::f, ::f] if v is not None else None)
                     for k, v in self.full.items()}
        if ha is None:
            self.s_ha.state(["disabled"])
        else:
            self.s_ha.state(["!disabled"])
        self._invalidate_stars()
        self._msg("Listo. Mueve los deslizadores." +
                  ("" if hay_ha else "\n(No hay ha.fit: solo RGB)"))
        self.update_preview()

    def _stretched(self, d):
        rgb = mezclar_ha(d["r"], d["g"], d["b"], d["ha"], self.v_ha.get())
        return estirar(rgb, self.v_str.get())

    def separar(self):
        if self.full is None:
            return
        self._msg("Separando estrellas con StarNet... (varios minutos)")
        img = self._stretched(self.full).astype(np.float32)
        cmd("load", self.base)
        with siril.image_lock():  # Siril exige reservar el hilo para cambiar la imagen
            siril.set_image_pixeldata(img)
        cmd("save", "estirada")
        cmd("starnet")
        sl = load_px("starless_estirada")
        sm = load_px("starmask_estirada")
        self.stars_full = (sl, sm)
        h, w = sl.shape[1:]
        f = max(1, int(np.ceil(max(h, w) / PREVIEW_MAX)))
        self.stars_prev = (sl[:, ::f, ::f], sm[:, ::f, ::f])
        self.s_stars.state(["!disabled"])
        self.lbl_stars.config(text="")
        self._msg("Estrellas separadas. Ajusta su cantidad.")
        self.update_preview()

    def _invalidate_stars(self):
        if self.stars_full is not None:
            self.lbl_stars.config(
                text="Has cambiado Ha/estirado: vuelve a pulsar 2")
        self.stars_full = self.stars_prev = None
        self.s_stars.state(["disabled"])

    def _final(self, full):
        if full:
            if self.stars_full is not None:
                return screen(*self.stars_full, self.v_stars.get())
            return self._stretched(self.full)
        if self.stars_prev is not None:
            return screen(*self.stars_prev, self.v_stars.get())
        return self._stretched(self.prev)

    def guardar(self):
        if self.full is None:
            return
        self._msg("Guardando...")
        img = np.clip(self._final(full=True), 0, 1).astype(np.float32)
        cmd("load", self.base)
        with siril.image_lock():  # Siril exige reservar el hilo para cambiar la imagen
            siril.set_image_pixeldata(img)
        cmd("save", "final")
        cmd("savetif", "final")
        cmd("savejpg", "final", "95")
        self._msg("Guardado: final.fit, final.tif, final.jpg")

    # -------------------------------------------------------------- previa
    def _changed(self, which):
        if self.prev is None:
            return
        if not which.startswith("Estrellas"):
            self._invalidate_stars()
        if self._job:
            self.root.after_cancel(self._job)
        self._job = self.root.after(150, self.update_preview)

    def update_preview(self):
        self._job = None
        img = self._final(full=False)
        img = np.flipud(np.transpose(img, (1, 2, 0)))  # FITS va de abajo a arriba
        im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
        self._tk = ImageTk.PhotoImage(im)
        self.canvas.config(image=self._tk)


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
