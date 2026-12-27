"""Traffic: real system I/O plus subscription-reported quota, with honest limits."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from ...services.controller import BackendController
from ...services.network_stats import NetworkSnapshot, NetworkStatsService
from ...utils.formatting import format_bytes, format_data_gb, format_percent, format_rate
from ..charts import TrafficChart
from ..components import ActionButton, Card, IconBadge, IconWidget, Pill, UsageBar, label
from ..theme import current_theme, theme_manager
from .common import PageHeader, ScrollPage


class LegendSwatch(QWidget):
    def __init__(self, role: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._role = role
        self.setFixedSize(14, 5)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        theme_manager().changed.connect(self.update)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(getattr(t, self._role)))
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 2.5, 2.5)
        p.end()


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class TrafficPage(ScrollPage):
    toast_requested = pyqtSignal(str, str)
    navigate_requested = pyqtSignal(str)

    def __init__(
        self,
        controller: BackendController,
        network_stats: NetworkStatsService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.network_stats = network_stats
        self._usage_sig = None

        self.refresh_button = ActionButton("Refresh", "SecondaryButton", icon_name="refresh", height=36)
        self.refresh_button.clicked.connect(self._refresh)
        header = PageHeader("Traffic", "Real network activity and subscription usage.", [self.refresh_button])
        self.body.addWidget(header)
        self.body.addSpacing(16)

        # Honest capability note
        notice = QFrame(self.content)
        notice.setObjectName("NoticeNeutral")
        notice.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        notice_layout = QHBoxLayout(notice)
        notice_layout.setContentsMargins(15, 12, 15, 12)
        notice_layout.setSpacing(11)
        notice_layout.addWidget(IconBadge("info", "accent", size=32, icon_size=16, parent=notice), 0, Qt.AlignmentFlag.AlignTop)
        notice_text = QVBoxLayout()
        notice_text.setContentsMargins(0, 0, 0, 0)
        notice_text.setSpacing(3)
        notice_text.addWidget(label("What this page can — and can't — show", "CardTitle", wrap=True))
        notice_text.addWidget(
            label(
                "v2rayA 2.4.20 doesn't expose per-tunnel byte counters or live throughput through its API. This page shows real system-wide network I/O measured by Linux, plus any data quota your subscriptions report to v2rayA. Nothing here is estimated or invented.",
                "Small",
                wrap=True,
            )
        )
        notice_layout.addLayout(notice_text, 1)
        self.body.addWidget(notice)
        self.body.addSpacing(16)

        # Rate cards
        cards_row = QHBoxLayout()
        cards_row.setContentsMargins(0, 0, 0, 0)
        cards_row.setSpacing(14)
        self.down_rate = label("0 B/s", "ValueXL")
        self.down_total = label("Session total 0 B", "Small")
        self.up_rate = label("0 B/s", "ValueXL")
        self.up_total = label("Session total 0 B", "Small")
        for icon_name, role, caption, rate_label, total_label in (
            ("download", "accent", "DOWNLOAD", self.down_rate, self.down_total),
            ("upload", "success", "UPLOAD", self.up_rate, self.up_total),
        ):
            card = Card("Card", self.content)
            layout = QVBoxLayout(card)
            layout.setContentsMargins(18, 15, 18, 15)
            layout.setSpacing(2)
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(8)
            top.addWidget(IconBadge(icon_name, "accent" if role == "accent" else "success", size=32, icon_size=16, parent=card))
            top.addWidget(label(caption, "CardEyebrow"))
            top.addStretch(1)
            top.addWidget(Pill("SYSTEM-WIDE", "neutral", height=20, parent=card))
            layout.addLayout(top)
            layout.addSpacing(8)
            layout.addWidget(rate_label)
            layout.addSpacing(1)
            layout.addWidget(total_label)
            cards_row.addWidget(card, 1)
        self.body.addLayout(cards_row)
        self.body.addSpacing(14)

        # Throughput chart
        chart_card = Card("Card", self.content)
        chart_layout = QVBoxLayout(chart_card)
        chart_layout.setContentsMargins(18, 15, 18, 13)
        chart_layout.setSpacing(6)
        chart_top = QHBoxLayout()
        chart_top.setContentsMargins(0, 0, 0, 0)
        chart_top.setSpacing(8)
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title_col.addWidget(label("System throughput", "SectionTitle"))
        self.chart_subtitle = label("Last 60 seconds", "Hint")
        title_col.addWidget(self.chart_subtitle)
        chart_top.addLayout(title_col, 1)
        for caption, role in (("Download", "chart_down"), ("Upload", "chart_up")):
            legend = QHBoxLayout()
            legend.setContentsMargins(0, 0, 0, 0)
            legend.setSpacing(6)
            legend.addWidget(LegendSwatch(role))
            legend.addWidget(label(caption, "Small"))
            chart_top.addLayout(legend)
        chart_layout.addLayout(chart_top)
        self.chart = TrafficChart(chart_card)
        chart_layout.addWidget(self.chart, 1)
        self.chart_note = label(
            "Measured from Linux's default-route interface. Includes all traffic on this machine, not only proxied flows.",
            "Hint",
            wrap=True,
        )
        chart_layout.addWidget(self.chart_note)
        self.body.addWidget(chart_card)
        self.body.addSpacing(16)

        # Subscription usage
        usage_card = Card("Card", self.content)
        usage_layout = QVBoxLayout(usage_card)
        usage_layout.setContentsMargins(18, 15, 18, 16)
        usage_layout.setSpacing(4)
        usage_top = QHBoxLayout()
        usage_top.setContentsMargins(0, 0, 0, 0)
        usage_top.setSpacing(8)
        usage_titles = QVBoxLayout()
        usage_titles.setContentsMargins(0, 0, 0, 0)
        usage_titles.setSpacing(2)
        usage_titles.addWidget(label("Subscription usage", "SectionTitle"))
        usage_titles.addWidget(label("Quota reported by your providers through v2rayA", "Hint"))
        usage_top.addLayout(usage_titles, 1)
        manage = ActionButton("Manage servers", "GhostButton", icon_name="arrow-right", height=30)
        manage.clicked.connect(lambda: self.navigate_requested.emit("servers"))
        usage_top.addWidget(manage, 0, Qt.AlignmentFlag.AlignVCenter)
        usage_layout.addLayout(usage_top)
        usage_layout.addSpacing(8)
        self._usage_body = QVBoxLayout()
        self._usage_body.setContentsMargins(0, 0, 0, 0)
        self._usage_body.setSpacing(0)
        usage_layout.addLayout(self._usage_body)
        self.body.addWidget(usage_card)
        self.body.addSpacing(16)

        # Data sources footnote
        source_row = QHBoxLayout()
        source_row.setContentsMargins(4, 0, 4, 0)
        source_row.setSpacing(8)
        source_row.addWidget(IconWidget("shield", "muted", 14), 0, Qt.AlignmentFlag.AlignTop)
        source_row.addWidget(
            label(
                "Subscription quota comes from the provider's Subscription-Userinfo headers, captured by v2rayA when the subscription is updated. It can be stale until you update the subscription. Tunnel-only throughput isn't available from this backend and is not shown.",
                "Hint",
                wrap=True,
            ),
            1,
        )
        self.body.addLayout(source_row)
        self.body.addStretch(1)

        self.controller.state_changed.connect(self._update_controller_ui)
        self.network_stats.updated.connect(self._on_network)
        self._on_network(self.network_stats.snapshot)
        self._update_controller_ui()

    # ------------------------------------------------------------------ actions
    def _refresh(self) -> None:
        self.controller.refresh_now(manual=True, on_done=self._refresh_done)

    def _refresh_done(self, ok: bool, message: str) -> None:
        if ok:
            self.toast_requested.emit(message or "Refreshed from v2rayA.", "success")
        elif message:
            self.toast_requested.emit(message, "error")

    # ------------------------------------------------------------------ network
    def _on_network(self, snapshot: NetworkSnapshot) -> None:
        if not snapshot.available:
            self.down_rate.setText("—")
            self.up_rate.setText("—")
            self.down_total.setText("Unavailable")
            self.up_total.setText("")
            self.chart_subtitle.setText(snapshot.error or "Network statistics unavailable")
            self.chart.set_samples(())
            return
        self.down_rate.setText(format_rate(snapshot.rx_rate))
        self.up_rate.setText(format_rate(snapshot.tx_rate))
        self.down_total.setText(f"Session total {format_bytes(snapshot.rx_total)}")
        self.up_total.setText(f"Session total {format_bytes(snapshot.tx_total)}")
        self.chart_subtitle.setText(f"Last 60 seconds  ·  {snapshot.interface} (default route)")
        self.chart.set_samples(snapshot.samples)

    # ------------------------------------------------------------ subscription
    def _update_controller_ui(self) -> None:
        c = self.controller
        self.refresh_button.setEnabled(not c.manual_refreshing and not c.mutation_in_flight)
        self.refresh_button.setText("Refreshing…" if c.manual_refreshing else "Refresh")
        t = c.touch
        sig = tuple((sub.id, sub.label, sub.info, sub.status) for sub in t.subscriptions)
        if sig != self._usage_sig:
            self._usage_sig = sig
            self._rebuild_usage()

    def _rebuild_usage(self) -> None:
        _clear_layout(self._usage_body)
        subs = self.controller.touch.subscriptions
        with_usage = [sub for sub in subs if sub.usage is not None and sub.usage.has_data]
        if not with_usage:
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 6, 0, 2)
            layout.setSpacing(12)
            layout.addWidget(IconBadge("info", "neutral", size=38, icon_size=18, parent=row), 0, Qt.AlignmentFlag.AlignTop)
            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(3)
            if subs:
                title = "No quota data reported"
                body = (
                    "Your subscription provider didn't include usage headers the last time v2rayA updated the subscription. "
                    "Update it from the Servers page to refresh the data, or check with your provider."
                )
            else:
                title = "No subscriptions yet"
                body = "Quota data appears here after you import a subscription whose provider includes usage headers, and v2rayA updates it."
            text_col.addWidget(label(title, "ValueM", wrap=True))
            text_col.addWidget(label(body, "Small", wrap=True))
            layout.addLayout(text_col, 1)
            self._usage_body.addWidget(row)
            return

        for index, sub in enumerate(with_usage):
            usage = sub.usage
            row = QWidget()
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 2 if index == 0 else 14, 0, 8)
            layout.setSpacing(6)
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(8)
            top.addWidget(label(sub.label, "ValueM", wrap=True))
            if usage.expire:
                top.addWidget(Pill(f"Expires {usage.expire}", "neutral", height=20), 0, Qt.AlignmentFlag.AlignVCenter)
            top.addStretch(1)
            pct = usage.percent
            if pct is not None:
                top.addWidget(label(format_percent(pct), "Small"))
            layout.addLayout(top)

            if pct is not None:
                bar = UsageBar(pct)
                layout.addWidget(bar)

            used_bits = []
            used_gb = usage.used_gb
            if used_gb is not None and usage.total_gb is not None:
                used_bits.append(f"Used {format_data_gb(used_gb)} of {format_data_gb(usage.total_gb)}")
            elif used_gb is not None:
                used_bits.append(f"Used {format_data_gb(used_gb)}")
            elif usage.total_gb is not None:
                used_bits.append(f"Quota {format_data_gb(usage.total_gb)}")
            if usage.download_gb is not None or usage.upload_gb is not None:
                detail = []
                if usage.download_gb is not None:
                    detail.append(f"Down {format_data_gb(usage.download_gb)}")
                if usage.upload_gb is not None:
                    detail.append(f"Up {format_data_gb(usage.upload_gb)}")
                used_bits.append("  ·  ".join(detail))
            if used_bits:
                layout.addWidget(label("  ·  ".join(used_bits), "Small", wrap=True))
            if index < len(with_usage) - 1:
                line = QFrame(row)
                line.setObjectName("Divider")
                line.setFixedHeight(1)
                layout.addSpacing(6)
                layout.addWidget(line)
            self._usage_body.addWidget(row)
