"""Сравнительный бенчмарк RouterAI VLM на эталонном наборе."""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import settings
from app.services.recognition_cache import prompt_version
from app.services.recognition_metrics import (
    aggregate_scores,
    score_page,
)

MANIFEST = (
    ROOT / "docs/bazis/recognition/benchmark/BENCHMARK_30_2026-12-15.json"
)
OUT_DIR = ROOT / "docs/bazis/recognition/model_benchmark"
RESPONSES_DIR = OUT_DIR / "responses"
MODELS = (
    "openai/gpt-6-luna",
    "google/gemini-3.1-flash-lite",
    "anthropic/claude-haiku-4.5",
    "qwen/qwen3-vl-235b-a22b-instruct",
    "qwen/qwen2.5-vl-72b-instruct",
    "z-ai/glm-4.6v",
    "deepseek/deepseek-v4.1-flash-1214",
)


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _prompt(domain: str = "drawing") -> str:
    schema = (ROOT / "prompts/recognition_schema.txt").read_text(
        encoding="utf-8"
    )
    specific = (ROOT / f"prompts/recognition_{domain}.txt").read_text(
        encoding="utf-8"
    )
    return schema.strip() + "\n\n" + specific.strip()


def _image_data_uri(path: Path) -> tuple[str, int, int]:
    image = Image.open(path).convert("RGB")
    width, height = image.size
    if max(image.size) > 1536:
        ratio = 1536 / max(image.size)
        image = image.resize(
            (round(image.width * ratio), round(image.height * ratio)),
            Image.Resampling.LANCZOS,
        )
    from io import BytesIO

    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}", width, height


