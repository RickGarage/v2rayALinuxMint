"""Shared subscription status, metadata, traffic, and expiration widgets.

v2rayA 2.4.20 stores provider metadata in ``subscription.info`` as text built
from the subscription response's ``Subscription-Userinfo`` header (or SIP008's
used/remaining fields).  Everything shown here comes from that text.  Missing
fields stay missing and are labelled as unavailable; zero is only shown when
the backend actually reported zero.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ..backend.models import SubscriptionInfo
from ..utils.formatting import format_compact_timestamp, format_quota_gb
from .components import IconBadge, Pill, UsageBar, label


def subscription_status(sub: SubscriptionInfo) -> tuple[str, str]:
    """Return (label, tone) derived only from real backend fields."""
    usage = sub.usage
    if usage is not None and usage.expired:
        return "Expired", "error"
    if usage is not None and usage.remaining_gb is not None and usage.remaining_gb <= 0:
        return "Quota used", "error"
    if sub.server_count == 0:
        return "Empty", "warning"
    if sub.status:
        return "Ready", "success"
    return "Not updated", "neutral"


def subscription_last_updated(sub: SubscriptionInfo) -> str:
    updated = format_compact_timestamp(sub.status)
    return updated or "Never updated"


def subscription_expiry_text(sub: SubscriptionInfo) -> str:
    usage = sub.usage
    if usage is None:
        return ""
    return usage.expire_local_text()


def subscription_traffic_values(sub: SubscriptionInfo) -> dict[str, float | None]:
    usage = sub.usage
    if usage is None:
        return {"used": None, "total": None, "remaining": None, "upload": None, "download": None}
    return {
        "used": usage.used_gb,
        "total": usage.total_gb,
        "remaining": usage.remaining_gb,
        "upload": usage.upload_gb,
        "download": usage.download_gb,
    }


def has_traffic_metadata(sub: SubscriptionInfo) -> bool:
    return any(value is not None for value in subscription_traffic_values(sub).values())


class SubscriptionMetaWidget(QWidget):
    """Traffic, quota, expiration, and last-update metadata for one group.

    ``compact`` shows a condensed version for the All tab group header; the
    full version is used in the Subscriptions tab and the details dialog.
    """

    def __init__(self, sub: SubscriptionInfo, *, compact: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.sub = sub
        self.compact = compact
        self.setObjectName("SubscriptionMeta")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10 if not compact else 5)
        usage = sub.usage
        has_any = bool(usage is not None and usage.has_data)
        traffic = subscription_traffic_values(sub)
        traffic_available = any(value is not None for value in traffic.values())

        if not has_any:
            if compact:
                layout.addWidget(label("Subscription information unavailable", "Hint", wrap=True))
            else:
                row = QWidget(self)
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setSpacing(10)
                row_layout.addWidget(IconBadge("info", "neutral", size=34, icon_size=17, parent=row), 0, Qt.AlignmentFlag.AlignTop)
                text = QVBoxLayout()
                text.setContentsMargins(0, 0, 0, 0)
                text.setSpacing(2)
                text.addWidget(label("Subscription information unavailable", "ValueM", wrap=True))
                text.addWidget(
                    label(
                        "v2rayA didn't report quota or expiration data for this subscription. "
                        "The provider may not include Subscription-Userinfo metadata, or the group may not have been refreshed yet.",
                        "Hint",
                        wrap=True,
                    )
                )
                row_layout.addLayout(text, 1)
                layout.addWidget(row)
            return

        if compact:
            self._build_compact(layout, sub, traffic, traffic_available)
            return

        self._build_full(layout, sub, traffic, traffic_available)

    # ------------------------------------------------------------- compact view
    def _build_compact(self, layout: QVBoxLayout, sub: SubscriptionInfo, traffic: dict, traffic_available: bool) -> None:
        usage = sub.usage
        pct = usage.percent if usage is not None else None
        if pct is not None:
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(8)
            top.addWidget(label("Traffic", "CardEyebrow"))
            top.addStretch(1)
            top.addWidget(label(f"{pct:.1f}% used", "Small"))
            layout.addLayout(top)
            layout.addWidget(UsageBar(pct))
        if traffic_available:
            bits = []
            if traffic["used"] is not None:
                bits.append(f"Used {format_quota_gb(traffic['used'])}")
            if traffic["total"] is not None:
                bits.append(f"Total {format_quota_gb(traffic['total'])}")
            if traffic["remaining"] is not None:
                bits.append(f"Remaining {format_quota_gb(traffic['remaining'])}")
            if bits:
                layout.addWidget(label("  ·  ".join(bits), "Hint", wrap=True))
        elif usage is not None and usage.expire:
            layout.addWidget(label("Traffic usage unavailable", "Hint", wrap=True))
        expiry = subscription_expiry_text(sub)
        if expiry:
            if usage is not None and usage.expired:
                expiry = f"Expired {expiry}"
            layout.addWidget(label(f"Expires {expiry}" if not (usage and usage.expired) else expiry, "Hint", wrap=True))
        if not traffic_available and not expiry:
            layout.addWidget(label("Subscription information unavailable", "Hint", wrap=True))

    # ---------------------------------------------------------------- full view
    def _build_full(self, layout: QVBoxLayout, sub: SubscriptionInfo, traffic: dict, traffic_available: bool) -> None:
        usage = sub.usage
        pct = usage.percent if usage is not None else None

        if traffic_available:
            layout.addWidget(label("TRAFFIC USAGE", "CardEyebrow"))
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(8)
            top.addStretch(1)
            if pct is not None:
                top.addWidget(label(f"{pct:.1f}% used", "Small"))
            layout.addLayout(top)
            if pct is not None:
                layout.addWidget(UsageBar(pct))
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(18)
            grid.setVerticalSpacing(4)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            grid.setColumnStretch(2, 1)
            metrics = [
                ("Used", traffic["used"]),
                ("Total", traffic["total"]),
                ("Remaining", traffic["remaining"]),
            ]
            for i, (name, value) in enumerate(metrics):
                if value is not None:
                    grid.addWidget(label(f"{name}: {format_quota_gb(value)}", "Small", wrap=True), 0, i)
            row = 1
            if traffic["upload"] is not None or traffic["download"] is not None:
                col = 0
                if traffic["upload"] is not None:
                    grid.addWidget(label(f"Upload: {format_quota_gb(traffic['upload'])}", "Small", wrap=True), row, col)
                    col += 1
                if traffic["download"] is not None:
                    grid.addWidget(label(f"Download: {format_quota_gb(traffic['download'])}", "Small", wrap=True), row, col)
                row += 1
            layout.addLayout(grid)
        else:
            layout.addWidget(label("Traffic usage unavailable", "Hint", wrap=True))

        expiry = subscription_expiry_text(sub)
        layout.addWidget(label("EXPIRATION", "CardEyebrow"))
        if expiry:
            exp_row = QHBoxLayout()
            exp_row.setContentsMargins(0, 0, 0, 0)
            exp_row.setSpacing(8)
            exp_row.addWidget(label(expiry, "Small", wrap=True))
            if usage is not None and usage.expired:
                exp_row.addWidget(Pill("Expired", "error", dot=True, height=20), 0, Qt.AlignmentFlag.AlignVCenter)
            exp_row.addStretch(1)
            layout.addLayout(exp_row)
        else:
            layout.addWidget(label("Expiration unavailable", "Hint", wrap=True))

        layout.addWidget(label("LAST UPDATED", "CardEyebrow"))
        layout.addWidget(label(subscription_last_updated(sub), "Small", wrap=True))
