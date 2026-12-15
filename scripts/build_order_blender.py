"""Собрать Blender-сцену заказа из фактических панелей B3D.

Запуск:
  blender --background --python scripts/build_order_blender.py -- \
      <geometry.json> <output.blend> <preview_dir>

В сцене три коллекции комплектаций; геометрия общая, материалы названы
реальными артикулами и позициями действующего прайса.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy


def material_for(
    tier: str,
    role: str,
    article_map: dict,
    colors: dict,
    cache: dict,
):
    info = article_map.get(role) or {}
    article = info.get("article") or "—"
    price_name = info.get("price_name") or "цена не подтверждена"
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
    bpy.ops.mesh.primitive_cube_add(
        size=1.0,
        location=(
            (x0 + x1) / 2000.0,
            (y0 + y1) / 2000.0,
            (z0 + z1) / 2000.0,
        ),
    )
    cube = bpy.context.active_object
    cube.name = name
    cube.scale = (dx, dy, dz)
    cube.data.materials.append(material)
    for coll in list(cube.users_collection):
        if coll is not collection:
            coll.objects.unlink(cube)
    if cube.name not in collection.objects:
        collection.objects.link(cube)
    return cube


def main() -> int:
    argv = sys.argv
    if "--" not in argv:
        raise SystemExit("нужны аргументы: geometry.json output.blend preview_dir")
    args = argv[argv.index("--") + 1:]
    geometry_path = Path(args[0])
    blend_path = Path(args[1])
    preview_dir = Path(args[2]) if len(args) > 2 else blend_path.parent
    preview_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(geometry_path.read_text(encoding="utf-8"))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene["project"] = str(data.get("project") or "order")
    scene["source"] = str(geometry_path)
    scene["editable_configurations"] = True

    colors = {
        "ldsp": (0.82, 0.80, 0.75, 1.0),
        "facades_18": (0.95, 0.94, 0.91, 1.0),
        "facades_16": (0.93, 0.92, 0.89, 1.0),
        "hdf": (0.62, 0.56, 0.47, 1.0),
        "glass": (0.55, 0.78, 0.88, 0.35),
        "profile": (0.55, 0.55, 0.55, 1.0),
        "other": (0.75, 0.75, 0.75, 1.0),
    }
    tier_colors = {
        "base": {
            "ldsp": (0.86, 0.84, 0.79, 1.0),
            "facades_18": (0.93, 0.87, 0.76, 1.0),
            "facades_16": (0.91, 0.85, 0.74, 1.0),
        },
        "standard": {
            "ldsp": (0.72, 0.69, 0.62, 1.0),
            "facades_18": (0.70, 0.70, 0.71, 1.0),
            "facades_16": (0.70, 0.70, 0.71, 1.0),
        },
        "comfort": {
            "ldsp": (0.88, 0.86, 0.82, 1.0),
            "facades_18": (0.99, 0.99, 0.99, 1.0),
            "facades_16": (0.99, 0.99, 0.99, 1.0),
        },
    }
    tiers = data.get("tiers") or {}
    material_cache = {}
    collections = {}
    total_panels = 0
    extents = [0.0, 0.0, 0.0]
    for tier in ("base", "standard", "comfort"):
        collection = bpy.data.collections.new(tier)
        scene.collection.children.link(collection)
        collections[tier] = collection
        palette = dict(colors)
        palette.update(tier_colors.get(tier, {}))
        article_map = (tiers.get(tier) or {}).get("articles") or {}
        for module in data.get("modules") or []:
            for index, panel in enumerate(module.get("panels") or []):
                role = panel.get("role") or "other"
                material = material_for(
                    tier, role, article_map, palette, material_cache
                )
                name = (
                    f"{tier}_{module.get('id')}_{index:02d}_"
                    f"{str(panel.get('name') or 'panel')[:30]}"
                )
                add_box(
                    collection, name, panel["bounds_mm"], material
                )
                total_panels += 1
                bounds = panel["bounds_mm"]
                for axis in range(3):
                    extents[axis] = max(
                        extents[axis], float(bounds["max"][axis]) / 1000.0
                    )

    center_x = extents[0] / 2.0
    center_y = extents[1] / 2.0
    center_z = extents[2] / 2.0
    camera_z = max(extents[2] + 5.0, extents[0] * 1.25 + 2.0)
    floor_material = bpy.data.materials.new("Контекст | пол")
    floor_material.use_nodes = True
    floor_material.diffuse_color = (0.22, 0.22, 0.24, 1.0)
    bpy.ops.mesh.primitive_plane_add(
        size=max(4.6, extents[0] + 1.4),
        location=(center_x, -0.01, center_z),
    )
    floor = bpy.context.active_object
    floor.name = "Context_Floor"
    floor.rotation_euler = (math.radians(90), 0, 0)
    floor.data.materials.append(floor_material)
    wall_material = bpy.data.materials.new("Контекст | стена")
    wall_material.use_nodes = True
    wall_material.diffuse_color = (0.72, 0.73, 0.76, 1.0)
    bpy.ops.mesh.primitive_plane_add(
        size=max(4.2, extents[0] + 1.0),
        location=(center_x, center_y, -0.02),
    )
    wall = bpy.context.active_object
    wall.name = "Context_Back_Wall"
    wall.data.materials.append(wall_material)
    bpy.ops.object.light_add(
        type="AREA",
        location=(center_x, center_y + 2.2, camera_z * 0.7),
    )
    light = bpy.context.active_object
    light.name = "Key_Light"
    light.data.energy = 800
    light.data.size = max(4.0, extents[0] + 1.0)
    light.rotation_euler = (
        math.radians(25), 0, math.radians(-25)
    )
    bpy.ops.object.camera_add(
        location=(center_x, center_y, camera_z)
    )
    camera = bpy.context.active_object
    camera.name = "Acceptance_Camera"
    camera.rotation_euler = (0.0, 0.0, 0.0)
    camera.data.lens = 50
    scene.camera = camera
    scene["total_panels_all_tiers"] = total_panels
    scene["tier_articles"] = json.dumps(
        {
            tier: {
                role: (info or {}).get("article")
                for role, info in (
                    (tiers.get(tier) or {}).get("articles") or {}
                ).items()
            }
            for tier in tiers
        },
        ensure_ascii=False,
    )

    for tier, collection in collections.items():
        collection.hide_render = tier != "base"
        collection.hide_viewport = tier != "base"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

    scene.render.engine = "BLENDER_WORKBENCH"
    try:
        scene.display.shading.light = "STUDIO"
        scene.display.shading.color_type = "MATERIAL"
        scene.display.shading.show_shadows = False
    except Exception:
        pass
    scene.render.resolution_x = 1400
    scene.render.resolution_y = 900
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    for tier, collection in collections.items():
        for other_tier, other in collections.items():
            other.hide_render = other_tier != tier
            other.hide_viewport = other_tier != tier
        preview = preview_dir / f"{data.get('project')}_{tier}.png"
        scene.render.filepath = str(preview)
        try:
            bpy.ops.render.render(write_still=True)
        except Exception as exc:
            print("RENDER_WARNING:", exc)
    for tier, collection in collections.items():
        collection.hide_render = tier != "base"
        collection.hide_viewport = tier != "base"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
