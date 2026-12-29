# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Booleanos - Copyright (C) 2026 profepintor
#
# Este programa es software libre: puedes redistribuirlo y/o modificarlo
# bajo los términos de la Licencia Pública General de GNU publicada por la
# Free Software Foundation, ya sea la versión 3 de la Licencia o (a tu
# elección) cualquier versión posterior.
#
# Este programa se distribuye con la esperanza de que sea útil, pero SIN
# NINGUNA GARANTÍA; ni siquiera la garantía implícita de COMERCIABILIDAD o
# IDONEIDAD PARA UN PROPÓSITO PARTICULAR. Consulta la Licencia Pública
# General de GNU para más detalles.
#
# Deberías haber recibido una copia de la Licencia junto con este programa.
# Si no, consulta <https://www.gnu.org/licenses/>.
"""Booleanos: Unión, Intersección y Diferencia con un botón.

Desarrollada con asistencia de IA por "profepintor". País: México.
Fecha de realización: 28/12/2026.
"""

bl_info = {
    "name": "Booleanos",
    "author": "profepintor (desarrollado con asistencia de IA)",
    "version": (1, 2, 1),
    "blender": (4, 2, 0),
    "location": "Vista 3D > Barra lateral (N) > Booleanos",
    "description": "Unión, Intersección y Diferencia entre 2 o más objetos, con vista previa",
    "category": "Object",
}

import bpy
import gpu
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, PointerProperty
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.bvhtree import BVHTree

VERSION = ".".join(str(n) for n in bl_info["version"])
FECHA = "28/12/2026"
PREFIJO = "BCK_preview_"
CLAVE_VISTA = "bck_display_type"
URL_DONAR = "https://www.paypal.com/paypalme/compakuro"
URL_CAFE = "https://buymeacoffee.com/profepintor"

# Orden en que se fueron seleccionando los objetos (identificadores de sesión)
_orden = []
_version_geometria = 0   # aumenta cuando cambia alguna malla
_cache_toque = [None, []]  # [firma de la escena, identificadores que tocan]
_resaltado = {}          # id -> (versión, vértices, triángulos, aristas)
_manejador_dibujo = None


# ---------------------------------------------------------------- selección

def seleccion_ordenada(view_layer):
    """Objetos seleccionados en orden de selección. El primero es la base."""
    seleccionados = {o.session_uid: o for o in view_layer.objects if o.select_get()}
    _orden[:] = [uid for uid in _orden if uid in seleccionados]

    nuevos = [uid for uid in seleccionados if uid not in _orden]
    # Si llegan varios a la vez (selección por caja), el activo va primero
    activo = view_layer.objects.active
    if activo is not None and activo.session_uid in nuevos:
        nuevos.remove(activo.session_uid)
        nuevos.insert(0, activo.session_uid)
    _orden.extend(nuevos)

    return [seleccionados[uid] for uid in _orden]


def problema_de_seleccion(objetos):
    if len(objetos) < 2:
        return "Selecciona 2 objetos o más"
    for o in objetos:
        if o.type != 'MESH':
            return f"'{o.name}' no es una malla"
    base = objetos[0]
    if base.library or base.data.library or base.override_library:
        return "La base está vinculada a otro archivo"
    if base.data.shape_keys:
        return "La base tiene Shape Keys (elimínalas o aplícalas)"
    return None


# ---------------------------------------------------------------- piezas que tocan

def geometria(obj, depsgraph, evaluada=True):
    """Vértices en el espacio del mundo y polígonos de una malla."""
    fuente = obj.evaluated_get(depsgraph) if evaluada else None
    malla = fuente.to_mesh() if evaluada else obj.data
    matriz = obj.matrix_world
    vertices = [matriz @ v.co for v in malla.vertices]
    poligonos = [tuple(p.vertices) for p in malla.polygons]
    if evaluada:
        fuente.to_mesh_clear()
    return vertices, poligonos


def limites(vertices):
    return (Vector([min(v[i] for v in vertices) for i in range(3)]),
            Vector([max(v[i] for v in vertices) for i in range(3)]))


