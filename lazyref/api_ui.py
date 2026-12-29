"""One-time or remembered API access. No billing actions in the UI."""

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QDialog, QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from . import api_access
from .ui_text import text_for
from .studio_art import decorate

GRANTS_URL = "https://platform.openai.com/settings/organization/billing/credit-grants"
BILLING_URL = "https://platform.openai.com/settings/organization/billing/overview"


class CreditDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        tr = self.ui_text = text_for(parent)
        self.permission = None
        self.setWindowTitle(tr("Використання API"))
        self.setMinimumWidth(505)
        self.resize(570, 575)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(10)
        layout.addWidget(tr.label("ВИКОРИСТАННЯ КРЕДИТІВ", "eyebrow"))
        layout.addWidget(tr.label("Спочатку API, потім Codex", "panelTitle", True))
        layout.addWidget(tr.label(
            "За замовчуванням працює Codex через вхід у ChatGPT. "
            "LazyRef не купує кредити й не змінює платіжних налаштувань.", "muted", True))
        info = QFrame()
        info.setObjectName("noticePanel")
        box = QVBoxLayout(info)
        box.setContentsMargins(15, 13, 15, 13)
        box.setSpacing(7)
        self._initial_binding = api_access.current_binding()
        available = bool(self._initial_binding)
        self.state = tr.label("Локальний ключ знайдено" if available else "Локальний ключ недоступний",
                              "subheading", True)
        box.addWidget(self.state)
        box.addWidget(tr.label(
            "Ключ не обмежує витрати пільговими кредитами. Якщо підключено оплату, "
            "OpenAI може списати кошти автоматично."
            if available else
            "Для цієї функції потрібен OPENAI_API_KEY у локальному файлі .env.local. "
            "Без нього пошук працює через Codex.", "", True))
        layout.addWidget(info)
        links = QHBoxLayout()
        for title, url in (("Баланс API", GRANTS_URL), ("Умови оплати", BILLING_URL)):
            btn = tr.button(title)
            btn.setObjectName("ghost")
            decorate(btn, "link", size=15)
            btn.setAutoDefault(False)
            btn.clicked.connect(lambda checked=False, target=url: QDesktopServices.openUrl(QUrl(target)))
            links.addWidget(btn)
        links.addStretch()
        layout.addLayout(links)
        layout.addWidget(tr.label(
            "Сумісні запити починатимуться з API. Якщо ліміт вичерпано, програма може "
            "продовжити через Codex. Одна дія може включати кілька запитів.", "muted", True))
        self.confirm = QCheckBox(tr("Підтверджую, що доступні лише пільгові кредити"))
        self.confirm.setEnabled(available)
        self.confirm.setChecked(False)
        layout.addWidget(self.confirm)
        layout.addWidget(tr.label(
            "У цій організації API немає платіжного засобу, куплених кредитів, оплати за використання "
            "чи автопоповнення.", "muted", True))
        self.remember = QCheckBox(tr("Запам’ятати вибір після перезапуску"))
        self.remember.setEnabled(available)
        layout.addWidget(self.remember)
        layout.addWidget(tr.label(
            "Лише для цього ключа. Щоб вимкнути, натисни «API → Codex».",
            "muted", True))
        layout.addStretch()
        buttons = QHBoxLayout()
        self.lock = tr.button("Лише Codex")
        self.lock.setDefault(True)
        self.lock.clicked.connect(self._use_codex)
        buttons.addWidget(self.lock)
        self.arm = tr.button("Дозволити на один запуск")
        self.arm.setObjectName("primary")
        self.arm.setAutoDefault(False)
        self.arm.setEnabled(False)
        self.remember.toggled.connect(self._update_action)
        self.confirm.toggled.connect(self.arm.setEnabled)
        self.arm.clicked.connect(self._allow)
        buttons.addWidget(self.arm)
        layout.addLayout(buttons)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
        self.lock.setDefault(True)
        self.lock.setFocus()

    def _update_action(self, remember):
        self.ui_text.set(self.arm, "setText", "Зберегти режим" if remember else "Дозволити на один запуск")

    def _use_codex(self):
        self.permission = None
        self.accept()

    def _allow(self):
        if not self.confirm.isEnabled() or not self.confirm.isChecked():
            return
        permission = api_access.GrantConfirmation(grant_only_confirmed=True)
        if permission.ready and permission.binding == self._initial_binding:
            self.permission = permission
            self.accept()
        else:
            self.confirm.setChecked(False)
            self.confirm.setEnabled(False)
            self.remember.setEnabled(False)
            self.state.setText(self.ui_text("Ключ змінився або недоступний. Відкрий це вікно ще раз."))
