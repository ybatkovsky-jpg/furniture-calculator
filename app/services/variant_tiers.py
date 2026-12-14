"""Правила трёх комплектаций КП (Стандарт / Премиум / VIP).

Тот же набор правил, что и в основной ветке (`kp_variants.TIERS`), вынесен
отдельно, чтобы закупочный расчёт БАЗИС мог применять комплектации без
второго набора цен и без импорта всего `kp_variants`.
"""

from __future__ import annotations

from app.services.variant_catalog import Rule

TIERS: tuple[tuple[str, str, str, dict[str, Rule]], ...] = (
    (
        "base",
        "Стандарт",
        "Практичное решение: надёжные материалы без переплаты",
        {
            "ldsp": Rule(require=("томлесдрев",)),
            "facades": Rule(
                require=("пвх",),
                prefer=("простая фрезеровка", "(i группа)", "i категория"),
                forbid=("сложная", "премиум", "18/19"),
            ),
            "hinges": Rule(
                require=("петля",),
                prefer=("петля evo накладная", "боярд evo 90"),
                forbid=("155", "ф/п", "узкой алюм", "холодильник"),
            ),
            "drawers": Rule(
                require=("старт",),
                prefer=("h=86", "низких фасадов"),
                forbid=("push",),
            ),
            "handles": Rule(require=("ручк",), prefer=("торцевая",)),
            "edge": Rule(
                require=("extravert",),
                prefer=("0,4*19", "0.4*19", "0,4*35", "0.4*35"),
            ),
        },
    ),
    (
        "standard",
        "Премиум",
        "Оптимальный выбор: износостойкие фасады и доводчики",
        {
            "ldsp": Rule(require=("lamarty",), prefer=("однотон",)),
            "facades": Rule(
                require=("акрилов",),
                prefer=("матовый",),
                forbid=("металлик",),
            ),
            "hinges": Rule(
                require=("петля",),
                prefer=(
                    "боярд evo 155",
                    "hettich накладная",
                    "blum накладная",
                    "боярд evo 90",
                ),
                forbid=("узкой алюм", "холодильник"),
            ),
            "drawers": Rule(
                require=("ящик",),
                prefer=("avantech you", "innotech"),
                forbid=("внутренний", "p20", "духовк"),
            ),
            "handles": Rule(require=("ручк",), prefer=("торцевая",)),
            "edge": Rule(require=("egger",), prefer=("0,4*19", "0.4*19")),
        },
    ),
    (
        "comfort",
        "VIP",
        "Премиум: акрил или эмаль, фурнитура Blum / LEGRABOX",
        {
            "ldsp": Rule(
                require=("egger",),
                forbid=("стеновая", "панель", "столешниц"),
            ),
            "facades": Rule(
                require=("акрилов",),
                prefer=("глянец металлик",),
                forbid=("матовый",),
            ),
            "hinges": Rule(
                require=("петля",),
                prefer=("blum 155", "blum накладная", "hettich накладная"),
                forbid=("холодильник", "узкой алюм"),
            ),
            "drawers": Rule(
                require=("legrabox",),
                forbid=("внутренний", "tip on", "духовк", "push"),
            ),
            "handles": Rule(require=("ручк",), prefer=("торцевая",)),
            "edge": Rule(prefer=("supramat", "agt 1*22", "agt"), forbid=("eter",)),
        },
    ),
)

TIER_BY_KEY = {key: (name, description, rules) for key, name, description, rules in TIERS}