def dentro(punto, arbol):
    """Un punto está dentro de una malla cerrada si un rayo la cruza un número impar de veces."""
    direccion = Vector((0.5773, 0.5798, 0.5749)).normalized()
    cruces = 0
    while cruces < 1000:
        impacto = arbol.ray_cast(punto, direccion)[0]
        if impacto is None:
            break
        cruces += 1
        punto = impacto + direccion * 1e-4
    return cruces % 2 == 1


def puntos_de_prueba(vertices, poligonos):
    """Vértices, centros de cara y mitades de arista (con un tope para mallas pesadas)."""
    def centro(indices):
        return sum((vertices[i] for i in indices), Vector()) / len(indices)

    paso_v = max(1, len(vertices) // 700)
    paso_p = max(1, len(poligonos) // 700)
    yield from vertices[::paso_v]
    for poligono in poligonos[::paso_p]:
        yield centro(poligono)
        for i in range(len(poligono)):
            yield centro((poligono[i - 1], poligono[i]))


def alcanza(puntos, arbol):
    """¿Algún punto está sobre la superficie o dentro de la otra malla?"""
    return any(arbol.find_nearest(p, 1e-4)[0] is not None or dentro(p, arbol)
               for p in puntos)


def piezas_que_tocan(context, base):
    """Mallas visibles que cruzan, rozan o están dentro del objeto principal."""
    view_layer = context.view_layer
    candidatas = [o for o in view_layer.objects
                  if o.type == 'MESH' and o != base and o.visible_get()]
    firma = (_version_geometria, base.session_uid,
             tuple(tuple(v for fila in o.matrix_world for v in fila) for o in [base] + candidatas),
             tuple(o.session_uid for o in candidatas))

    if _cache_toque[0] != firma:
        depsgraph = context.evaluated_depsgraph_get()
        tocan = []
        # La base se mide SIN modificadores (ni los de la vista previa)
        vb, pb = geometria(base, depsgraph, evaluada=False)
        if pb:
            arbol_base = BVHTree.FromPolygons(vb, pb, epsilon=1e-5)
            min_b, max_b = limites(vb)
            for o in candidatas:
                vp, pp = geometria(o, depsgraph)
                if not pp:
                    continue
                min_p, max_p = limites(vp)
                if any(min_p[i] > max_b[i] + 1e-4 or max_p[i] < min_b[i] - 1e-4 for i in range(3)):
                    continue
                arbol = BVHTree.FromPolygons(vp, pp, epsilon=1e-5)
                # Los puntos cubren caras alineadas y piezas contenidas
                if (arbol_base.overlap(arbol)
                        or alcanza(puntos_de_prueba(vp, pp), arbol_base)
                        or alcanza(puntos_de_prueba(vb, pb), arbol)):
                    tocan.append(o.session_uid)
        _cache_toque[:] = [firma, tocan]

    return [o for o in candidatas if o.session_uid in _cache_toque[1]]


def participantes(context):
    """Devuelve ([base, pieza, ...], problema o None)."""
    base = context.scene.bck_principal
    if base is None:
        objetos = seleccion_ordenada(context.view_layer)
    else:
        if base.name not in context.view_layer.objects or not base.visible_get():
            return [], "El objeto principal está oculto o excluido"
        objetos = [base] + piezas_que_tocan(context, base)
        if len(objetos) < 2:
            return objetos, "Ninguna pieza toca al objeto principal"
    return objetos, problema_de_seleccion(objetos)


# ---------------------------------------------------------------- resaltado

def guardar_resaltado(context, piezas):
    """Guarda la forma de cada pieza para dibujarla transparente."""
    depsgraph = None
    for o in piezas:
        guardado = _resaltado.get(o.session_uid)
        if guardado and guardado[0] == _version_geometria:
            continue
        depsgraph = depsgraph or context.evaluated_depsgraph_get()
        fuente = o.evaluated_get(depsgraph)
        malla = fuente.to_mesh()
        malla.calc_loop_triangles()
        _resaltado[o.session_uid] = (
            _version_geometria,
            [v.co.copy() for v in malla.vertices],
            [tuple(t.vertices) for t in malla.loop_triangles],
            [tuple(e.vertices) for e in malla.edges],
        )
        fuente.to_mesh_clear()


def dibujar_resaltado():
    """Caras transparentes y aristas de color sobre las piezas que están actuando."""
    context = bpy.context
    escena = context.scene
    if not getattr(escena, "bck_vista_previa", False):
        return
    piezas = [o for o in context.view_layer.objects
              if CLAVE_VISTA in o and o.session_uid in _resaltado and o.visible_get()]
    if not piezas:
        return

    color = tuple(escena.bck_color)
    caras = gpu.shader.from_builtin('UNIFORM_COLOR')
    lineas_gl = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_mask_set(False)
    for o in piezas:
        _, vertices, triangulos, aristas = _resaltado[o.session_uid]
        with gpu.matrix.push_pop():
            gpu.matrix.multiply_matrix(o.matrix_world)
            gpu.state.depth_test_set('LESS_EQUAL')
            caras.uniform_float("color", color + (escena.bck_opacidad,))
            batch_for_shader(caras, 'TRIS', {"pos": vertices}, indices=triangulos).draw(caras)
            # Las aristas se ven siempre, incluso a través de la base
            gpu.state.depth_test_set('NONE')
            lineas_gl.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
            lineas_gl.uniform_float("lineWidth", 2.5)
            lineas_gl.uniform_float("color", color + (1.0,))
            batch_for_shader(lineas_gl, 'LINES', {"pos": vertices}, indices=aristas).draw(lineas_gl)
    gpu.state.depth_mask_set(True)
    gpu.state.blend_set('NONE')


def redibujar():
    for ventana in getattr(bpy.context.window_manager, "windows", []):
        for area in ventana.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


# ---------------------------------------------------------------- vista previa

def agregar_booleana(base, otro, operacion, nombre):
    mod = base.modifiers.new(nombre, 'BOOLEAN')
    mod.operation = operacion
    mod.object = otro
    mod.solver = 'EXACT'
    mod.material_mode = 'TRANSFER'
    return mod


def limpiar_vista_previa():
    """Quita los modificadores temporales y restaura cómo se dibujan los objetos."""
    for o in bpy.data.objects:
        for mod in [m for m in o.modifiers if m.name.startswith(PREFIJO)]:
            o.modifiers.remove(mod)
        if CLAVE_VISTA in o:
            o.display_type = o[CLAVE_VISTA]
            del o[CLAVE_VISTA]


def estado_actual():
    estado = []
    for o in bpy.data.objects:
        for m in o.modifiers:
            if m.name.startswith(PREFIJO):
                otro = m.object.session_uid if m.object else 0
                estado.append((o.session_uid, otro, m.operation))
    return estado


def actualizar_vista_previa(context):
    """Sincroniza la vista previa con las piezas y la operación elegida."""
    view_layer = context.view_layer
    seleccion_ordenada(view_layer)  # registra el orden de los clics
    escena = context.scene

    if not escena.bck_vista_previa:
        return
    # No tocar nada mientras se edita una malla
    if view_layer.objects.active and view_layer.objects.active.mode != 'OBJECT':
        return

    objetos, problema = participantes(context)
    if problema:
        deseado = []
    else:
        base = objetos[0]
        deseado = [(base.session_uid, o.session_uid, escena.bck_operacion)
                   for o in objetos[1:]]
        guardar_resaltado(context, objetos[1:])

    if estado_actual() == deseado:
        return

    limpiar_vista_previa()
    redibujar()
    if not deseado:
        return

    base = objetos[0]
    for i, otro in enumerate(objetos[1:]):
        mod = agregar_booleana(base, otro, escena.bck_operacion, f"{PREFIJO}{i}")
        mod.show_render = False  # la vista previa nunca sale en el render
        # Arriba de la pila, igual que al ejecutar
        base.modifiers.move(len(base.modifiers) - 1, i)
        otro[CLAVE_VISTA] = otro.display_type
        otro.display_type = 'WIRE'


def al_cambiar_opcion(self, context):
    if context.scene.bck_vista_previa:
        actualizar_vista_previa(context)
    else:
        limpiar_vista_previa()
    redibujar()


def al_elegir_principal(self, context):
    if context.scene.bck_principal is not None and not context.scene.bck_vista_previa:
        context.scene.bck_vista_previa = True  # activa la vista previa
    else:
        al_cambiar_opcion(self, context)


def es_malla_de_la_escena(self, obj):
    return obj.type == 'MESH' and obj.name in self.objects


def vigilante():
    """Revisa la selección varias veces por segundo."""
    try:
        actualizar_vista_previa(bpy.context)
    except Exception as error:  # el temporizador no debe detenerse
        print("Booleanos:", error)
    return 0.2


@persistent
def antes_de_guardar(_archivo):
    limpiar_vista_previa()  # el .blend nunca se guarda con modificadores temporales


@persistent
def despues_de_cargar(_archivo):
    _orden.clear()
    _resaltado.clear()
    _cache_toque[:] = [None, []]
    limpiar_vista_previa()


@persistent
def al_actualizar_escena(_escena, depsgraph):
    global _version_geometria
    if any(u.is_updated_geometry for u in depsgraph.updates):
        _version_geometria += 1


# ---------------------------------------------------------------- operadores

class BCK_OT_ejecutar(bpy.types.Operator):
    bl_idname = "object.bck_ejecutar"
    bl_label = "Ejecutar"
    bl_description = "Aplica la operación elegida sobre el primer objeto seleccionado"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        limpiar_vista_previa()
        objetos, problema = participantes(context)
        if problema:
            self.report({'WARNING'}, problema)
            return {'CANCELLED'}

        escena = context.scene
        base, otros = objetos[0], objetos[1:]

        original = base.data
        trabajo = original.copy()  # si algo falla, el original queda intacto
        base.data = trabajo
        temporales = []
        try:
            for i, otro in enumerate(otros):
                mod = agregar_booleana(base, otro, escena.bck_operacion, f"BCK_aplicar_{i}")
                nombre = mod.name
                temporales.append(nombre)
                base.modifiers.move(len(base.modifiers) - 1, 0)
                with context.temp_override(object=base, active_object=base):
                    bpy.ops.object.modifier_apply(modifier=nombre)
            if not base.data.polygons:
                raise RuntimeError("el resultado queda vacío (¿los objetos no se tocan?)")
        except RuntimeError as error:
            for nombre in temporales:
                if nombre in base.modifiers:
                    base.modifiers.remove(base.modifiers[nombre])
            fallida = base.data
            base.data = original
            bpy.data.meshes.remove(fallida)
            self.report({'ERROR'}, f"No se aplicó la operación: {error}")
            return {'CANCELLED'}

        nombre_malla = original.name
        if original.users == 0:
            bpy.data.meshes.remove(original)
            base.data.name = nombre_malla

        cantidad = len(otros)
        for otro in otros:
            if escena.bck_conservar:
                otro.select_set(False)  # la pieza queda intacta en su lugar
            else:
                bpy.data.objects.remove(otro, do_unlink=True)

        # Ya se aplicó: se apaga la vista previa para ver el resultado real
        escena.bck_vista_previa = False
        base.select_set(True)
        context.view_layer.objects.active = base
        self.report({'INFO'}, f"Listo: {cantidad} objeto(s) aplicados sobre '{base.name}'")
        return {'FINISHED'}


class BCK_OT_base_activa(bpy.types.Operator):
    bl_idname = "object.bck_base_activa"
    bl_label = "Usar el activo como base"
    bl_description = "Convierte el objeto activo (último clic) en la base"

    def execute(self, context):
        seleccion_ordenada(context.view_layer)
        activo = context.view_layer.objects.active
        if activo is None or activo.session_uid not in _orden:
            self.report({'WARNING'}, "El objeto activo no está seleccionado")
            return {'CANCELLED'}
        _orden.remove(activo.session_uid)
        _orden.insert(0, activo.session_uid)
        actualizar_vista_previa(context)
        return {'FINISHED'}


class BCK_OT_donar(bpy.types.Operator):
    bl_idname = "wm.bck_donar"
    bl_label = "Donar por paypal.com"
    bl_description = "Apoya el proyecto por PayPal (abre tu navegador)"

    def execute(self, context):
        bpy.ops.wm.url_open(url=URL_DONAR)
        return {'FINISHED'}


class BCK_OT_cafe(bpy.types.Operator):
    bl_idname = "wm.bck_cafe"
    bl_label = "Donar por buymeacoffee.com"
    bl_description = "Apoya a profepintor en Buy Me a Coffee (abre tu navegador)"

    def execute(self, context):
        bpy.ops.wm.url_open(url=URL_CAFE)
        return {'FINISHED'}


def lineas(layout, textos):
    columna = layout.column(align=True)
    for texto in textos:
        columna.label(text=texto)


class BCK_OT_ayuda(bpy.types.Operator):
    bl_idname = "wm.bck_ayuda"
    bl_label = "Ayuda - Booleanos"
    bl_description = "Cómo funciona el addon"

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=430)

    def execute(self, context):
        return {'FINISHED'}

    def draw(self, context):
        layout = self.layout
        layout.label(text=f"Ayuda - Versión {VERSION}", icon='QUESTION')
        lineas(layout.box(), [
            "MODO OBJETO PRINCIPAL (automático)",
            "1. Elige el 'Objeto principal' en la lista o con el cuentagotas.",
            "2. Todas las piezas visibles que lo toquen actúan sobre él.",
            "3. Se ven transparentes, con aristas de color.",
            "   Ajusta 'Opacidad' y 'Color de piezas' a tu gusto.",
            "4. Elige la acción y pulsa 'Ejecutar'.",
            "Para excluir una pieza, sepárala u ocúltala (H).",
        ])
        lineas(layout.box(), [
            "MODO SELECCIÓN (Objeto principal vacío)",
            "1. Clic en la base y Shift + clic en las demás piezas.",
            "2. Con caja o 'A', la base es el objeto activo.",
        ])
        lineas(layout.box(), [
            "Unión: fusiona las piezas con la base.",
            "Intersección: deja solo el volumen común a TODOS.",
            "Diferencia: resta las piezas a la base.",
        ])
        lineas(layout.box(), [
            "'Conservar pieza' deja intactas las piezas que actúan.",
            "Muévelas después para ver el resultado.",
            "Si la desmarcas, se eliminan. Ctrl + Z deshace.",
            "Usa mallas cerradas, sin huecos.",
            "Apaga la vista previa antes de exportar.",
        ])


class BCK_OT_creditos(bpy.types.Operator):
    bl_idname = "wm.bck_creditos"
    bl_label = "Créditos - Booleanos"
    bl_description = "Información de la aplicación y autoría"

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=340)

    def execute(self, context):
        return {'FINISHED'}

    def draw(self, context):
        layout = self.layout
        layout.label(text="Créditos", icon='INFO')
        lineas(layout.box(), [
            "Aplicación: Booleanos",
            f"Versión: {VERSION}",
            "Addon para Blender de operaciones booleanas",
        ])
        lineas(layout.box(), [
            "Desarrollada con asistencia de IA por",
            '"profepintor"',
            "País: México",
            f"Fecha de realización: {FECHA}",
            "Licencia: GPL 3.0 o posterior",
        ])
        lineas(layout.box(), [
            "Apoya el proyecto:",
            "paypal.com/paypalme/compakuro",
            "buymeacoffee.com/profepintor",
        ])
        layout.operator(BCK_OT_donar.bl_idname, icon='FUND')
        layout.operator(BCK_OT_cafe.bl_idname, icon='FUND')


