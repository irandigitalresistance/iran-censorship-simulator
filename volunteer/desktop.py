"""Desktop interface for a single volunteer diagnostic session."""

import sys
from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QStackedWidget, QVBoxLayout, QWidget,
)

from . import networks
from .engine import Collector, has_proxy, optional_fields
from .profile import load_profile
from .report import REGIONS, report_json, save_report
from .strings import default_language, translate

STYLE = """
QWidget { background: #111c28; color: #eaf3f7; font-size: 14px; }
QScrollArea { border: none; }
QLabel#title { color: #eaf3f7; font-size: 26px; font-weight: 650; }
QLabel#heading { color: #9cebd7; font-size: 19px; font-weight: 650; }
QLabel#subtle { color: #b5c7d2; }
QLabel#notice { color: #aadccd; }
QPushButton, QComboBox, QLineEdit {
    background: #223445; border: 1px solid #597084; border-radius: 6px; padding: 7px 12px;
}
QPushButton:hover, QComboBox:hover { background: #2c4354; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus, QCheckBox:focus {
    border: 2px solid #a1edd7; padding: 6px 11px;
}
QPushButton#primary { background: #91e1cc; color: #0b2523; font-weight: 650; }
QPushButton#primary:hover { background: #b2efd9; }
QPushButton:disabled, QPushButton#primary:disabled { background: #223140; color: #a5b4c1; }
QPlainTextEdit { background: #0c1722; border: 1px solid #597084; border-radius: 5px; padding: 6px; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    width: 15px; height: 15px; background: #0c1722; border: 1px solid #9aafbc; border-radius: 3px;
}
QCheckBox::indicator:checked { background: #9cebd7; border: 3px solid #267e6f; }
QProgressBar { background: #213547; border: 0; border-radius: 4px; min-height: 8px; }
QProgressBar::chunk { background: #82dfcd; }
"""


def label(role=None):
    widget = QLabel()
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if role:
        widget.setObjectName(role)
    return widget


def buttons(*choices):
    row = QHBoxLayout()
    row.addStretch()
    for choice in choices:
        row.addWidget(choice)
    return row


class Work(QThread):
    progress = Signal(str, str)

    def __init__(self, collector, task, online=True, parent=None):
        super().__init__(parent)
        self.collector = collector
        self.task = task
        self.online = online
        self.result = None

    def run(self):
        try:
            if self.task == "verify":
                self.result = self.collector.verify()
            elif self.task == "packets":
                self.result = self.collector.packet_summary(self.online)
            else:
                self.result = self.collector.collect(self.online, self.progress.emit)
        except (OSError, ValueError, RuntimeError):
            self.result = None


