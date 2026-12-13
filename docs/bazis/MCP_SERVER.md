# MCP-сервер БАЗИС

Файл: `scripts/bazis_mcp_server.py`. Транспорт — stdio JSON-RPC 2.0.
Сервер не управляет мышью, клавиатурой и фокусом окон. Все команды идут
через существующий `C:\Users\Public\BazisGateway`.

## Запуск

```
.venv\Scripts\python.exe scripts/bazis_mcp_server.py
```

Переменные:

- `BAZIS_GATEWAY_ROOT` — каталог шлюза;
- `BAZIS_JOB_TIMEOUT` — секунды ожидания задания.

## Инструменты

| Инструмент | Статус | Что делает |
|---|---|---|
| `bazis_health` | VERIFIED | читает `status.json` |
| `bazis_get_capabilities` | VERIFIED | отдаёт список возможностей |
| `bazis_list_modules` | VERIFIED | ищет `.b3d` в локальных библиотеках |
| `bazis_inspect_module` | VERIFIED | build одного модуля + панели |
| `bazis_load_model` | VERIFIED | `LoadModel` + панели |
| `bazis_create_project` | NOT_IMPLEMENTED | `NewModel` требует модального окна |
| `bazis_insert_module` | VERIFIED | build/`Model.Add` |
| `bazis_resize_module` | UNSUPPORTED | `ElasticResize` — масштабирование, не параметрика |
| `bazis_assemble` | VERIFIED | композиция + `SaveModel` + дерево |
| `bazis_get_panels` | PARTIAL с `path` | 37 листовых панелей + 15 профилей; без path — NOT_IMPLEMENTED |
| `bazis_get_edgebanding` | PARTIAL с `path` | 94 участка, 53,57 м из дерева |
| `bazis_get_hardware` | PARTIAL с `path` | 21 тип; компоненты петель/ящиков отдельно; комплектность не подтверждена |
| `bazis_export_bom` | PARTIAL с `path` | технологическая BOM без цен |
| `bazis_save_model` | VERIFIED | build + `SaveModel` |
| `bazis_export_3d` | NOT_IMPLEMENTED | 3D-экспорт не подтверждён |
| `bazis_job_status` | VERIFIED | ищет job id в очередях |
| `bazis_cancel_job` | VERIFIED (inbox) | отменяет только не начатое |

## Проверено

- `initialize` → protocol `2024-11-05`, 17 инструментов;
- `bazis_health` → `status:ok`;
- `bazis_get_capabilities` → корректный JSON;
- `get_panels` → 37 панелей + 15 профилей;
- `get_edgebanding` → 94 участка/53,57 м; `get_hardware` → 21 тип + компоненты;
- stdio-цикл отвечает на `tools/list` и `tools/call`.

## Ограничение

Шлюз запускает **отдельный процесс Bazis на задание**, а не постоянный
экземпляр. Состояние модели между вызовами не сохраняется. Поэтому
`get_panels` без `path` явно возвращает `NOT_IMPLEMENTED`.

Это не полный headless-сервис и не 20-задачный прогон. Ограничение
зафиксировано, а не замаскировано.