# ---------------------------------------------------------------- panel

class BCK_PT_panel(bpy.types.Panel):
    bl_idname = "BCK_PT_panel"
    bl_label = "Booleanos"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Booleanos"

    def draw(self, context):
        layout = self.layout
        escena = context.scene
        objetos, problema = participantes(context)

        layout.label(text="Objeto principal:")
        layout.prop(escena, "bck_principal", text="")  # lista + cuentagotas
        layout.prop(escena, "bck_operacion", text="Acción")
        layout.prop(escena, "bck_vista_previa")
        layout.prop(escena, "bck_conservar")
        layout.prop(escena, "bck_color")
        layout.prop(escena, "bck_opacidad", slider=True)

        caja = layout.box()
        if context.mode != 'OBJECT':
            caja.label(text="Cambia a Modo Objeto", icon='ERROR')
        elif problema:
            caja.label(text=problema, icon='INFO')
        else:
            caja.label(text=f"Base: {objetos[0].name}", icon='OBJECT_DATA')
            caja.label(text=f"Piezas que actúan: {len(objetos) - 1}")
            for o in objetos[1:9]:
                caja.label(text=o.name, icon='MESH_DATA')
            if len(objetos) > 9:
                caja.label(text=f"... y {len(objetos) - 9} más")
        if escena.bck_principal is None and len(objetos) > 1:
            caja.operator(BCK_OT_base_activa.bl_idname)

        fila = layout.row()
        fila.scale_y = 1.6
        fila.enabled = problema is None
        fila.operator(BCK_OT_ejecutar.bl_idname, icon='PLAY')

        fila = layout.row(align=True)
        fila.operator(BCK_OT_ayuda.bl_idname, text="Ayuda", icon='QUESTION')
        fila.operator(BCK_OT_creditos.bl_idname, text="Créditos", icon='INFO')
        layout.operator(BCK_OT_donar.bl_idname, icon='FUND')
        layout.operator(BCK_OT_cafe.bl_idname, icon='FUND')
        layout.label(text=f"Versión {VERSION}")


