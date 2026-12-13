"""Тип входа и режимы распознавания."""

from pathlib import Path

from PIL import Image, ImageDraw

from app.services.input_detection import InputType, detect_input
from app.services.recognition_modes import (
    ProjectModule,
    ProjectRecognition,
    apply_corrections,
)


def test_technical_drawing(tmp_path: Path) -> None:
    image = Image.new("RGB", (600, 400), "white")
    draw = ImageDraw.Draw(image)
    for x in range(30, 570, 60):
        draw.line((x, 20, x, 380), fill="black", width=2)
    for y in range(40, 360, 80):
        draw.line((20, y, 580, y), fill="black", width=2)
    path = tmp_path / "drawing.png"
    image.save(path)
    result = detect_input(path)
    assert result.input_type == InputType.TECHNICAL_DRAWING
    assert result.confidence >= 0.6


def test_color_render_is_not_drawing(tmp_path: Path) -> None:
    image = Image.new("RGB", (400, 300), (25, 90, 130))
    draw = ImageDraw.Draw(image)
    for i in range(0, 400, 40):
        draw.rectangle((i, 0, i + 30, 300), fill=(200, 170, 30))
    path = tmp_path / "render.png"
    image.save(path)
    result = detect_input(path)
    assert result.input_type in {InputType.RENDER, InputType.PHOTO}
    assert result.input_type != InputType.TECHNICAL_DRAWING


def test_structured_details(tmp_path: Path) -> None:
    path = tmp_path / "details.txt"
    path.write_text("Дно\t600\t560\t16\t2\tЛДСП\n", encoding="utf-8")
    assert detect_input(path).input_type == InputType.STRUCTURED_DETAILS


def test_cad_project(tmp_path: Path) -> None:
    path = tmp_path / "kitchen.sto"
    path.write_bytes(b"x")
    assert detect_input(path).input_type == InputType.CAD_PROJECT


def test_manager_correction() -> None:
    project = ProjectRecognition(
        input_type="photo_render",
        configuration="linear",
        modules=[ProjectModule(id="M01", type="lower_base", width_mm=600, height_mm=720, depth_mm=560)],
    )
    apply_corrections(project, [{"id": "M01", "width_mm": 650, "facades": 2}])
    assert project.modules[0].width_mm == 650
    assert project.modules[0].facades == 2
    assert project.modules[0].source == "manager_correction"
