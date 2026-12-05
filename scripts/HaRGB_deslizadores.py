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


def load_px(name):
    """Carga un FITS en Siril y devuelve sus píxeles como float32 0..1."""
    cmd("load", name)
    a = np.asarray(siril.get_image_pixeldata(), dtype=np.float32)
    if a.max() > 1.5:  # imagen de 16 bits
        a /= 65535.0
    return a


def mono(a):
    return np.squeeze(a)


def mtf(x, m):
    return ((m - 1.0) * x) / ((2.0 * m - 1.0) * x - m)


def midtone_for(med, target):
    """Valor de medios tonos que lleva la mediana 'med' al fondo 'target'."""
    med = float(np.clip(med, 1e-6, 0.999))
    return med * (1.0 - target) / (med - 2.0 * target * med + target)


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
    for c in range(3):
        ch = rgb[c]
        sub = ch[::4, ::4]
        med = np.median(sub)
        mad = np.median(np.abs(sub - med)) * 1.4826
        bp = max(med - 2.8 * mad, 0.0)
        out[c] = np.clip((ch - bp) / (1.0 - bp), 0, 1)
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

        cmd("set32bits")
        cmd("load", "rgb")
        cmd("subsky", "1")
        cmd("save", "rgb_bg")
        cmd("split", "r", "g", "b")
        ha = None
        if hay_ha:
            cmd("load", "ha")
            cmd("subsky", "1")
            cmd("save", "ha_bg")
            al = os.path.join(wd, "alinear")
            shutil.rmtree(al, ignore_errors=True)
            os.makedirs(al)
            cmd("load", "r")
            cmd("save", "alinear/01_r")
            cmd("load", "ha_bg")
            cmd("save", "alinear/02_ha")
            cmd("cd", "alinear")
            cmd("convert", "al")
            cmd("setref", "al", "1")
            cmd("register", "al", "-transf=homography")
            cmd("load", "r_al_00002")
            cmd("linear_match", "r_al_00001", "0", "0.92")
            cmd("save", "../ha_lm")
            cmd("cd", "..")
            ha = mono(load_px("ha_lm"))

        self.full = {
            "r": mono(load_px("r")),
            "g": mono(load_px("g")),
            "b": mono(load_px("b")),
            "ha": ha,
        }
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
        cmd("load", "rgb_bg")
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
        cmd("load", "rgb_bg")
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
