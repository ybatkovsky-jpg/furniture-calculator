"""Фотореалистичный рендер вариантной кухни в Blender Cycles.

Запуск:
    blender -b --python build_photoreal.py -- geometry.json out.png \
        --textures docs/bazis/textures [--blend scene.blend]

Геометрия берётся из проверенного JSON (реальные контуры, толщина,
ориентация), материалы — из выбранных артикулов. Текстуры процедурные
(docs/bazis/textures), поэтому это визуализация материалов, а не
поставщицкие фотообои.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_scene


def _load_image(name: str, textures: Path):
    path = textures / name
    if not path.exists():
        return None
    return bpy.data.images.load(str(path), check_existing=True)


def make_material(name: str, texture: str, textures: Path, *, roughness: float,
                  metallic: float = 0.0, scale: float = 0.002, bump: float = 0.12,
                  coat: float = 0.0):
    material = bpy.data.materials.get(name)
    if material is not None:
        return material
    material = bpy.data.materials.new(name=name)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    image = _load_image(texture, textures)
    if image is not None and bsdf is not None:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = image
        coord = nodes.new("ShaderNodeTexCoord")
        mapping = nodes.new("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (scale, scale, scale)
        links.new(coord.outputs["Object"], mapping.inputs["Vector"])
        links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        if bump > 0:
            bump_node = nodes.new("ShaderNodeBump")
            bump_node.inputs["Strength"].default_value = bump
            links.new(tex.outputs["Color"], bump_node.inputs["Height"])
            links.new(bump_node.outputs["Normal"], bsdf.inputs["Normal"])
    if bsdf is not None:
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Metallic"].default_value = metallic
        for key in ("Coat Weight", "Coat"):
            if key in bsdf.inputs:
                bsdf.inputs[key].default_value = coat
                break
    material.diffuse_color = (0.6, 0.6, 0.6, 1.0)
    return material


def _material_key(price_material: str, cad_material: str) -> str:
    text = f"{price_material} {cad_material}".casefold()
    if "томлесдрев" in text:
        return "ldsp_tomle_white"
    if "lamarty" in text or "ламарти" in text:
        return "ldsp_lamarty_oak"
    if "egger" in text and ("лдсп" in text or "ldsp" in text):
        return "ldsp_egger_grey"
    if "глянец" in text and "металлик" in text:
        return "facade_acrylic_gloss"
    if "акрилов" in text:
        return "facade_acrylic_matte"
    if "пвх" in text or "эфтри" in text:
        return "facade_pvc_white"
    if "столешниц" in text:
        return "countertop_graphite"
    if "хдф" in text or "лдвп" in text or "ldvp" in text:
        return "backing_dark"
    return "ldsp_lamarty_oak"


def _box_mesh(bounds: dict, parent=None):
    low = bounds["min"]
    high = bounds["max"]
    corners = [
        build_scene.bazis_to_blender_mm([x, y, z])
        for x in (low[0], high[0])
        for y in (low[1], high[1])
        for z in (low[2], high[2])
    ]
    # Порядок вершин: x,y,z биты.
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


def setup_room(payload: dict, textures: Path):
    # Кухня в метрах: x 0..1.95, фронт -Y, высота Z.
    height = 2.8
    floor_mat = make_material(
        "FloorWood", "floor_wood.png", textures,
        roughness=0.42, scale=0.18, bump=0.05,
    )
    wall_mat = make_material(
        "WallPlaster", "wall_plaster.png", textures,
        roughness=0.82, scale=0.15, bump=0.02,
    )
    tile_mat = make_material(
        "BacksplashTile", "backsplash_tile.png", textures,
        roughness=0.28, scale=0.45, bump=0.01,
    )
    _plane("RoomFloor", [
        (-0.8, -4.8, 0.0), (3.2, -4.8, 0.0),
        (3.2, 0.02, 0.0), (-0.8, 0.02, 0.0),
    ], floor_mat)
    _plane("RoomBackWall", [
        (-0.8, 0.02, 0.0), (3.2, 0.02, 0.0),
        (3.2, 0.02, height), (-0.8, 0.02, height),
    ], wall_mat)
    _plane("RoomLeftWall", [
        (-0.02, 0.02, 0.0), (-0.02, -4.8, 0.0),
        (-0.02, -4.8, height), (-0.02, 0.02, height),
    ], wall_mat)
    _plane("RoomRightWall", [
        (3.2, 0.02, 0.0), (3.2, -4.8, 0.0),
        (3.2, -4.8, height), (3.2, 0.02, height),
    ], wall_mat)
    _plane("Backsplash", [
        (0.0, 0.012, 0.858), (1.32, 0.012, 0.858),
        (1.32, 0.012, 1.50), (0.0, 0.012, 1.50),
    ], tile_mat)


def setup_lights(payload: dict):
    scene = bpy.context.scene
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    if background is not None:
        background.inputs["Color"].default_value = (0.12, 0.14, 0.17, 1.0)
        background.inputs["Strength"].default_value = 0.3
    # Потолочный мягкий свет.
    light_data = bpy.data.lights.new("CeilingLight", type="AREA")
    light_data.energy = 70.0
    light_data.shape = "RECTANGLE"
    light_data.size = 1.6
    light_data.size_y = 1.2
    light = bpy.data.objects.new("CeilingLight", light_data)
    bpy.context.collection.objects.link(light)
    light.location = (1.0, -1.0, 2.65)
    light.rotation_euler = (0.0, 0.0, 0.0)
    # Оконный свет спереди-справа.
    window_data = bpy.data.lights.new("WindowLight", type="AREA")
    window_data.energy = 160.0
    window_data.shape = "RECTANGLE"
    window_data.size = 2.4
    window_data.size_y = 1.6
    window_data.color = (0.86, 0.92, 1.0)
    window = bpy.data.objects.new("WindowLight", window_data)
    bpy.context.collection.objects.link(window)
    window.location = (2.8, -3.8, 1.9)
    direction = (0.9, -0.2, 1.2)
    from mathutils import Vector
    window.rotation_euler = (
        Vector(direction) - window.location
    ).to_track_quat("-Z", "Y").to_euler()


def setup_camera():
    from mathutils import Vector

    scene = bpy.context.scene
    camera_data = bpy.data.cameras.new("PhotorealCamera")
    camera_data.lens = 30
    camera_data.sensor_width = 36
    camera = bpy.data.objects.new("PhotorealCamera", camera_data)
    bpy.context.collection.objects.link(camera)
    camera.location = (2.35, -4.0, 1.68)
    target = Vector((0.95, -0.25, 1.26))
    camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    return camera


def setup_cycles(width: int, height: int, samples: int):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = -1.5
    scene.render.image_settings.file_format = "PNG"


def main():
    argv = sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("geometry", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--textures", type=Path, default=Path("docs/bazis/textures"))
    parser.add_argument("--blend", type=Path, default=None)
    parser.add_argument("--samples", type=int, default=64)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=800)
    parsed = parser.parse_args(args)
    payload = __import__("json").loads(parsed.geometry.read_text(encoding="utf-8"))
    build_scene.build(payload)
    # Удаляем техническую камеру/свет, оставшиеся от build_scene.
    for obj in list(bpy.data.objects):
        if obj.type in {"CAMERA", "LIGHT"}:
            bpy.data.objects.remove(obj, do_unlink=True)
    root = bpy.data.objects.get("BAZIS_ORDER")
    textures = parsed.textures.resolve()
    materials = {
        "ldsp_tomle_white": make_material(
            "LDSP_Tomlesdrev_white", "ldsp_tomle_white.png", textures,
            roughness=0.55, scale=0.002, bump=0.06),
        "ldsp_lamarty_oak": make_material(
            "LDSP_Lamarty_oak", "ldsp_lamarty_oak.png", textures,
            roughness=0.52, scale=0.002, bump=0.08),
        "ldsp_egger_grey": make_material(
            "LDSP_Egger_grey", "ldsp_egger_grey.png", textures,
            roughness=0.55, scale=0.002, bump=0.08),
        "facade_pvc_white": make_material(
            "Facade_PVC_white", "facade_pvc_white.png", textures,
            roughness=0.42, scale=0.0012, bump=0.03),
        "facade_acrylic_matte": make_material(
            "Facade_Acrylic_matte", "facade_acrylic_matte.png", textures,
            roughness=0.32, scale=0.0012, bump=0.01),
        "facade_acrylic_gloss": make_material(
            "Facade_Acrylic_gloss_metallic", "facade_acrylic_gloss.png", textures,
            roughness=0.08, metallic=0.35, scale=0.0012, bump=0.005, coat=0.35),
        "countertop_graphite": make_material(
            "Countertop_graphite", "countertop_graphite.png", textures,
            roughness=0.22, scale=0.004, bump=0.03),
        "metal": make_material(
            "BrushedMetal", "metal_brushed.png", textures,
            roughness=0.24, metallic=1.0, scale=0.004, bump=0.02),
        "backing_dark": make_material(
            "BackingDark", "ldsp_egger_grey.png", textures,
            roughness=0.7, scale=0.003, bump=0.05),
    }
    # Материалы панелей.
    for obj in bpy.data.objects:
        if obj.type != "MESH" or "bazis_path" not in obj:
            continue
        key = _material_key(
            str(obj.get("price_material") or ""),
            str(obj.get("cad_material") or ""),
        )
        obj.data.materials.clear()
        obj.data.materials.append(materials[key])
    # Фурнитура: ручки/петли из проверенных bounds.
    for proxy in payload.get("hardware_proxies", []):
        obj = _box_mesh(proxy["bounds_mm"], parent=root)
        obj.name = str(proxy.get("id") or "hardware")
        obj.data.materials.append(materials["metal"])
    setup_room(payload, textures)
    setup_lights(payload)
    setup_camera()
    setup_cycles(parsed.width, parsed.height, parsed.samples)
    parsed.output.parent.mkdir(parents=True, exist_ok=True)
    bpy.context.scene.render.filepath = str(parsed.output.resolve())
    if parsed.blend is not None:
        parsed.blend.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(parsed.blend.resolve()))
    bpy.ops.render.render(write_still=True)
    print(f"BAZIS_PHOTOREAL_RENDERED {parsed.output}")


if __name__ == "__main__":
    main()
