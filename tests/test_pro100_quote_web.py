"""Предварительное КП по загруженной модели ПРО100."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app.services.importing import ProjectImportService
from app.web import server


def test_project_pro100_estimate_and_kp_are_available(
    tmp_path, monkeypatch, price_database
) -> None:
    export = tmp_path / "export"
    export.mkdir()
    (export / "details.txt").write_text(
        "\t600\t720\t16\t2\tЦвета\\Белый\n"
        "\t800\t560\t18\t1\tЦвета\\Белый\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    project = asyncio.run(
        ProjectImportService(server.PROJECTS_DIR).import_project(export)
    )
    client = TestClient(server.app)

    response = client.get(
        f"/api/projects/{project.project_id}/pro100-estimate"
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ok"] is True
    assert data["panels"] >= 1
    assert data["financial"]["final_cash"] > 0
    assert isinstance(data["lines"], list)
    assert data["summary"]["rows"] >= 2
    assert data["diagnostic_only"] is True
    # В синтетической выгрузке нет elements.txt — фурнитура не выдумана.
    assert any("фурнитура" in item for item in data["warnings"])
    assert data["complete"] is False

    kp = client.get(f"/api/projects/{project.project_id}/pro100-kp")
    assert kp.status_code == 200
    assert "Предварительное коммерческое предложение" in kp.text
    assert project.original_filename in kp.text
    assert "Наличные" in kp.text and "Безнал" in kp.text
