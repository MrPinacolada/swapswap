"""Чистая сборка карточек из сырых офферов: группировка по `product_key`, нормализация,
статистика снятия. Записи в БД здесь нет: воркер `shop_sync` берёт список карточек и отчёт и
делает upsert сам (08-ui-final.md §1.4)."""

from __future__ import annotations

from collections.abc import Iterable

from app.shop.connectors.base import StoreConnector
from app.shop.dto import NormalizedProduct, RawOffer, SyncReport, UnmappedNode


def build_products(
    connector: StoreConnector, raw_offers: Iterable[RawOffer]
) -> tuple[list[NormalizedProduct], SyncReport]:
    """Офферы → карточки + отчёт.

    Возвращаются ВСЕ карточки, включая исключённые (`exclusion_reason` заполнен) и несматченные
    (`category_key is None`): слой данных сам решает, что импортировать, а отчёт видит причины.
    Повторы оффера по `id` (бывают у сетей, листающих каталог страницами) считаются один раз.
    """
    report = SyncReport(connector_key=connector.key)
    seen: set[str] = set()
    groups: dict[str, list[RawOffer]] = {}
    for raw in raw_offers:
        report.offers_total += 1
        if raw.id in seen:
            report.offers_duplicate += 1
            continue
        seen.add(raw.id)
        if connector.branch_of(raw) is None:
            report.offers_dropped_branch += 1
            continue
        groups.setdefault(connector.grouping_key(raw), []).append(raw)

    # Второй проход: склейка вариантов цвета (D-0.38). Решение принимается по группе целиком,
    # поэтому оно здесь, а не в `product_key`; дефолт ничего не меняет.
    groups = connector.regroup(groups)

    products: list[NormalizedProduct] = []
    for group in groups.values():
        product = connector.normalize(group)
        products.append(product)
        report.cards_total += 1
        if product.exclusion_reason is not None:
            report.cards_excluded += 1
            reason = product.exclusion_reason
            report.excluded_reasons[reason] = report.excluded_reasons.get(reason, 0) + 1
        elif product.category_key is None:
            report.cards_unmapped += 1
            head = group[0]
            node_id = connector.node_id(head) or connector.node_key(head) or "?"
            entry = report.unmapped_nodes.get(node_id)
            if entry is None:
                entry = UnmappedNode(
                    node=node_id,
                    path=connector.node_label(head),
                    group_key=product.group_key,
                )
                report.unmapped_nodes[node_id] = entry
            entry.cards += 1
            entry.add_example(product.title)
        else:
            report.cards_mapped += 1
    return products, report