def _extract_json(text: str) -> dict | None:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text, flags=re.I).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                value = json.loads(text[start:end + 1])
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def _call_model(
    model: str,
    image_path: Path,
    prompt: str,
    *,
    timeout: float = 180.0,
) -> dict[str, Any]:
    data_uri, width, height = _image_data_uri(image_path)
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        }],
        "temperature": 0,
        "max_tokens": 12000,
        "response_format": {"type": "json_object"},
    }
    started = time.perf_counter()
    response = requests.post(
        "https://routerai.ru/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.routerai_api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=timeout,
    )
    elapsed = round(time.perf_counter() - started, 3)
    if response.status_code != 200:
        return {
            "ok": False,
            "status": response.status_code,
            "error": response.text[:1000],
            "seconds": elapsed,
            "width": width,
            "height": height,
        }
    body = response.json()
    choice = (body.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content") or ""
    parsed = _extract_json(content)
    return {
        "ok": parsed is not None,
        "status": 200,
        "parsed": parsed,
        "raw_text": content,
        "usage": body.get("usage") or {},
        "finish_reason": choice.get("finish_reason"),
        "seconds": elapsed,
        "width": width,
        "height": height,
    }


def _model_slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", model)


def _run_one(
    model: str,
    item: dict[str, Any],
    prompt: str,
    output_dir: Path,
) -> dict[str, Any]:
    image = ROOT / item["image"]
    result = _call_model(model, image, prompt)
    target = output_dir / _model_slug(model) / f"{item['id']}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    if result.get("ok"):
        prediction = result["parsed"]
        score = score_page(
            prediction,
            item["labels"],
            image_width=result["width"],
            image_height=result["height"],
            measured_objects=bool(item["labels"].get("objects")),
        )
    else:
        prediction = None
        score = {
            "objects": None,
            "count_errors": {},
            "count_exact": {},
            "width_relative_error": None,
            "material_f1": None,
        }
    record = {
        "model": model,
        "item_id": item["id"],
        "kind": item["kind"],
        "ok": bool(result.get("ok")),
        "status": result.get("status"),
        "seconds": result.get("seconds"),
        "usage": result.get("usage") or {},
        "prediction": prediction,
        "score": score,
        "error": result.get("error"),
        "finish_reason": result.get("finish_reason"),
        "raw_text": (result.get("raw_text") or "")[:3000],
        "prompt_version": prompt_version(prompt),
        "image": item["image"],
    }
    target.write_text(
        json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return record


def _summary(model: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [record["score"] for record in records if record.get("ok")]
    return {
        "model": model,
        "pages": len(records),
        "ok": sum(1 for record in records if record.get("ok")),
        "failures": sum(1 for record in records if not record.get("ok")),
        "coverage_success": round(
            sum(1 for record in records if record.get("ok"))
            / max(1, len(records)), 4,
        ),
        "seconds": round(
            sum(float(record.get("seconds") or 0) for record in records), 3
        ),
        "mean_seconds": round(
            sum(float(record.get("seconds") or 0) for record in records)
            / max(1, len(records)),
            3,
        ),
        "cost": round(
            sum(
                float((record.get("usage") or {}).get("cost") or 0)
                for record in records
            ),
            6,
        ),
        "metrics": aggregate_scores(scores),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="*", default=list(MODELS))
    parser.add_argument("--kind", choices=["all", "real_page", "controlled_b3d_page"],
                        default="all")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--domain", default="drawing")
    parser.add_argument("--stage", default="first")
    parser.add_argument("--estimate-only", action="store_true")
    args = parser.parse_args()
    manifest = _load(MANIFEST)
    items = [
        item for item in manifest["items"]
        if args.kind == "all" or item["kind"] == args.kind
    ]
    if args.limit:
        items = items[:args.limit]
    prompt = _prompt(args.domain)
    if args.estimate_only:
        # Оценка по фактическому расходу одного вызова на CTRL-01:
        # 3223 prompt tokens, 1238 completion tokens (JSON + reasoning).
        catalog = _load(Path("temp/routerai_models.json"))
        by_id = {
            row.get("id"): row for row in catalog.get("data") or []
        }
        estimates = []
        for model in args.models:
            pricing = (by_id.get(model) or {}).get("pricing") or {}
            prompt_price = float(pricing.get("prompt") or 0)
            completion_price = float(pricing.get("completion") or 0)
            per_page = 3223 * prompt_price + 1500 * completion_price
            estimates.append({
                "model": model,
                "prompt_price_per_token": prompt_price,
                "completion_price_per_token": completion_price,
                "estimated_per_page": round(per_page, 6),
                "estimated_total": round(per_page * len(items), 6),
            })
        print(json.dumps({
            "pages": len(items),
            "assumption": "3223 prompt + 1500 completion tokens per page",
            "estimates": estimates,
            "estimated_sum": round(
                sum(row["estimated_total"] for row in estimates), 6
            ),
        }, ensure_ascii=False, indent=1))
        return 0

    output_dir = RESPONSES_DIR / args.stage
    output_dir.mkdir(parents=True, exist_ok=True)
    records_by_model: dict[str, list[dict[str, Any]]] = {
        model: [] for model in args.models
    }
    jobs = [
        (model, item) for model in args.models for item in items
    ]
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(_run_one, model, item, prompt, output_dir): (model, item)
            for model, item in jobs
        }
        for future in as_completed(futures):
            model, item = futures[future]
            try:
                record = future.result()
            except Exception as exc:  # noqa: BLE001
                record = {
                    "model": model,
                    "item_id": item["id"],
                    "kind": item["kind"],
                    "ok": False,
                    "error": repr(exc),
                    "seconds": None,
                    "usage": {},
                    "score": {
                        "objects": None, "count_errors": {},
                        "count_exact": {}, "width_relative_error": None,
                        "material_f1": None,
                    },
                }
                target = (
                    output_dir / _model_slug(model)
                    / f"{item['id']}.json"
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(
                        record, ensure_ascii=False, indent=1
                    ),
                    encoding="utf-8",
                )
            records_by_model[model].append(record)
            print(
                f"{model} {item['id']} "
                f"{'ok' if record.get('ok') else 'FAIL'} "
                f"{record.get('seconds')}s",
                flush=True,
            )
    summaries = [
        _summary(model, records_by_model[model]) for model in args.models
    ]
    summaries.sort(
        key=lambda row: (
            -(row["metrics"]["objects"]["macro_f1"] or 0),
            row["cost"],
        )
    )
    report = {
        "stage": args.stage,
        "domain": args.domain,
        "prompt_version": prompt_version(prompt),
        "pages": len(items),
        "models": summaries,
        "ranking": [row["model"] for row in summaries],
        "note": (
            "Оценка объектов: IoU>=0.5 и совпадение класса. "
            "Стоимость берётся из usage.cost RouterAI; единица — валюта "
            "прайса RouterAI."
        ),
    }
    out = OUT_DIR / f"{args.stage.upper()}_STAGE_{args.domain}.json"
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
