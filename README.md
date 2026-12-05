# Apilado HaRGB con Siril

Scripts para [Siril](https://siril.org) que apilan las fotos normales y las de H-alpha, las combinan y terminan la imagen con una ventana de deslizadores: intensidad del H-alpha, estirado y cantidad de estrellas.

Pensado para **cámaras de color astromodificadas** (Nikon Z6, Sony A7 III…) con **filtro clip H-alpha**, y **sin darks, flats ni bias**.

> ⚠️ Primera versión, aún sin probar a fondo en Siril. Si algo falla, copia el texto de la consola de Siril y abre un *issue*.

## Qué hay

| Archivo | Para qué |
|---|---|
| `scripts/01_apilado_color.ssf` | Apila las fotos normales → `rgb.fit` |
| `scripts/02_apilado_Ha.ssf` | Apila las fotos con filtro H-alpha → `ha.fit` (usa solo los píxeles rojos del sensor) |
| `scripts/HaRGB_deslizadores.py` | Ventana con deslizadores (Siril 1.4+): alinea y mezcla el Ha, estira, separa estrellas con StarNet y guarda `final.jpg` / `final.tif` |
| `extra/` | Versiones con darks/flats/bias y la versión sin ventana (scripts 03 y 04) |

## Instalar (una vez)

1. **Siril 1.4 o superior**, desde [siril.org](https://siril.org). La ventana usa Python, que Siril incluye desde la 1.4.
2. **StarNet v2**, versión de línea de comandos, desde [starnetastro.com](https://www.starnetastro.com). En Siril: *Preferencias → Varios → ejecutable de StarNet*.
3. Descarga este repositorio (botón verde **Code → Download ZIP**) y descomprímelo. En Siril, ve a *Preferencias → Scripts*, añade la carpeta `scripts` y reinicia Siril.

En Mac, si StarNet no arranca por "desarrollador no identificado":

```sh
xattr -dr com.apple.quarantine ~/Documents/StarNet
chmod +x ~/Documents/StarNet/starnet++
```

## Carpetas de cada sesión

Una carpeta por sesión, con el nombre que quieras. Los nombres de dentro sí tienen que ser exactos:

```
TuCarpeta/
  lights/      ← fotos normales (RAW tal cual)
  process/     ← vacía
  Ha/
    lights/    ← fotos con filtro H-alpha (RAW tal cual)
    process/   ← vacía
```

## Procesar

En Siril, la carpeta de trabajo se elige con el icono de la **casita**.

1. Casita → `TuCarpeta` → *Scripts → 01_apilado_color* → crea `rgb.fit`
2. Casita → `TuCarpeta/Ha` → *Scripts → 02_apilado_Ha* → crea `ha.fit`
3. Casita → `TuCarpeta` → *Scripts → HaRGB_deslizadores*:
   - **1. Preparar**: quita gradientes, alinea el Ha con el color e iguala niveles.
   - Ajusta **Intensidad H-alpha** y **Estirado** mirando la vista previa.
   - **2. Separar estrellas** (StarNet, tarda unos minutos) y ajusta **Estrellas**: 1 = igual, 0 = ninguna.
   - **3. Guardar final**.

Si mueves el H-alpha o el estirado después de separar las estrellas, vuelve a pulsar el botón 2.

## Cómo funciona por dentro

- La mezcla se hace **en lineal**, antes de estirar. Rojo = `max(R, Ha·k)`, y un 15 % del exceso de Ha va al azul para que las zonas HII salgan rosadas en vez de rojo sangre.
- Estirado: punto negro por canal, eliminación de la dominante verde y una curva de medios tonos común que lleva el fondo al valor del deslizador.
- Estrellas: StarNet separa la nebulosa (`starless`) de las estrellas (`starmask`) y se recombinan con fusión *screen*: `1 − (1 − nebulosa)·(1 − estrellas·k)`.

## Consejos de cámara

- RAW **sin comprimir** (en Sony: *Tipo de archivo RAW → Sin comprimir*).
- Desactiva la **reducción de ruido de exposición larga**.
- Mueve un poco el encuadre cada pocas fotos (*dithering*): así el apilado elimina los píxeles calientes aunque no hagas darks.