# ---------------------------------------------------------------- registro

CLASES = (BCK_OT_ejecutar, BCK_OT_base_activa, BCK_OT_ayuda,
          BCK_OT_creditos, BCK_OT_donar, BCK_OT_cafe, BCK_PT_panel)


def register():
    for clase in CLASES:
        bpy.utils.register_class(clase)
    bpy.types.Scene.bck_operacion = EnumProperty(
        name="Acción",
        items=[
            ('UNION', "Unión (fusionar)", "Fusiona los objetos", 'SELECT_EXTEND', 0),
            ('INTERSECT', "Intersección", "Deja el volumen común", 'SELECT_INTERSECT', 1),
            ('DIFFERENCE', "Diferencia", "Resta los demás a la base", 'SELECT_SUBTRACT', 2),
        ],
        default='DIFFERENCE',
        update=al_cambiar_opcion,
    )
    bpy.types.Scene.bck_vista_previa = BoolProperty(
        name="Vista previa",
        description="Muestra el resultado antes de ejecutar",
        default=False,
        update=al_cambiar_opcion,
    )
    bpy.types.Scene.bck_conservar = BoolProperty(
        name="Conservar pieza",
        description="Conserva intactas las piezas que afectan al objeto principal",
        default=True,
    )
    bpy.types.Scene.bck_principal = PointerProperty(
        name="Objeto principal",
        description="Objeto afectado por todas las piezas que lo tocan",
        type=bpy.types.Object,
        poll=es_malla_de_la_escena,
        update=al_elegir_principal,
    )
    bpy.types.Scene.bck_color = FloatVectorProperty(
        name="Color de piezas",
        subtype='COLOR',
        size=3, min=0.0, max=1.0,
        default=(1.0, 0.0, 0.8),
    )
    bpy.types.Scene.bck_opacidad = FloatProperty(
        name="Opacidad",
        description="Opacidad de las piezas que interactúan (0 = invisibles, 1 = sólidas)",
        subtype='FACTOR',
        min=0.0, max=1.0,
        default=0.2,
        update=lambda self, context: redibujar(),
    )
    global _manejador_dibujo
    _manejador_dibujo = bpy.types.SpaceView3D.draw_handler_add(
        dibujar_resaltado, (), 'WINDOW', 'POST_VIEW')
    bpy.app.handlers.depsgraph_update_post.append(al_actualizar_escena)
    bpy.app.handlers.save_pre.append(antes_de_guardar)
    bpy.app.handlers.load_post.append(despues_de_cargar)
    bpy.app.timers.register(vigilante, first_interval=0.2, persistent=True)


def unregister():
    global _manejador_dibujo
    if _manejador_dibujo is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_manejador_dibujo, 'WINDOW')
        _manejador_dibujo = None
    if bpy.app.timers.is_registered(vigilante):
        bpy.app.timers.unregister(vigilante)
    for lista, funcion in ((bpy.app.handlers.save_pre, antes_de_guardar),
                           (bpy.app.handlers.load_post, despues_de_cargar),
                           (bpy.app.handlers.depsgraph_update_post, al_actualizar_escena)):
        if funcion in lista:
            lista.remove(funcion)
    # Al activar o desactivar, Blender puede no dar acceso a los datos
    if hasattr(bpy.data, "objects"):
        limpiar_vista_previa()
    del bpy.types.Scene.bck_opacidad
    del bpy.types.Scene.bck_color
    del bpy.types.Scene.bck_principal
    del bpy.types.Scene.bck_conservar
    del bpy.types.Scene.bck_vista_previa
    del bpy.types.Scene.bck_operacion
    for clase in reversed(CLASES):
        bpy.utils.unregister_class(clase)


if __name__ == "__main__":
    register()
