"""Фотореалистичная сцена заказа из фактических панелей B3D.

Blender 4.5, Eevee Next, PBR-материалы, два ракурса. Геометрия — панели
из B3D-дерева, материалы — роли и артикулы конкретной комплектации.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
HDRI_PATH = ROOT / "docs/bazis/hdri/studio_small_03_1k.hdr"
TEXTURE_DIR = ROOT / "docs/bazis/textures"


COLORS = {
    "ldsp": (0.78, 0.73, 0.63, 1.0),
    "facades_18": (0.92, 0.90, 0.85, 1.0),
    "facades_16": (0.90, 0.88, 0.83, 1.0),
    "hdf": (0.45, 0.36, 0.26, 1.0),
    "glass": (0.62, 0.82, 0.90, 1.0),
    "profile": (0.32, 0.33, 0.35, 1.0),
    "other": (0.65, 0.63, 0.58, 1.0),
}
TIER_COLORS = {
    "base": {
        "ldsp": (0.80, 0.76, 0.66, 1.0),
        "facades_18": (0.92, 0.88, 0.80, 1.0),
        "facades_16": (0.90, 0.86, 0.78, 1.0),
        "hdf": (0.42, 0.32, 0.22, 1.0),
    },
    "standard": {
        "ldsp": (0.30, 0.29, 0.27, 1.0),
        "facades_18": (0.41, 0.42, 0.44, 1.0),
        "facades_16": (0.39, 0.40, 0.42, 1.0),
        "hdf": (0.35, 0.27, 0.20, 1.0),
    },
    "comfort": {
        "ldsp": (0.20, 0.15, 0.11, 1.0),
        "facades_18": (0.93, 0.93, 0.94, 1.0),
        "facades_16": (0.92, 0.92, 0.93, 1.0),
        "hdf": (0.28, 0.21, 0.15, 1.0),
    },
}


def _color_from_text(
    role: str, text: str, tier: str
) -> tuple[float, float, float, float]:
    value = text.casefold()
    if any(token in value for token in ("бел", "white", "bianco")):
        return (0.94, 0.93, 0.90, 1.0)
    if any(token in value for token in ("сер", "grey", "gray", "graphite", "графит")):
        return (0.43, 0.44, 0.46, 1.0)
    if any(token in value for token in ("черн", "black", "антрацит")):
        return (0.07, 0.07, 0.08, 1.0)
    if any(token in value for token in ("дуб", "oak", "орех", "венге", "wood", "дерев")):
        return (0.47, 0.33, 0.20, 1.0)
    if any(token in value for token in ("син", "blue", "голуб")):
        return (0.24, 0.39, 0.52, 1.0)
    if any(token in value for token in ("зел", "green")):
        return (0.26, 0.38, 0.27, 1.0)
    return TIER_COLORS.get(tier, {}).get(
        role, COLORS.get(role, COLORS["other"])
    )


def _material_for(
    tier: str,
    role: str,
    article_map: dict,
    panel_material: str,
    cache: dict,
):
    info = article_map.get(role) or {}
    article = info.get("article") or "—"
    price_name = info.get("price_name") or "цена не подтверждена"
    key = (tier, role, article, price_name, panel_material)
    if key in cache:
        return cache[key]
    mat = bpy.data.materials.new(
        name=f"{tier} | {article} | {price_name} | {panel_material[:35]}"
    )
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    output = nodes.get("Material Output")
    color = _color_from_text(
        role, f"{price_name} {panel_material}", tier
    )
    if role == "glass":
        color = COLORS["glass"]
    if role == "profile":
        color = COLORS["profile"]
    mat.diffuse_color = color
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = (
        0.06 if role == "glass" else 0.28 if role == "profile" else 0.48
    )
    bsdf.inputs["Metallic"].default_value = (
        0.95 if role == "profile" else 0.0
    )
    if role == "glass":
        for name in ("Transmission Weight", "Transmission"):
            if name in bsdf.inputs:
                bsdf.inputs[name].default_value = 0.92
                break
        if "IOR" in bsdf.inputs:
            bsdf.inputs["IOR"].default_value = 1.46
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = "DITHERED"
        elif hasattr(mat, "blend_method"):
            mat.blend_method = "BLEND"
        mat.use_transparency_overlap = False
    elif role in {"ldsp", "facades_18", "facades_16", "hdf"}:
        # Процедурный PBR-декор: мягкая неоднородность и микрорельеф.
        tex = nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = 7.0
        tex.inputs["Detail"].default_value = 5.0
        tex.inputs["Roughness"].default_value = 0.65
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (
            color[0] * 0.82, color[1] * 0.82, color[2] * 0.82, 1.0,
        )
        ramp.color_ramp.elements[1].color = (
            min(1.0, color[0] * 1.08),
            min(1.0, color[1] * 1.08),
            min(1.0, color[2] * 1.08),
            1.0,
        )
        links.new(tex.outputs["Fac"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.08
        bump.inputs["Distance"].default_value = 0.0015
        links.new(tex.outputs["Fac"], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
        bsdf.inputs["Roughness"].default_value = 0.52
    texture = _manufacturer_texture(tier, role, price_name)
    if texture and texture.is_file():
        _apply_image_texture(mat, texture, role)
    cache[key] = mat
    return mat


def _manufacturer_texture(
    tier: str, role: str, price_name: str
) -> Path | None:
    value = str(price_name or "").casefold()
    if role == "ldsp":
        if "egger" in value:
            name = "ldsp_egger_grey.png"
        elif "lamarty" in value:
            name = (
                "ldsp_lamarty_oak.png"
                if tier == "standard" else "ldsp_lamarty_white.png"
            )
        else:
            name = "ldsp_tomle_white.png"
    elif role in {"facades_18", "facades_16"}:
        name = {
            "base": "facade_evogloss_bianco.png",
            "standard": "facade_acrylic_matte.png",
            "comfort": "facade_acrylic_gloss.png",
        }.get(tier, "facade_acrylic_matte.png")
    elif role == "hdf":
        name = "ldsp_tomle_white.png"
    elif role == "profile":
        name = "metal_brushed.png"
    else:
        return None
    path = TEXTURE_DIR / name
    return path if path.is_file() else None


def _apply_image_texture(mat, texture_path: Path, role: str) -> None:
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    if not bsdf:
        return
    for node in list(nodes):
        if node.bl_idname == "ShaderNodeTexImage":
            nodes.remove(node)
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    scale = 3.0 if role in {"ldsp", "hdf"} else 1.5
    mapping.inputs["Scale"].default_value = (scale, scale, scale)
    image = nodes.new("ShaderNodeTexImage")
    image.image = bpy.data.images.load(
        str(texture_path), check_existing=True
    )
    image.projection = "BOX"
    image.projection_blend = 0.25
    links.new(coord.outputs["Generated"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], image.inputs["Vector"])
    links.new(image.outputs["Color"], bsdf.inputs["Base Color"])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.05
    bump.inputs["Distance"].default_value = 0.001
    links.new(image.outputs["Color"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def _add_panel(collection, name, bounds, material, panel_material: str):
    x0, y0, z0 = (float(v) / 1000.0 for v in bounds["min"])
    x1, y1, z1 = (float(v) / 1000.0 for v in bounds["max"])
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    z0, z1 = sorted((z0, z1))
    vertices = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    ]
    faces = [
        (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
        (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
    ]
    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.data.materials.append(material)
    obj["panel_material"] = panel_material
    bevel = obj.modifiers.new("Кромка 1.5 мм", "BEVEL")
    bevel.width = 0.0015
    bevel.segments = 2
    bevel.limit_method = "ANGLE"
    bevel.angle_limit = math.radians(35)
    return obj


def _look_at(camera, target):
    direction = Vector(target) - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _simple_material(name, color, roughness=0.5, metallic=0.0, texture=False):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    mat.diffuse_color = color
    if texture:
        tex = nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = 2.5
        tex.inputs["Detail"].default_value = 4.0
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.12
        bump.inputs["Distance"].default_value = 0.005
        links.new(tex.outputs["Fac"], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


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

    tiers = data.get("tiers") or {}
    collections = {}
    cache = {}
    extents = [0.0, 0.0, 0.0]
    total_panels = 0
    for tier in ("base", "standard", "comfort"):
        collection = bpy.data.collections.new(f"tier_{tier}")
        scene.collection.children.link(collection)
        collections[tier] = collection
        article_map = (tiers.get(tier) or {}).get("articles") or {}
        handle_material = _simple_material(
            f"{tier} | Ручка торцевая | CAT-00493",
            (0.12, 0.12, 0.13, 1.0), 0.24, 1.0,
        )
        for module in data.get("modules") or []:
            for index, panel in enumerate(module.get("panels") or []):
                role = panel.get("role") or "other"
                material = _material_for(
                    tier, role, article_map,
                    str(panel.get("material") or ""), cache,
                )
                name = (
                    f"{tier}_{module.get('id')}_{index:02d}_"
                    f"{str(panel.get('name') or 'panel')[:30]}"
                )
                _add_panel(
                    collection, name, panel["bounds_mm"],
                    material, str(panel.get("material") or ""),
                )
                total_panels += 1
                for axis in range(3):
                    extents[axis] = max(
                        extents[axis],
                        abs(float(panel["bounds_mm"]["max"][axis]) / 1000.0),
                    )
            for index, handle in enumerate(
                module.get("handles") or []
            ):
                name = (
                    f"{tier}_{module.get('id')}_handle_{index:02d}"
                )
                _add_panel(
                    collection, name, handle["bounds_mm"],
                    handle_material, "Ручка торцевая",
                )

    width = max(extents[0], 1.0)
    height = max(extents[1], 1.0)
    depth = max(extents[2], 0.5)
    center_x = width / 2
    center_y = height / 2
    center_z = depth / 2

    # Интерьерный контекст: стена, пол, плинтус.
    wall = _simple_material(
        "Стена | тёплый графит", (0.20, 0.20, 0.19, 1.0), 0.82, texture=True
    )
    floor = _simple_material(
        "Пол | дуб", (0.23, 0.14, 0.08, 1.0), 0.42, texture=True
    )
    for material, texture_name in (
        (wall, "wall_plaster.png"),
        (floor, "floor_wood.png"),
    ):
        texture = TEXTURE_DIR / texture_name
        if texture.is_file():
            _apply_image_texture(material, texture, "other")
    bpy.ops.mesh.primitive_plane_add(
        size=max(3.0, width + 1.8),
        location=(center_x, center_y, -0.03),
    )
    wall_obj = bpy.context.active_object
    wall_obj.name = "Context_Back_Wall"
    wall_obj.data.materials.append(wall)
    bpy.ops.mesh.primitive_plane_add(
        size=max(3.0, width + 1.8),
        location=(center_x, -0.015, center_z),
    )
    floor_obj = bpy.context.active_object
    floor_obj.name = "Context_Floor"
    floor_obj.rotation_euler = (math.radians(90), 0, 0)
    floor_obj.data.materials.append(floor)
    bpy.ops.mesh.primitive_cube_add(
        size=1.0,
        location=(center_x, 0.045, -0.032),
    )
    plinth = bpy.context.active_object
    plinth.name = "Context_Plinth"
    plinth.scale = (width + 0.15, 0.09, 0.025)
    plinth.data.materials.append(
        _simple_material("Плинтус", (0.12, 0.12, 0.13, 1.0), 0.35)
    )

    # Свет: ключевой, заполняющий, контровой.
    def area(name, location, energy, size, color, target):
        bpy.ops.object.light_add(type="AREA", location=location)
        light = bpy.context.active_object
        light.name = name
        light.data.energy = energy
        light.data.size = size
        light.data.color = color
        _look_at(light, target)
        return light

    area(
        "Key_Softbox",
        (center_x - width * 0.4, center_y + 0.6, depth + 2.8),
        150, 3.0, (1.0, 0.86, 0.72),
        (center_x, center_y, center_z),
    )
    area(
        "Fill_Softbox",
        (center_x + width * 0.6, center_y - 0.1, depth + 1.8),
        45, 4.0, (0.74, 0.84, 1.0),
        (center_x, center_y, center_z),
    )
    area(
        "Rim_Strip",
        (center_x + width * 0.1, center_y + 1.4, -0.8),
        35, 3.0, (1.0, 0.92, 0.80),
        (center_x, center_y, center_z),
    )
    world = bpy.data.worlds.new("Interior_World")
    scene.world = world
    world.use_nodes = True
    world_nodes = world.node_tree.nodes
    world_links = world.node_tree.links
    if HDRI_PATH.is_file():
        world_nodes.clear()
        environment = world_nodes.new("ShaderNodeTexEnvironment")
        environment.image = bpy.data.images.load(
            str(HDRI_PATH), check_existing=True
        )
        background = world_nodes.new("ShaderNodeBackground")
        output = world_nodes.new("ShaderNodeOutputWorld")
        world_links.new(
            environment.outputs["Color"], background.inputs["Color"]
        )
        background.inputs["Strength"].default_value = 0.22
        world_links.new(
            background.outputs["Background"], output.inputs["Surface"]
        )
    else:
        background = world_nodes.get("Background")
        background.inputs["Color"].default_value = (0.08, 0.09, 0.11, 1.0)
        background.inputs["Strength"].default_value = 0.10

    # Основная камера и дополнительный ракурс.
    def camera(name, location, target, lens=48):
        bpy.ops.object.camera_add(location=location)
        cam = bpy.context.active_object
        cam.name = name
        cam.data.lens = lens
        _look_at(cam, target)
        return cam

    main_camera = camera(
        "Camera_Main",
        (
            center_x,
            center_y,
            depth + max(4.5, width * 1.60 + 1.5),
        ),
        (center_x, center_y, center_z),
        50,
    )
    main_camera.rotation_euler = (0.0, 0.0, 0.0)
    detail_camera = camera(
        "Camera_Detail",
        (
            center_x + width * 0.25,
            center_y,
            depth + max(3.2, width * 1.00 + 1.2),
        ),
        (center_x + width * 0.25, center_y, center_z),
        62,
    )
    detail_camera.rotation_euler = (0.0, 0.0, 0.0)
    scene.camera = main_camera
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.resolution_percentage = 100
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    try:
        scene.eevee.taa_render_samples = 64
        scene.eevee.use_raytracing = True
        scene.eevee.use_shadows = True
        scene.eevee.use_gtao = True
    except Exception:
        pass
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    scene.view_settings.exposure = -0.55
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.render.fps = 30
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
    scene["cameras"] = "Camera_Main, Camera_Detail"

    # В сохранённом файле видна базовая комплектация; остальные скрыты.
    for tier, collection in collections.items():
        collection.hide_render = tier != "base"
        collection.hide_viewport = tier != "base"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

    # Основной ракурс — по одному на комплектацию.
    scene.camera = main_camera
    for tier, collection in collections.items():
        for other_tier, other in collections.items():
            other.hide_render = other_tier != tier
            other.hide_viewport = other_tier != tier
        preview = preview_dir / f"{data.get('project')}_{tier}.png"
        scene.render.filepath = str(preview)
        bpy.ops.render.render(write_still=True)
    # Дополнительный ракурс — один общий для базовой комплектации.
    scene.camera = detail_camera
    for tier, collection in collections.items():
        collection.hide_render = tier != "base"
        collection.hide_viewport = tier != "base"
    detail_preview = (
        preview_dir / f"{data.get('project')}_base_detail.png"
    )
    scene.render.filepath = str(detail_preview)
    bpy.ops.render.render(write_still=True)
    scene.camera = main_camera
    for tier, collection in collections.items():
        collection.hide_render = tier != "base"
        collection.hide_viewport = tier != "base"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
