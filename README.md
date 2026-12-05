# Apilado HaRGB con Siril

Scripts para [Siril](https://siril.org) que apilan las fotos normales y las de H-alpha, las combinan y terminan la imagen con una ventana de revelado con vista previa en vivo: H-alpha, estirado, color, ruido y estrellas.

Pensado para **cámaras de color astromodificadas** (Nikon Z6, Sony A7 III…) con **filtro clip H-alpha**, y **sin darks, flats ni bias**.

> ⚠️ Primera versión, aún sin probar a fondo en Siril. Si algo falla, copia el texto de la consola de Siril y abre un *issue*.

## Qué hay

| Archivo | Para qué |
|---|---|
| `scripts/01_apilado_color.ssf` | Apila las fotos normales → `rgb.fit` |
| `scripts/02_apilado_Ha.ssf` | Apila las fotos con filtro H-alpha → `ha.fit` (usa solo los píxeles rojos del sensor) |
| `scripts/HaRGB_deslizadores.py` | Ventana de revelado (Siril 1.4+): alinea el Ha, separa estrellas con StarNet, quita el fondo, mezcla, estira y guarda `final.jpg` / `final.tif` |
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
   - Arriba aparece un resumen de lo apilado: fotos, exposición, tiempo total, ISO, focal y calidad de las estrellas (FWHM, redondez).
   - **1. Preparar**: alinea el Ha con el color, recorta a la zona que cubren los dos, separa las estrellas con StarNet, quita el fondo y reduce el ruido. Tarda alrededor de un minuto la primera vez; el resultado queda en la carpeta `revelado` y las siguientes veces carga en un par de segundos (marca *Rehacer* si cambias los apilados).
   - Ajusta los deslizadores mirando la vista previa. Ninguno obliga a repetir el paso 1:
     - *Nebulosa*: intensidad H-alpha, punto negro, estirado, brillo del fondo y contraste.
     - *Color*: saturación, temperatura y tinte.
     - *Ruido*: ruido del fondo (de 0 a 1 reducción NL-Bayes; de 1 a 2, además, suavizado amplio solo en el fondo), ruido de la nebulosa y ruido de color.
     - *Estrellas*: brillo, color y **quitar estrellas débiles** (quita las menos brillantes y deja las brillantes como están; debajo indica cuántas quedan).
   - **2. Guardar final**: crea `final.fit`, `final.tif` y `final.jpg`, y además `nebulosa.tif` y `estrellas.tif` por separado por si quieres retocarlas en otro programa.

## Cómo funciona por dentro

- **Alineado y recorte**: el Ha se alinea con el canal rojo (homografía) y todo se recorta a la zona común, porque el Ha puede cubrir otro campo (otra focal o encuadre).
- **Estrellas primero**: StarNet trabaja sobre los datos lineales (`starnet -stretch`) del RGB y del Ha. Las estrellas salen solo del RGB (`RGB − RGB sin estrellas`), con su color real; del Ha solo se usa la nebulosa, así no aparecen estrellas rojas desplazadas.
- **Fondo**: se quita con RBF (`subsky -rbf`) sobre las imágenes sin estrellas, donde las estrellas no confunden el modelo de fondo.
- **Ruido**: `denoise` de Siril (NL-Bayes) sobre la nebulosa en lineal, una vez en el paso 1. Los deslizadores mezclan la versión original con la limpia, con distinta fuerza en el fondo y en la nebulosa (máscara suave hecha con la imagen limpia).
- **Capa de estrellas**: `RGB − RGB sin estrellas`, enteras y con sus alas, multiplicada por una máscara redonda y suave que deja fuera el ruido del fondo; las alas débiles se suavizan y el núcleo queda nítido.
- **Mezcla en lineal**: rojo = `max(R, fondo + k·(Ha − fondo))`, y un 15 % del exceso va al azul para que las zonas HII salgan rosadas en vez de rojo sangre.
- **Estirado**: punto negro con el mismo margen en los tres canales (fondo neutro), arcsinh sobre la luminancia (conserva el color y protege las zonas brillantes), medios tonos que llevan el fondo al valor elegido y curva de contraste que deja el fondo fijo.
- **Quitar estrellas débiles**: cada estrella se mide por su brillo máximo (en un disco, no en un cuadrado); el umbral se mueve en escala de magnitudes y las estrellas por debajo se quitan enteras, con borde suave.
- **Fusión final** con *screen*: `1 − (1 − nebulosa)·(1 − estrellas)`.

## Consejos de cámara

- RAW **sin comprimir** (en Sony: *Tipo de archivo RAW → Sin comprimir*).
- Desactiva la **reducción de ruido de exposición larga**.
- Mueve un poco el encuadre cada pocas fotos (*dithering*): así el apilado elimina los píxeles calientes aunque no hagas darks.
