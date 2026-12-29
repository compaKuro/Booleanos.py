# Booleanos

Addon para Blender que aplica **Unión**, **Diferencia** e **Intersección** entre 2 o más objetos con un botón, sin ir a los modificadores.

![Portada de Booleanos](1_portada.png)

## Características

- Unión, diferencia e intersección desde un solo panel.
- **Objeto principal** con lista desplegable y cuentagotas.
- Detección automática de las piezas visibles que tocan al objeto principal.
- Modo manual por selección de objetos.
- Vista previa antes de aplicar.
- Piezas transparentes con aristas de color y **opacidad ajustable**.
- Opción **Conservar pieza** para mantener intactas las piezas usadas.
- Botones de Ayuda y Créditos.

## Instalación

1. Descarga `Booleanos.py`.
2. En Blender abre **Edit > Preferences > Add-ons**.
3. En el menú de la flecha elige **Install from Disk** y selecciona el archivo.
4. Activa la casilla **Booleanos**.
5. En la vista 3D pulsa **N** y abre la pestaña **Booleanos**.

## Uso

![Cómo funciona](2_como_funciona.png)

### Con objeto principal

1. Elige el **Objeto principal** en la lista o con el cuentagotas.
2. Coloca las piezas de modo que lo toquen.
3. Elige la acción.
4. Revisa la vista previa.
5. Pulsa **Ejecutar**.

### Por selección

Deja vacío **Objeto principal**, haz clic en la base y con **Shift + clic** selecciona las demás piezas. Si seleccionas con caja o con la tecla **A**, la base es el objeto activo.

## Operaciones

![Las tres operaciones](3_operaciones.png)

| Acción | Resultado |
|---|---|
| Unión | Fusiona las piezas con el objeto principal |
| Diferencia | Resta las piezas al objeto principal |
| Intersección | Deja solo el volumen que **todos** comparten |

## Opacidad

![Opacidad ajustable](4_opacidad.png)

## Consejos

- Usa mallas cerradas, sin huecos.
- Para excluir una pieza, apártala u ocúltala con **H**.
- Desactiva la vista previa antes de exportar.
- **Ctrl + Z** deshace la operación.
- El objeto principal no puede tener Shape Keys.

## Compatibilidad

Versión **1.2.1**. La lógica se probó sin interfaz gráfica en Blender **4.2** y **5.2**.

> Las imágenes son renders ilustrativos, no capturas de la interfaz.

## Autoría

Desarrollado con asistencia de IA por **profepintor**.
País: México. Fecha de realización: 28/12/2026.

## Apoya el proyecto

- [Donar por paypal.com](https://www.paypal.com/paypalme/compakuro)
- [Donar por buymeacoffee.com](https://buymeacoffee.com/profepintor)

## Licencia

[GPL 3.0 o posterior](https://www.gnu.org/licenses/gpl-3.0.html). Copyright (C) 2026 profepintor.
