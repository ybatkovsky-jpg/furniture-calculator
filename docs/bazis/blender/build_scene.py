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
    material.diffuse_color = (*color, 1.0)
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


def validate_scene(payload: dict, tolerance_mm: float = 0.6) -> list[str]:
    """Сверить мировые габариты объектов Blender с JSON (после X,-Z,Y)."""
    import mathutils

    bpy.context.view_layer.update()
    errors: list[str] = []
    for panel in payload.get("panels", []):
        obj = bpy.data.objects.get(str(panel.get("id")))
        if obj is None:
            errors.append(f"{panel.get('id')}: объект не создан")
            continue
        bounds = panel.get("bounds_mm") or {}
        if not bounds.get("min") or not bounds.get("max"):
            errors.append(f"{panel.get('id')}: нет габарита в JSON")
            continue
        expected_min = bazis_to_blender_mm([
            bounds["min"][0], bounds["min"][1], bounds["max"][2]
        ])
        expected_max = bazis_to_blender_mm([
            bounds["max"][0], bounds["max"][1], bounds["min"][2]
        ])
        points = [
            obj.matrix_world @ mathutils.Vector(corner)
            for corner in obj.bound_box
        ]
        actual_min = [min(point[i] for point in points) * 1000.0 for i in range(3)]
        actual_max = [max(point[i] for point in points) * 1000.0 for i in range(3)]
        for index in range(3):
            if abs(actual_min[index] - expected_min[index]) > tolerance_mm:
                errors.append(
                    f"{panel.get('id')}: Blender min[{index}] "
                    f"{actual_min[index]:.2f} != {expected_min[index]:.2f}"
                )
            if abs(actual_max[index] - expected_max[index]) > tolerance_mm:
                errors.append(
                    f"{panel.get('id')}: Blender max[{index}] "
                    f"{actual_max[index]:.2f} != {expected_max[index]:.2f}"
                )
    return errors


def _scene_extents(payload: dict):
    import mathutils

    corners = [
        mathutils.Vector(bazis_to_blender_mm(panel["bounds_mm"][key]))
        for panel in payload.get("panels", []) if panel.get("bounds_mm")
        for key in ("min", "max")
    ]
    if not corners:
        return None
    low = [min(c[i] for c in corners) for i in range(3)]
    high = [max(c[i] for c in corners) for i in range(3)]
    center = (mathutils.Vector(low) + mathutils.Vector(high)) / 2 * 0.001
    size = [(high[i] - low[i]) * 0.001 for i in range(3)]
    return mathutils.Vector(low) * 0.001, mathutils.Vector(high) * 0.001, center, size


def _look_at(camera, target) -> None:
    direction = target - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _add_camera(name: str, location, target, ortho_scale: float | None):
    import mathutils

    data = bpy.data.cameras.new(name)
    camera = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(camera)
    camera.location = location
    _look_at(camera, target)
    if ortho_scale is not None:
        data.type = "ORTHO"
        data.ortho_scale = ortho_scale
    else:
        data.lens = 50
    return camera


def setup_technical_render(payload: dict):
    """Три ортографических/аксонометрических ракурса для проверки компоновки."""
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    shading = scene.display.shading
    shading.light = "STUDIO"
    shading.color_type = "MATERIAL"
    shading.show_shadows = True
    shading.show_cavity = True
    shading.cavity_type = "BOTH"
    shading.show_object_outline = True
    shading.background_type = "VIEWPORT"
    shading.background_color = (0.04, 0.045, 0.05)
    scene.render.film_transparent = False
    scene.render.resolution_x = 1600
    scene.render.resolution_y = 1000
    scene.render.resolution_percentage = 100

    extents = _scene_extents(payload)
    if extents is None:
        return {}
    low, high, center, size = extents
    max_size = max(size)
    distance = max(max_size * 3.0, 2.0)
    aspect = scene.render.resolution_x / scene.render.resolution_y
    width, depth, height = size[0], size[1], size[2]
    front_scale = max(width, height * aspect) * 1.12
    side_scale = max(depth, height * aspect) * 1.12
    iso_scale = max(max_size * 2.05, 1.0)
    cams = {
        "front": _add_camera(
            "BAZIS_Camera_Front",
            (center.x, center.y - distance, center.z),
            center, front_scale,
        ),
        "top": _add_camera(
            "BAZIS_Camera_Top",
            (center.x, center.y, center.z + distance),
            center, max(width, depth * aspect) * 1.12,
        ),
        "iso": _add_camera(
            "BAZIS_Camera_Iso",
            (center.x + max_size * 1.6, center.y - max_size * 2.4,
             center.z + max_size * 1.25),
            center, iso_scale,
        ),
    }
    return cams


def render_views(payload: dict, out_dir: Path) -> None:
    cams = setup_technical_render(payload)
    if not cams:
        return
    scene = bpy.context.scene
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, camera in cams.items():
        scene.camera = camera
        scene.render.filepath = str(out_dir / f"kitchen_{name}.png")
        bpy.ops.render.render(write_still=True)


def main() -> None:
    argv = sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    if len(args) < 2:
        raise SystemExit("usage: blender -b --python build_scene.py -- geometry.json scene.blend [preview.png]")
    geometry_path = Path(args[0]).resolve()
    blend_path = Path(args[1]).resolve()
    payload = json.loads(geometry_path.read_text(encoding="utf-8"))
    build(payload)
    errors = validate_scene(payload)
    print(f"BAZIS_BLENDER_VALIDATE errors={len(errors)}")
    for error in errors[:20]:
        print("  " + error)
    if errors:
        raise SystemExit("Blender scene bounds differ from BAZIS geometry")
    blend_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    if "--views" in args:
        index = args.index("--views")
        if index + 1 >= len(args):
            raise SystemExit("--views требует каталог")
        render_views(payload, Path(args[index + 1]).resolve())
    if len(args) >= 3 and not args[2].startswith("--"):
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
