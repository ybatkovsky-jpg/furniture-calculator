"""Собрать Blender-сцену полной кухни REAL-KITCHEN-02 версии 4.

Запуск:
  blender --background --python build_kitchen_v4_blender.py -- \
      <geometry.json> <output.blend> <preview.png>

Геометрия — фактические панели B3D v6 в фактических координатах восьми
модулей. Для каждой комплектации (Стандарт/Премиум/VIP) создаётся своя
коллекция; материалы названы реальными артикулами действующего прайса.
"""

from __future__ import annotations

import json
import sys

import bpy
import math
from mathutils import Vector


def material_for(
    tier: str,
    role: str,
    article_map: dict,
    colors: dict,
    cache: dict,
):
    info = article_map.get(role) or {}
    article = info.get("article") or "—"
    price_name = info.get("price_name") or "профиль / цена не подтверждена"
    key = (tier, role, article, price_name)
    cached = cache.get(key)
    if cached is not None:
        return cached
    mat = bpy.data.materials.new(
        name=f"{tier} | {article} | {price_name}"
    )
    mat.use_nodes = True
    color = colors.get(role, (0.7, 0.7, 0.7, 1.0))
    if role == "glass":
        color = (0.55, 0.78, 0.88, 0.35)
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Roughness"].default_value = (
            0.08 if role == "glass" else 0.55
        )
        if role == "glass" and "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = 0.35
    mat.diffuse_color = color
    cache[key] = mat
    return mat


def add_box(collection, name, bounds, material):
    x0, y0, z0 = bounds["min"]
    x1, y1, z1 = bounds["max"]
    dx = max(0.1, (x1 - x0) / 1000.0)
    dy = max(0.1, (y1 - y0) / 1000.0)
    dz = max(0.1, (z1 - z0) / 1000.0)
    mesh = bpy.data.meshes.new(name + "_mesh")
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.mesh.primitive_cube_add(
        size=1, location=(
            (x0 + x1) / 2000.0,
            (y0 + y1) / 2000.0,
            (z0 + z1) / 2000.0,
        )
    )
    cube = bpy.context.active_object
    cube.name = name
    cube.data.name = name + "_mesh"
    cube.scale = (dx, dy, dz)
    cube.data.materials.append(material)
    # move the cube from the active collection into the target collection
    for coll in list(cube.users_collection):
        if coll is not collection:
            coll.objects.unlink(cube)
    if cube.name not in collection.objects:
        collection.objects.link(cube)
    # remove the temporary empty mesh object created above
    try:
        if obj.name in bpy.data.objects and obj is not cube:
            bpy.data.objects.remove(obj, do_unlink=True)
    except Exception:
        pass
    return cube


