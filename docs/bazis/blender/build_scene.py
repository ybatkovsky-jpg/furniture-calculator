"""Построить сетки панелей в Blender из JSON экспорта БАЗИС.

Запуск:
    blender -b --python build_scene.py -- geometry.json scene.blend [preview.png]

JSON содержит реальный контур каждой панели, толщину, мировые координаты,
ориентацию (локальные оси в глобальной СК) и материалы. Скрипт не
дорисовывает габаритные коробки: панель без контура или ориентации в JSON
отсутствует, а в summary указано, сколько пропущено.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy


def _material(name: str, color: list[float]):
    material = bpy.data.materials.get(name)
    if material is not None:
        return material
    material = bpy.data.materials.new(name=name)
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    if shader is not None:
        shader.inputs["Base Color"].default_value = (*color, 1.0)
        shader.inputs["Roughness"].default_value = 0.55
    return material


def bazis_to_blender_mm(point):
    """Right-handed conversion: BAZIS Y-up, +Z front -> Blender Z-up, -Y front."""
    x, y, z = point
    return (x, -z, y)


def build(payload: dict) -> None:
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    root = bpy.data.objects.new("BAZIS_ORDER", None)
    bpy.context.collection.objects.link(root)
    root.scale = (0.001, 0.001, 0.001)  # JSON в миллиметрах
    root["coordinate_mapping"] = "X,-Z,Y"

    built = 0
    for panel in payload.get("panels", []):
        mesh = panel.get("mesh") or {}
        vertices = mesh.get("vertices") or []
        faces = mesh.get("faces") or []
        if not vertices or not faces:
            continue
        name = str(panel.get("id") or f"panel-{built}")
        geometry = bpy.data.meshes.new(name)
        geometry.from_pydata([bazis_to_blender_mm(vertex) for vertex in vertices], [], [tuple(face) for face in faces])
        geometry.update()
        obj = bpy.data.objects.new(name, geometry)
        bpy.context.collection.objects.link(obj)
        obj.parent = root

        material_info = panel.get("material") or {}
        label = str(
            material_info.get("price_material")
            or material_info.get("cad_material")
            or "unknown"
        )
        obj.data.materials.append(
            _material(label, panel.get("color_rgb") or [0.6, 0.6, 0.6])
        )
        obj["bazis_path"] = str(panel.get("path") or "")
        obj["cad_material"] = str(material_info.get("cad_material") or "")
        obj["price_material"] = str(material_info.get("price_material") or "")
        obj["article"] = str(material_info.get("article") or "")
        obj["contour_source"] = str(panel.get("contour_source") or "")
        obj["orientation_source"] = str(
            (panel.get("transform") or {}).get("orientation_source") or ""
        )
        built += 1

    # Простая камера и свет, чтобы файл можно было открыть и сразу увидеть
    # сборку; геометрия при этом не меняется.
    if built:
        import mathutils

        corners = [
            mathutils.Vector(bazis_to_blender_mm(panel["bounds_mm"][key]))
            for panel in payload.get("panels", []) if panel.get("bounds_mm")
            for key in ("min", "max")
        ]
        if corners:
            low = [min(c[i] for c in corners) for i in range(3)]
            high = [max(c[i] for c in corners) for i in range(3)]
            center = (mathutils.Vector(low) + mathutils.Vector(high)) / 2 * 0.001
            size = max(high[i] - low[i] for i in range(3)) * 0.001
            camera_data = bpy.data.cameras.new("BAZIS_Camera")
            camera = bpy.data.objects.new("BAZIS_Camera", camera_data)
            bpy.context.collection.objects.link(camera)
            camera.location = (center.x + size * 1.4, center.y - size * 2.0, center.z + size * 1.1)
            direction = center - camera.location
            camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
            scene.camera = camera
            light_data = bpy.data.lights.new("BAZIS_Sun", type="SUN")
            light_data.energy = 3.0
            light = bpy.data.objects.new("BAZIS_Sun", light_data)
            bpy.context.collection.objects.link(light)
            light.location = (center.x + size, center.y - size, center.z + size * 2)
            light.rotation_euler = (0.6, 0.2, 0.5)

    print(
        f"BAZIS_BLENDER_BUILT panels={built} "
        f"skipped={len(payload.get('skipped') or [])} "
        f"factory_systems={len(payload.get('factory_systems') or [])}"
    )


def main() -> None:
    argv = sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    if len(args) < 2:
        raise SystemExit("usage: blender -b --python build_scene.py -- geometry.json scene.blend [preview.png]")
    geometry_path = Path(args[0]).resolve()
    blend_path = Path(args[1]).resolve()
    payload = json.loads(geometry_path.read_text(encoding="utf-8"))
    build(payload)
    blend_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    if len(args) >= 3:
        scene = bpy.context.scene
        scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in {
            item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
        } else "BLENDER_EEVEE"
        scene.render.resolution_x = 1280
        scene.render.resolution_y = 720
        scene.render.filepath = str(Path(args[2]).resolve())
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