class Window(QMainWindow):
    def __init__(self, profile):
        super().__init__()
        self.profile = profile
        self.proxy = bool(profile.checks) and has_proxy()
        self.collector = None
        self.worker = None
        self.report = None
        self.export = None
        self.capture_summary = None
        self.closing = False
        self.lang = default_language()
        self.current_progress = None
        self.setMinimumSize(515, 410)
        self.resize(720, 610)
        central = QWidget()
        self.setCentralWidget(central)
        content = QVBoxLayout(central)
        content.setContentsMargins(22, 16, 22, 18)
        content.setSpacing(16)
        header = QHBoxLayout()
        self.title = label("title")
        header.addWidget(self.title, 1)
        self.language = QComboBox()
        self.language.setAccessibleName("Language / زبان")
        self.language.addItem("English", "en")
        self.language.addItem("فارسی", "fa")
        self.language.setCurrentIndex(1 if self.lang == "fa" else 0)
        header.addWidget(self.language)
        content.addLayout(header)
        self.pages = QStackedWidget()
        content.addWidget(self.pages)
        self.create_start()
        self.create_progress()
        self.create_review()
        self.language.currentIndexChanged.connect(self.relabel)
        self.relabel()

    def t(self, key):
        return translate(self.lang, key)

    def create_start(self):
        page = QWidget()
        self.pages.addWidget(page)
        layout = QVBoxLayout(page)
        layout.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        notes = QVBoxLayout(container)
        notes.setContentsMargins(0, 0, 10, 4)
        notes.setSpacing(12)
        self.intro = label("heading")
        notes.addWidget(self.intro)
        self.privacy = label()
        notes.addWidget(self.privacy)
        self.sharing = label()
        notes.addWidget(self.sharing)
        self.offline_note = label("subtle")
        notes.addWidget(self.offline_note)
        self.destinations = label("subtle")
        notes.addWidget(self.destinations)
        self.lookup_note = label("subtle")
        notes.addWidget(self.lookup_note)
        self.contact = label("notice")
        notes.addWidget(self.contact)
        notes.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)
        self.use_lookup = QCheckBox()
        layout.addWidget(self.use_lookup)
        self.consent = QCheckBox()
        self.consent.toggled.connect(self.update_start)
        layout.addWidget(self.consent)
        self.offline_button = QPushButton()
        self.offline_button.clicked.connect(partial(self.begin, False))
        self.online_button = QPushButton()
        self.online_button.setObjectName("primary")
        self.online_button.clicked.connect(partial(self.begin, True))
        layout.addLayout(buttons(self.offline_button, self.online_button))
        self.start_notice = label("notice")
        self.start_notice.setVisible(False)
        layout.addWidget(self.start_notice)

    def create_progress(self):
        page = QWidget()
        self.pages.addWidget(page)
        layout = QVBoxLayout(page)
        layout.setSpacing(14)
        self.work_title = label("heading")
        self.work_caption = label("subtle")
        layout.addWidget(self.work_title)
        layout.addWidget(self.work_caption)
        indicator = QProgressBar()
        indicator.setRange(0, 0)
        indicator.setTextVisible(False)
        layout.addWidget(indicator)
        self.stop_button = QPushButton()
        self.stop_button.clicked.connect(self.stop)
        layout.addLayout(buttons(self.stop_button))
        layout.addStretch()

    def create_review(self):
        page = QWidget()
        self.pages.addWidget(page)
        layout = QVBoxLayout(page)
        layout.setSpacing(10)
        self.review_title = label("heading")
        layout.addWidget(self.review_title)
        self.verification = label("notice")
        layout.addWidget(self.verification)
        self.report_counts = label("subtle")
        layout.addWidget(self.report_counts)
        self.details = label("subtle")
        layout.addWidget(self.details)
        self.provider_label = label()
        self.provider_choice = QComboBox()
        self.provider_label.setBuddy(self.provider_choice)
        self.provider_choice.currentIndexChanged.connect(self.preview)
        self.provider_input = QLineEdit()
        self.provider_input.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.provider_input.setPlaceholderText("AS12345")
        self.provider_input.setMaxLength(12)
        self.provider_input.textChanged.connect(self.preview)
        self.isp_label = label()
        self.isp_choice = QComboBox()
        self.isp_label.setBuddy(self.isp_choice)
        self.isp_choice.currentIndexChanged.connect(self.preview)
        self.region_label = label()
        self.region = QComboBox()
        self.region_label.setBuddy(self.region)
        self.region.currentIndexChanged.connect(self.preview)
        layout.addWidget(self.provider_label)
        layout.addWidget(self.provider_choice)
        layout.addWidget(self.provider_input)
        layout.addWidget(self.isp_label)
        layout.addWidget(self.isp_choice)
        layout.addWidget(self.region_label)
        layout.addWidget(self.region)
        self.capture_add = QPushButton()
        self.capture_add.clicked.connect(self.add_capture)
        self.capture_remove = QPushButton()
        self.capture_remove.clicked.connect(self.remove_capture)
        layout.addLayout(buttons(self.capture_add, self.capture_remove))
        self.json_view = QPlainTextEdit()
        self.json_view.setReadOnly(True)
        self.json_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.json_view.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.json_view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.json_view, 1)
        self.notice = label("notice")
        layout.addWidget(self.notice)
        self.restart = QPushButton()
        self.restart.clicked.connect(self.reset)
        self.save = QPushButton()
        self.save.setObjectName("primary")
        self.save.clicked.connect(self.save_zip)
        layout.addLayout(buttons(self.restart, self.save))

    def relabel(self, *_):
        self.lang = self.language.currentData()
        direction = Qt.LayoutDirection.RightToLeft if self.lang == "fa" else Qt.LayoutDirection.LeftToRight
        QApplication.instance().setLayoutDirection(direction)
        self.setWindowTitle(self.t("title"))
        values = (
            (self.title, "title"), (self.intro, "intro"), (self.privacy, "privacy"),
            (self.sharing, "sharing"), (self.offline_note, "offline_note"),
            (self.consent, "consent"), (self.use_lookup, "lookup"),
            (self.offline_button, "offline"), (self.online_button, "online"),
            (self.stop_button, "stop"), (self.review_title, "review"), (self.details, "details"),
            (self.provider_label, "provider"), (self.region_label, "region"),
            (self.isp_label, "reported_isp"), (self.capture_add, "capture_add"),
            (self.capture_remove, "capture_remove"),
            (self.restart, "restart"), (self.save, "save"),
        )
        for widget, key in values:
            widget.setText(self.t(key))
        self.provider_input.setAccessibleName(self.t("provider"))
        self.provider_choice.setAccessibleName(self.t("provider"))
        self.isp_choice.setAccessibleName(self.t("reported_isp"))
        self.region.setAccessibleName(self.t("region"))
        self.json_view.setAccessibleName(self.t("details"))
        self.contact.setText(
            f"{self.t('contact')}  {self.profile.contact}" if self.profile.contact else self.t("contact_missing")
        )
        self.lookup_note.setVisible(self.profile.verification is not None)
        if self.profile.verification:
            self.lookup_note.setText(self.t("lookup_note") + "\n" + self.profile.verification.url)
        self.destinations.setText(self.describe_destinations())
        self.destinations.setAccessibleName(self.t("destinations"))
        self.fill_choices()
        self.update_start()
        self.update_progress()
        self.preview()

    def describe_destinations(self):
        if not self.profile.checks:
            return self.t("unconfigured")
        lines = [self.t("destinations")]
        lines.extend(
            f"{self.t(check)} · {self.t(kind)}  {endpoint.url}"
            for (check, kind), endpoint in self.profile.checks.items()
        )
        if self.proxy:
            lines.append(self.t("proxy"))
        return "\n".join(lines)

    def fill_choices(self):
        previous_provider = self.provider_choice.currentData()
        previous_region = self.region.currentData()
        previous_isp = self.isp_choice.currentData()
        for choice in (self.provider_choice, self.region, self.isp_choice):
            choice.blockSignals(True)
            choice.clear()
        self.provider_choice.addItem(self.t("omit_provider"), "")
        if self.collector and self.collector.network.provider:
            self.provider_choice.addItem(f"{self.t('lookup_provider')}  {self.collector.network.provider}", "lookup")
        self.provider_choice.addItem(self.t("manual_provider"), "self-reported")
        self.region.addItem(self.t("omit_region"), "")
        for key in REGIONS:
            self.region.addItem(self.t(key), key)
        for key, item in sorted(networks.catalog()["provinces"].items(), key=lambda row: row[1][self.lang]):
            self.region.addItem(item[self.lang] + " · " + key.upper(), key)
        self.isp_choice.addItem(self.t("omit_provider"), "")
        for key, item in sorted(networks.catalog()["providers"].items(), key=lambda row: row[1][self.lang]):
            self.isp_choice.addItem(item[self.lang], key)
        for choice, previous in ((self.provider_choice, previous_provider), (self.region, previous_region),
                                 (self.isp_choice, previous_isp)):
            choice.setCurrentIndex(max(0, choice.findData(previous)))
            choice.blockSignals(False)

    def update_start(self, *_):
        can_run = bool(self.profile.checks) and not self.proxy
        self.use_lookup.setVisible(can_run and self.profile.verification is not None)
        self.online_button.setVisible(can_run)
        self.online_button.setEnabled(can_run and self.consent.isChecked())
        self.offline_button.setEnabled(self.consent.isChecked())

    def begin(self, online, *_):
        if not self.consent.isChecked() or self.worker is not None:
            return
        if online and (self.proxy or not self.profile.checks):
            return
        self.start_notice.setVisible(False)
        self.collector = Collector(self.profile)
        verify = online and self.profile.verification and self.use_lookup.isChecked()
        self.begin_work("verify" if verify else "collect", online)

    def begin_work(self, task, online):
        self.current_progress = None
        self.stop_button.setEnabled(True)
        self.pages.setCurrentIndex(1)
        self.worker = Work(self.collector, task, online, self)
        self.worker.progress.connect(self.update_progress)
        self.worker.finished.connect(self.work_done)
        self.update_progress()
        self.worker.start()
        self.stop_button.setFocus()

    def update_progress(self, check=None, kind=None):
        if check and kind:
            self.current_progress = (check, kind)
        if self.worker is None:
            return
        self.work_title.setText(self.t("verifying" if self.worker.task == "verify" else "working"))
        detail = ""
        if self.collector.cancelled.is_set():
            detail = self.t("stopping")
        elif self.current_progress:
            service, kind = self.current_progress
            detail = f"{self.t(service)} · {self.t(kind)}"
        self.work_caption.setText(detail)

    def stop(self):
        if self.worker is not None:
            self.collector.cancelled.set()
            self.stop_button.setEnabled(False)
            self.update_progress()

    def work_done(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()
        if self.closing:
            self.close()
            return
        if worker.task == "packets":
            self.capture_summary = worker.result
            self.preview()
            if worker.result is None:
                self.notice.setText(self.t("capture_unavailable"))
            return
        if worker.result is None:
            self.reset()
            self.start_notice.setText(self.t("run_error"))
            self.start_notice.show()
            return
        if worker.task == "verify":
            online = not self.collector.cancelled.is_set()
            if online and worker.result.status == "unavailable":
                dialog = QMessageBox(self)
                dialog.setWindowTitle(self.t("lookup"))
                dialog.setText(self.t("verify_unavailable"))
                offline = dialog.addButton(self.t("continue_offline"), QMessageBox.ButtonRole.RejectRole)
                online_choice = dialog.addButton(self.t("continue_online"), QMessageBox.ButtonRole.AcceptRole)
                dialog.setDefaultButton(offline)
                dialog.exec()
                online = dialog.clickedButton() is online_choice
            self.begin_work("collect", online)
        else:
            self.report = worker.result
            self.fill_choices()
            self.preview()
            self.pages.setCurrentIndex(2)
            self.json_view.setFocus()

    def preview(self, *_):
        if self.report is None:
            return
        source = self.provider_choice.currentData()
        self.provider_input.setVisible(source == "self-reported")
        self.verification.setText(f"{self.t('network_status')}  {self.t(self.report['verification'])}")
        attempts = self.report["attempts"]
        ran = sum(item["outcome"] != "not-run" for item in attempts)
        ok = sum(item["outcome"] == "ok" for item in attempts)
        self.report_counts.setText(
            self.t("report_counts").format(ran=ran, ok=ok, skipped=len(attempts) - ran)
        )
        provider, observed = "", ""
        if source == "lookup":
            observed = self.collector.network.provider
        elif source == "self-reported":
            provider = self.provider_input.text()
        notice = ""
        place = self.region.currentData() or ""
        try:
            self.export = optional_fields(self.report, provider=provider, source=source,
                                          region=place if place in REGIONS else "",
                                          province=place if place.startswith("ir-") else "",
                                          reported_isp=self.isp_choice.currentData() or "",
                                          observed_asn=observed, packet_summary=self.capture_summary)
            preview = report_json(self.export)
        except ValueError:
            self.export = None
            notice = self.t("invalid_provider")
        if self.export is not None:
            if self.json_view.toPlainText() != preview:
                self.json_view.setPlainText(preview)
        self.notice.setText(notice)
        self.capture_add.setVisible(self.report["mode"] == "online")
        self.capture_add.setEnabled(self.worker is None)
        self.capture_remove.setVisible(self.capture_summary is not None)
        self.restart.setEnabled(self.worker is None)
        self.save.setEnabled(self.export is not None and self.worker is None)

    def add_capture(self):
        if self.worker is not None:
            return
        source, _ = QFileDialog.getOpenFileName(self, self.t("capture_add"), "",
                                                "Packet captures (*.pcap *.pcapng *.cap)")
        if source:
            self.worker = Work(self.collector, "packets", Path(source), self)
            self.worker.finished.connect(self.work_done)
            self.preview()
            self.worker.start()

    def remove_capture(self):
        self.capture_summary = None
        self.preview()

    def save_zip(self):
        if self.export is None:
            return
        destination, _ = QFileDialog.getSaveFileName(
            self, self.t("save"), "filtering-report.zip", "ZIP (*.zip)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not destination:
            return
        path = Path(destination)
        if path.suffix.lower() != ".zip":
            path = path.with_name(path.name + ".zip")
        try:
            save_report(self.export, path)
        except (OSError, ValueError):
            self.notice.setText(self.t("save_error"))
        else:
            self.notice.setText(self.t("saved"))

    def reset(self):
        if self.worker is not None:
            return
        self.collector = self.report = self.export = None
        self.capture_summary = None
        self.provider_input.clear()
        self.provider_choice.setCurrentIndex(0)
        self.region.setCurrentIndex(0)
        self.isp_choice.setCurrentIndex(0)
        self.json_view.clear()
        self.consent.setChecked(False)
        self.use_lookup.setChecked(False)
        self.start_notice.setVisible(False)
        self.pages.setCurrentIndex(0)

    def closeEvent(self, event):
        if self.worker is not None:
            self.closing = True
            self.stop()
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    try:
        profile = load_profile()
    except (OSError, ValueError):
        lang = default_language()
        QMessageBox.critical(None, translate(lang, "title"), translate(lang, "profile_error"))
        return 1
    window = Window(profile)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