def main() -> int:
    argv = sys.argv
    if "--" not in argv:
        raise SystemExit("нужны аргументы: geometry.json output.blend preview.png")
    args = argv[argv.index("--") + 1:]
    geometry_path = args[0]
    blend_path = args[1]
    preview_path = args[2] if len(args) > 2 else ""
    data = json.loads(open(geometry_path, encoding="utf-8").read())

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene["project"] = "REAL-KITCHEN-02"
    scene["version"] = 4
    scene["source"] = geometry_path

    tier_names = {
        "base": "base_Стандарт",
        "standard": "standard_Премиум",
        "comfort": "comfort_VIP",
    }
    colors = {
        "ldsp": (0.82, 0.80, 0.75, 1.0),
        "facades_18": (0.95, 0.94, 0.91, 1.0),
        "facades_16": (0.93, 0.92, 0.89, 1.0),
        "hdf": (0.62, 0.56, 0.47, 1.0),
        "glass": (0.55, 0.78, 0.88, 0.35),
        "profile": (0.55, 0.55, 0.55, 1.0),
        "other": (0.75, 0.75, 0.75, 1.0),
    }
    # Определённая визуальная разница комплектаций.
    tier_colors = {
        "base": {
            "ldsp": (0.86, 0.84, 0.79, 1.0),
            "facades_18": (0.97, 0.96, 0.93, 1.0),
            "facades_16": (0.95, 0.94, 0.91, 1.0),
        },
        "standard": {
            "ldsp": (0.72, 0.69, 0.62, 1.0),
            "facades_18": (0.84, 0.82, 0.77, 1.0),
            "facades_16": (0.84, 0.82, 0.77, 1.0),
        },
        "comfort": {
            "ldsp": (0.88, 0.86, 0.82, 1.0),
            "facades_18": (0.99, 0.99, 0.99, 1.0),
            "facades_16": (0.99, 0.99, 0.99, 1.0),
        },
    }
    material_cache: dict = {}
    collections = {}
    total_panels = 0
    for tier in ("base", "standard", "comfort"):
        collection = bpy.data.collections.new(tier_names[tier])
        scene.collection.children.link(collection)
        collections[tier] = collection
        palette = dict(colors)
        palette.update(tier_colors[tier])
        article_map = data["tiers"][tier]["articles"]
        for module in data["modules"]:
            for index, panel in enumerate(module["panels"]):
                role = panel["role"]
                material = material_for(
                    tier, role, article_map, palette, material_cache
                )
                name = (
                    f"{tier}_{module['id']}_{index:02d}_"
                    f"{str(panel.get('name') or 'panel')[:35]}"
                )
                add_box(collection, name, panel["bounds_mm"], material)
                total_panels += 1
        if tier != "base":
            collection.hide_render = True
            collection.hide_viewport = True

    # Context: floor, wall, light and camera.
    floor_material = bpy.data.materials.new("Контекст | пол")
    floor_material.use_nodes = True
    floor_material.diffuse_color = (0.22, 0.22, 0.24, 1.0)
    bpy.ops.mesh.primitive_plane_add(
        size=5.2, location=(1.9, -0.01, 0.35)
    )
    floor = bpy.context.active_object
    floor.name = "Context_Floor"
    floor.rotation_euler = (math.radians(90), 0, 0)
    floor.data.materials.append(floor_material)
    wall_material = bpy.data.materials.new("Контекст | стена")
    wall_material.use_nodes = True
    wall_material.diffuse_color = (0.72, 0.73, 0.76, 1.0)
    bpy.ops.mesh.primitive_plane_add(
        size=4.6, location=(1.9, 1.55, -0.02)
    )
    wall = bpy.context.active_object
    wall.name = "Context_Back_Wall"
    wall.data.materials.append(wall_material)
    bpy.ops.object.light_add(
        type="AREA", location=(1.9, 3.2, 3.0)
    )
    light = bpy.context.active_object
    light.name = "Key_Light"
    light.data.energy = 700
    light.data.size = 4
    light.rotation_euler = (math.radians(25), 0, math.radians(-25))
    bpy.ops.object.camera_add(
        location=(1.9, 1.27, 7.8)
    )
    camera = bpy.context.active_object
    camera.name = "Acceptance_Camera"
    # Строго фронтальный вид: камера смотрит вдоль −Z, верх — +Y.
    camera.rotation_euler = (0.0, 0.0, 0.0)
    camera.data.lens = 50
    scene.camera = camera
    scene["total_panels_all_tiers"] = total_panels
    scene["tier_articles"] = json.dumps(
        {
            tier: {
                role: (info or {}).get("article")
                for role, info in data["tiers"][tier]["articles"].items()
            }
            for tier in ("base", "standard", "comfort")
        },
        ensure_ascii=False,
    )
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    if preview_path:
        scene.render.engine = "BLENDER_WORKBENCH"
        try:
            scene.display.shading.light = "STUDIO"
            scene.display.shading.color_type = "MATERIAL"
            scene.display.shading.show_shadows = True
        except Exception:
            pass
        scene.render.resolution_x = 1400
        scene.render.resolution_y = 900
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = preview_path
        try:
            bpy.ops.render.render(write_still=True)
        except Exception as exc:
            print("RENDER_WARNING:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
