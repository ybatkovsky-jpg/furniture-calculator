"""Фотореалистичный рендер REAL-KITCHEN-02 (Blender Cycles).

Запуск:
    blender -b --python build_real_kitchen.py -- geometry.json out.png \
        --textures docs/bazis/textures --view main

Геометрия — реконструкция из PRO100/визуализации; техника, столешница и
фартук помечены `decorative_context` и не входят в смету мебели. В кадр
добавляется явная подпись-рамка.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_scene  # noqa: E402

CONTEXT_NOTE = "Контекст: техника, столешница, фартук — не в смете мебели"


def _load_image(name: str, textures: Path):
    path = textures / name
    if not path.exists():
        return None
    return bpy.data.images.load(str(path), check_existing=True)


def _material(
    name: str, texture: str | None, textures: Path, *, roughness: float,
    metallic: float = 0.0, coat: float = 0.0, transmission: float = 0.0,
    ior: float = 1.45, scale: float = 0.0016, bump: float = 0.04,
    base: tuple[float, float, float] | None = None,
    use_uv: bool = False,
):
    material = bpy.data.materials.get(name)
    if material is not None:
        return material
    material = bpy.data.materials.new(name=name)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    image = _load_image(texture, textures) if texture else None
    if image is not None and bsdf is not None:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = image
        coord = nodes.new("ShaderNodeTexCoord")
        mapping = nodes.new("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (scale, scale, scale)
        links.new(
            coord.outputs["UV" if use_uv else "Object"],
            mapping.inputs["Vector"],
        )
        links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        if bump > 0:
            bump_node = nodes.new("ShaderNodeBump")
            bump_node.inputs["Strength"].default_value = bump
            links.new(tex.outputs["Color"], bump_node.inputs["Height"])
            links.new(bump_node.outputs["Normal"], bsdf.inputs["Normal"])
    if bsdf is not None:
        if base is not None:
            bsdf.inputs["Base Color"].default_value = (*base, 1.0)
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Metallic"].default_value = metallic
        for key in ("Coat Weight", "Coat"):
            if key in bsdf.inputs:
                bsdf.inputs[key].default_value = coat
                break
        for key in ("Transmission Weight", "Transmission"):
            if key in bsdf.inputs:
                bsdf.inputs[key].default_value = transmission
                break
        if "IOR" in bsdf.inputs:
            bsdf.inputs["IOR"].default_value = ior
    material.diffuse_color = (0.7, 0.65, 0.55, 1.0)
    return material


def _materials(textures: Path) -> dict[str, object]:
    return {
        "body": _material(
            "LAMARTY_white_16", "ldsp_lamarty_white.png", textures,
            roughness=0.44, scale=0.95, bump=0.025, use_uv=True,
        ),
        "facade": _material(
            "EVOGLOSS_P101_Bianco", "facade_evogloss_bianco.png", textures,
            roughness=0.075, coat=0.38, scale=0.85, bump=0.004,
            use_uv=True,
        ),
        "hdf": _material(
            "HDF_back", None, textures,
            roughness=0.68, bump=0.0, base=(0.82, 0.80, 0.75),
        ),
        "metal": _material(
            "Brushed_metal", "metal_brushed.png", textures,
            roughness=0.22, metallic=1.0, scale=2.4, bump=0.015,
            use_uv=True,
        ),
        "countertop": _material(
            "Grandex_D315", "countertop_grandex_d315.png", textures,
            roughness=0.18, coat=0.18, scale=1.1, bump=0.004,
            use_uv=True,
        ),
        "stainless": _material(
            "Stainless_steel", "metal_brushed.png", textures,
            roughness=0.26, metallic=1.0, scale=2.0, bump=0.02,
            use_uv=True,
        ),
        "black_glass": _material(
            "Black_glass", "appliance_black_glass.png", textures,
            roughness=0.045, coat=0.55, scale=1.0, bump=0.0,
            base=(0.008, 0.009, 0.011), use_uv=True,
        ),
        "backsplash": _material(
            "Teal_tile_4000K", "backsplash_teal.png", textures,
            roughness=0.16, coat=0.25, scale=1.67, bump=0.006,
            use_uv=True,
        ),
        "glass": _material(
            "Display_glass_5mm", None, textures,
            roughness=0.015, transmission=0.97, ior=1.46, coat=0.2,
            base=(0.93, 0.97, 0.97),
        ),
        "floor": _material(
            "Floor_wood", "floor_wood.png", textures,
            roughness=0.36, scale=0.70, bump=0.035,
        ),
        "wall": _material(
            "Wall_plaster", "wall_plaster.png", textures,
            roughness=0.84, scale=0.15, bump=0.012,
        ),
    }


def _panel_material(panel: dict) -> str:
    material = panel.get("material") or {}
    name = str(material.get("price_material") or "").casefold()
    cad = str(material.get("cad_material") or "").casefold()
    decor = str(material.get("decor_code") or "").casefold()
    article = str(material.get("article") or "")
    if panel.get("decorative_context"):
        if "stainless" in name or "холодильник" in name:
            return "stainless"
        if "black glass" in name or "духов" in name:
            return "black_glass"
        if "grandex" in name or "столешниц" in name:
            return "countertop"
        if "tile" in name or "фартук" in name:
            return "backsplash"
        return "metal"
    if "стекло" in name or "стекло" in cad:
        return "glass"
    if "алюмин" in name or "aluminum" in decor:
        return "stainless"
    if article == "CAT-00302" or "lamarty" in name:
        return "body"
    if "p101" in decor or "evogloss" in name:
        return "facade"
    if "хдф" in name or "hdf" in name:
        return "hdf"
    if "столешниц" in name:
        return "countertop"
    return "body"


def _box_mesh(bounds: dict, parent=None):
    low, high = bounds["min"], bounds["max"]
    corners = [
        build_scene.bazis_to_blender_mm([x, y, z])
        for x in (low[0], high[0])
        for y in (low[1], high[1])
        for z in (low[2], high[2])
    ]
    faces = [
        [0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1],
        [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3],
    ]
    mesh = bpy.data.meshes.new("proxy")
    mesh.from_pydata(corners, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(f"proxy-{id(corners)}", mesh)
    bpy.context.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def _plane(name: str, vertices, material):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], [[0, 1, 2, 3]])
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(material)
    return obj


def _room(materials: dict):
    floor, wall = materials["floor"], materials["wall"]
    # Комната в метрах; кухня стоит у стены y=0, фронт — в −Y.
    _plane("Floor", [
        (-1.2, -5.9, 0.0), (4.5, -5.9, 0.0),
        (4.5, 0.04, 0.0), (-1.2, 0.04, 0.0),
    ], floor)
    _plane("BackWall", [
        (-1.2, 0.04, 0.0), (4.5, 0.04, 0.0),
        (4.5, 0.04, 2.8), (-1.2, 0.04, 2.8),
    ], wall)
    _plane("LeftWall", [
        (-0.04, 0.04, 0.0), (-0.04, -5.9, 0.0),
        (-0.04, -5.9, 2.8), (-0.04, 0.04, 2.8),
    ], wall)
    _plane("RightWall", [
        (4.42, 0.04, 0.0), (4.42, -5.9, 0.0),
        (4.42, -5.9, 2.8), (4.42, 0.04, 2.8),
    ], wall)
    _plane("Ceiling", [
        (-1.2, -5.9, 2.8), (4.5, -5.9, 2.8),
        (4.5, 0.04, 2.8), (-1.2, 0.04, 2.8),
    ], wall)


def _lights(scene):
    for obj in list(bpy.data.objects):
        if obj.type == "LIGHT":
            bpy.data.objects.remove(obj, do_unlink=True)
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    if background is not None:
        background.inputs["Color"].default_value = (0.34, 0.38, 0.44, 1.0)
        background.inputs["Strength"].default_value = 0.45

    def area(name: str, location, target, energy: float, size: float,
             size_y: float, color=(1.0, 1.0, 1.0), glossy: bool = True):
        from mathutils import Vector
        data = bpy.data.lights.new(name, type="AREA")
        data.energy = energy
        data.shape = "RECTANGLE"
        data.size = size
        data.size_y = size_y
        data.color = color
        obj = bpy.data.objects.new(name, data)
        bpy.context.collection.objects.link(obj)
        obj.location = location
        obj.visible_camera = False
        obj.visible_glossy = glossy
        obj.rotation_euler = (
            Vector(target) - Vector(location)
        ).to_track_quat("-Z", "Y").to_euler()
        return obj

    area(
        "WindowKey", (-2.8, -2.4, 2.25), (1.6, -0.3, 1.2),
        430.0, 2.2, 2.0, (0.86, 0.92, 1.0), glossy=False,
    )
    area(
        "CeilingSoftbox", (1.9, -1.1, 2.72), (1.9, -0.25, 1.0),
        70.0, 2.6, 1.6, (1.0, 0.96, 0.88), glossy=False,
    )
    area(
        "FrontFill", (4.0, -4.2, 1.8), (1.8, -0.25, 1.15),
        90.0, 2.0, 1.4, (1.0, 0.97, 0.92), glossy=False,
    )
    # LED 4000K под верхними шкафами — есть в исходном КП.
    area(
        "UnderCabinetLED", (2.25, -0.29, 1.49), (2.25, -0.29, 0.0),
        35.0, 2.9, 0.035, (1.0, 0.86, 0.68),
    )


def _camera(scene, view: str):
    from mathutils import Vector
    specs = {
        "main": {
            "location": (3.30, -5.10, 1.60),
            "target": (1.90, -0.24, 1.17),
            "lens": 41,
        },
        "detail": {
            "location": (0.90, -5.30, 1.55),
            "target": (2.10, -0.25, 1.15),
            "lens": 37,
        },
        "left": {
            "location": (0.90, -5.30, 1.55),
            "target": (2.10, -0.25, 1.15),
            "lens": 37,
        },
    }
    spec = specs.get(view, specs["main"])
    data = bpy.data.cameras.new("RealKitchenCamera")
    data.lens = spec["lens"]
    data.sensor_width = 36
    camera = bpy.data.objects.new("RealKitchenCamera", data)
    bpy.context.collection.objects.link(camera)
    camera.location = spec["location"]
    camera.rotation_euler = (
        Vector(spec["target"]) - camera.location
    ).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    return camera


def _render_settings(scene, width: int, height: int, samples: int):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 8
    scene.cycles.transmission_bounces = 6
    scene.cycles.glossy_bounces = 4
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = -0.9
    scene.render.image_settings.file_format = "PNG"
    # Явная подпись о декоративном контексте в самом кадре.
    scene.render.use_stamp = True
    scene.render.use_stamp_note = True
    scene.render.stamp_note_text = CONTEXT_NOTE
    for key in (
        "use_stamp_date", "use_stamp_time", "use_stamp_render_time",
        "use_stamp_frame", "use_stamp_frame_range", "use_stamp_memory",
        "use_stamp_hostname", "use_stamp_camera", "use_stamp_lens",
        "use_stamp_scene", "use_stamp_marker", "use_stamp_filename",
        "use_stamp_sequencer_strip",
    ):
        if hasattr(scene.render, key):
            setattr(scene.render, key, False)
    scene.render.stamp_font_size = 16
    scene.render.stamp_background = (0.02, 0.02, 0.02, 0.55)
    scene.render.stamp_foreground = (0.95, 0.95, 0.95, 1.0)


def _beautify(panel: dict, obj, material):
    obj.data.materials.clear()
    obj.data.materials.append(material)
    bevel = obj.modifiers.new("EdgeBevel", "BEVEL")
    bevel.width = 1.2
    bevel.segments = 2
    bevel.limit_method = "ANGLE"
    bevel.angle_limit = 0.65
    obj["bazis_path"] = str(panel.get("path") or "")
    obj["article"] = str((panel.get("material") or {}).get("article") or "")
    obj["decor_code"] = str(
        (panel.get("material") or {}).get("decor_code") or ""
    )
    obj["decorative_context"] = bool(panel.get("decorative_context"))


def _assign_panel_uv(panel: dict, obj) -> None:
    contour = panel.get("contour") or []
    if not contour:
        return
    mesh = obj.data
    uv_layer = mesh.uv_layers.active or mesh.uv_layers.new(name="UVMap")
    count = len(contour)
    for polygon in mesh.polygons:
        for loop_index in polygon.loop_indices:
            vertex_index = mesh.loops[loop_index].vertex_index
            point = contour[vertex_index % count]
            uv_layer.data[loop_index].uv = (
                float(point[0]) / 1000.0,
                float(point[1]) / 1000.0,
            )


def main():
    argv = sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("geometry", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--textures", type=Path,
        default=Path("docs/bazis/textures"),
    )
    parser.add_argument("--blend", type=Path, default=None)
    parser.add_argument("--samples", type=int, default=48)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument("--view", default="main")
    parsed = parser.parse_args(args)
    payload = json.loads(parsed.geometry.read_text(encoding="utf-8"))
    materials = _materials(parsed.textures.resolve())
    build_scene.build(payload)
    for obj in list(bpy.data.objects):
        if obj.type in {"CAMERA", "LIGHT"}:
            bpy.data.objects.remove(obj, do_unlink=True)
    root = bpy.data.objects.get("BAZIS_ORDER")
    objects = {str(obj.get("id")): obj for obj in payload.get("panels", [])}
    for panel_id, panel in objects.items():
        obj = bpy.data.objects.get(panel_id)
        if obj is None:
            continue
        _beautify(panel, obj, materials[_panel_material(panel)])
        _assign_panel_uv(panel, obj)
    for proxy in payload.get("hardware_proxies", []):
        obj = _box_mesh(proxy["bounds_mm"], parent=root)
        obj.name = str(proxy.get("id") or "hardware")
        obj.data.materials.append(materials["metal"])
        obj["bazis_path"] = str(proxy.get("path") or "")
        obj["decorative_context"] = False
    _room(materials)
    scene = bpy.context.scene
    _lights(scene)
    _camera(scene, parsed.view)
    _render_settings(scene, parsed.width, parsed.height, parsed.samples)
    parsed.output.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(parsed.output.resolve())
    if parsed.blend is not None:
        parsed.blend.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(parsed.blend.resolve()))
    bpy.ops.render.render(write_still=True)
    print(f"REAL_KITCHEN_RENDERED {parsed.output}")


if __name__ == "__main__":
    main()
