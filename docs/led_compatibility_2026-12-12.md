# LED-лента и блок питания — 2026-12-12

Сценариев: **7**; все ожидаемые коды получены: **да**.

| Сценарий | Ожидание | Факт | Итог |
|---|---|---|---|
| voltage_ok | нет | нет | OK |
| voltage_mismatch | led_voltage_mismatch | led_voltage_mismatch | OK |
| power_overload | led_power_overload | led_chain_too_long, led_power_overload | OK |
| split_supplies | нет | led_chain_too_long | OK |
| voltage_unknown | led_voltage_unknown | led_voltage_unknown | OK |
| sensor_mismatch | led_sensor_voltage_mismatch | led_sensor_voltage_mismatch | OK |
| long_chain | led_chain_too_long | led_chain_too_long | OK |