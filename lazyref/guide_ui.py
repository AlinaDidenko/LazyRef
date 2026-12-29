"""Quick start for the startup dialog and the Settings window."""

from pathlib import PureWindowsPath

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QHBoxLayout, QLineEdit, QMessageBox,
                               QRadioButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from .i18n import LANGUAGES
from .paths import PROGRAM_DIR, interpreter_path
from .ui_text import UiText, plain_label


PEXAFY_KEYS = "https://pexafy.com/dashboard/api-keys/create/"


class GuideDialog(QDialog):
    language_changed = Signal(str)

    def __init__(self, language, parent=None, *, startup=False):
        super().__init__(parent)
        tr = self.ui_text = UiText(language)
        tr.set(self, "setWindowTitle", "Інструкція LazyRef")
        self.setMinimumSize(470, 360)
        available = self.screen().availableGeometry()
        self.resize(min(690, available.width() - 40),
                    min(670 if startup else 630, available.height() - 70))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)
        layout.addWidget(tr.label("Як користуватися LazyRef", "title", True))
        if startup:
            languages = QHBoxLayout()
            languages.addWidget(tr.label("Мова інтерфейсу", "muted"))
            for code, name in LANGUAGES.items():
                choice = QRadioButton(name, self)
                choice.setChecked(code == language)
                choice.clicked.connect(lambda _checked, code=code: self.change_language(code))
                languages.addWidget(choice)
            languages.addStretch()
            layout.addLayout(languages)
        self.tabs = QTabWidget()
        self._start_content(self._page("Перший пошук"))
        self._sources_content(self._page("Джерела й ключі API"))
        layout.addWidget(self.tabs, 1)
        footer = QHBoxLayout()
        self.dont_show_again = QCheckBox() if startup else None
        if self.dont_show_again is not None:
            tr.set(self.dont_show_again, "setText", "Не показувати більше")
            footer.addWidget(self.dont_show_again)
        footer.addStretch()
        close = tr.button("Зрозуміло" if startup else "Закрити")
        close.setObjectName("primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        layout.addLayout(footer)

    def _page(self, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(2, 14, 14, 4)
        body.setSpacing(8)
        scroll.setWidget(content)
        index = self.tabs.addTab(scroll, "")
        self.ui_text.set(self.tabs, "setTabText", title, index)
        return body

    def _start_content(self, body):
        tr = self.ui_text
        body.addWidget(tr.label(
            "Перед першим пошуком", "section", True))
        body.addWidget(tr.label(
            "Потрібні інтернет і Codex CLI. Відкрий PowerShell, перевір команду codex --version і виконай codex "
            "login. Після встановлення закрий та знову відкрий LazyRef. Якщо потрібно, вкажи шлях до codex.exe "
            "у «Налаштування → Основне → Додаткові налаштування».", "", True))
        self.cli_button = self._link(body, "Як встановити Codex CLI для Windows ↗",
                                     QUrl("https://developers.openai.com/codex/cli/"))
        body.addWidget(tr.label(
            "Для першого пошуку ключі фотокаталогів не потрібні. Залиш «Codex · API вимкнено». Додаткові "
            "джерела можна налаштувати на вкладці «Джерела й ключі API».", "", True))
        body.addWidget(tr.label(
            "Опис і вибраний зразок можуть передаватися моделі, а пошукові запити — зовнішнім сервісам. "
            "Використовуй лише матеріали, якими можна ділитися.", "muted", True))
        for heading, instructions in (
            ("За описом",
             "Почни з опису, наприклад «Людина сидить навпочіпки, видно все тіло, ракурс збоку». Обери 6 фото й "
             "натисни «Знайти референси» або Ctrl+Enter."),
            ("За зображенням",
             "Перетягни фото у вікно або натисни «З комп’ютера». За бажанням уточни, що важливо, наприклад "
             "«положення рук», і натисни «Знайти референси». У галереї збережеться копія."),
            ("За ШІ-зразком",
             "Опиши позу й натисни «Створити ШІ-варіанти». Якщо генерація доступна, під потрібним зразком вибери "
             "«Шукати фото з цією позою». Зразки зберігаються окремо від знайдених фото."),
            ("Що обов’язково має збігатися",
             "«Усі деталі» враховує весь опис. «Поза й ракурс» допускає інший одяг і фон. У «Власних "
             "пріоритетах» підтвердь хоча б одну обов’язкову умову."),
            ("Добірка",
             "«Більше варіантів» показує також часткові збіги. Якщо обрано 6 фото, можна побачити до 18. «Точна "
             "поза» залишає до 6 близьких збігів. Коли перемикач є над готовою добіркою, зміна режиму не "
             "запускає новий пошук."),
            ("Тільки нові фото",
             "Для того самого опису й зразка в одній папці програма пам’ятає видані фото навіть після перезапуску. "
             "Папку можна змінити в «Налаштування → Основне». Кеш і пам’ять повторів працюють окремо."),
            ("Модель пошуку й рівень міркування",
             "Натисни кнопку з назвою моделі над галереєю. Модель ШІ-зразків можна змінити окремо в режимі «За ШІ-зразком»."),
            ("Як порівняти позу",
             "У широкому пошуку з одночасним відбором поза порівнюється локально у фоні. "
             "Для перегляду відкрий «Порівняти» й увімкни «Показати позу». Стрілки перемикають фото."),
            ("Захист від витрат API",
             "Вхід у Codex і доступ через окремий ключ API — різні налаштування. Сам ключ не вмикає API. "
             "Програма не перевіряє твій баланс. Якщо є сумніви щодо оплати, залиш «Codex · API вимкнено»."),
            ("Попередні результати",
             "Перші збіги можна відкрити, поки пошук триває. Нові кадри можуть змінити добірку й порядок фото. "
             "Після завершення пошуку можна додати фото до обраного або обрізати його."),
            ("Як оцінити результати",
             "Увімкни «Перевірку джерела», якщо важливе походження фото. Це додаткова перевірка, яка не гарантує "
             "автентичності. Кількість збігів залежить від запиту та фільтрів."),
            ("Де збережено фото",
             "Вибери «Відкрити папку» або «Папка» у вузькому вікні. У sources.csv є посилання на джерела, а в "
             "partial — часткові збіги, якщо вони є. Попередні добірки відкриваються в «Галереях»."),
            ("Якщо пошук перервався",
             "Натисни «Зупинити пошук» і дочекайся завершення. Якщо частина фото ще потребує перевірки або "
             "збереження, відкрий «Незавершені добірки». Повторне збереження вже оцінених фото не потребує "
             "виклику моделі."),
        ):
            body.addSpacing(6)
            body.addWidget(tr.label(heading, "section", True))
            body.addWidget(tr.label(instructions, wrap=True))
        body.addWidget(tr.label(
            "Повернутися до інструкції можна через «Налаштування → Відкрити інструкцію».", "muted", True))
        body.addStretch()

    def _sources_content(self, body):
        tr = self.ui_text

        def section(title):
            body.addSpacing(6)
            body.addWidget(tr.label(title, "section", True))

        def paragraph(text, style=""):
            body.addWidget(tr.label(text, style, True))

        paragraph("Відкрий «Налаштування → Джерела», увімкни потрібні каталоги й натисни «Зберегти».")
        section("Що працює без ключів")
        paragraph("«Відкриті фотокаталоги» додають Wikimedia Commons і Openverse. Без реєстрації в Openverse діє нижчий "
                  "ліміт запитів.")
        paragraph("У «Музейних колекціях» обери «Архівні фотографії», «Твори мистецтва» або обидві категорії. Art Institute "
                  "of Chicago і The Met не потребують ключів. Обидва музеї й відкриті фотокаталоги отримують лише текст.")
        section("Власні ключі для ширшого пошуку")
        paragraph("Кожен користувач реєструє власні ключі. Для Pexafy ключ обов’язковий. Для Openverse реєстрація потрібна "
                  "лише для вищого ліміту. Можна підключити один сервіс або обидва.")
        paragraph("LazyRef зберігає ключі в диспетчері облікових даних Windows для поточного користувача. Не ділися ключами "
                  "й не вставляй їх в опис пошуку або у файли програми.", "muted")
        section("Як виконати команди нижче")
        paragraph("Відкрий папку програми кнопкою нижче. В адресному рядку Провідника введи powershell і натисни Enter. "
                  "Скопіюй у це вікно команду для обраного сервісу й натисни Enter.")
        self.folder_button = self._link(body, "Відкрити папку програми", QUrl.fromLocalFile(str(PROGRAM_DIR)))
        # A long folder name can make a wrapping label wider than the whole guide.
        self.location = QLineEdit(str(PROGRAM_DIR))
        self.location.setReadOnly(True)
        self.location.setToolTip(str(PROGRAM_DIR))
        tr.set(self.location, "setAccessibleName", "Папка цієї копії LazyRef")
        body.addWidget(self.location)
        python = interpreter_path(PROGRAM_DIR)
        if not (PROGRAM_DIR / python).is_file() or not all(
                (PROGRAM_DIR / "tools" / name).is_file() for name in ("setup_openverse.py", "setup_pexafy.py")):
            paragraph("У цій копії бракує файлів для налаштування ключів. Скористайся повною збіркою LazyRef або вихідним кодом "
                      "із папкою tools.")
            body.addStretch()
            return
        paragraph("Якщо ключ уже збережено, достатньо команди перевірки. Кожен сервіс має власні ліміти. Додаткові джерела "
                  "розширюють вибір, але не гарантують більше збігів.", "muted")
        openverse = rf".\{PureWindowsPath(python)} tools\setup_openverse.py"
        pexafy = rf".\{PureWindowsPath(python)} tools\setup_pexafy.py"
        section("Openverse · вищий ліміт запитів")
        paragraph("1. Один раз виконай команду реєстрації та введи свою електронну адресу. LazyRef збереже дані доступу "
                  "автоматично.")
        self._command(body, openverse + " --register")
        paragraph("2. Перейди за посиланням у листі Openverse. До підтвердження пошти діє анонімний ліміт. Перевір стан "
                  "реєстрації цією командою.")
        self._command(body, openverse)
        paragraph("3. Переконайся, що біля «Openverse email verified» стоїть True. Знову відкрий налаштування, увімкни "
                  "«Відкриті фотокаталоги» й збережи зміни.")
        section("Pexafy · пошук за описом і фото")
        paragraph("1. Виконай команду й дочекайся запиту «Pexafy API key».")
        self._command(body, pexafy + " --save")
        paragraph("2. Увійди в Pexafy або зареєструйся. Вибери «Pexafy API», натисни «Create API Key», потім «Copy key». "
                  "Встав ключ у PowerShell, коли з’явиться запит, і натисни Enter. Символи залишаться прихованими.")
        self.pexafy_button = self._link(body, "Створити ключ на сайті Pexafy ↗", QUrl(PEXAFY_KEYS))
        paragraph("3. Знову відкрий налаштування, увімкни «Пошук у Pexafy» й збережи зміни. Ця команда перевіряє доступ і "
                  "кількість використаних запитів.")
        self._command(body, pexafy)
        paragraph("За замовчуванням Pexafy отримує лише опис. Якщо обрати «лише фото» або «фото й опис» над кнопкою пошуку, "
                  "сервіс отримає зменшену копію зразка без метаданих. Наступний пошук знову почнеться з «лише опис».", "muted")
        body.addStretch()

    def _link(self, body, title, url):
        button = self.ui_text.button(title)
        button.setAutoDefault(False)
        button.setToolTip(url.toDisplayString())
        button.clicked.connect(lambda: self._open(url))
        body.addWidget(button)
        return button

    def _open(self, url):
        if not QDesktopServices.openUrl(url):
            message = self.ui_text("Не вдалося відкрити посилання або папку. Скопіюй адресу й відкрий її вручну.")
            QMessageBox.warning(self, self.windowTitle(), message + "\n\n" + url.toDisplayString())

    def _command(self, body, command):
        # Only the public setup command can reach the clipboard. The secret is
        # entered at the tool's hidden prompt, never into this dialog.
        tr = self.ui_text
        line = QHBoxLayout()
        label = plain_label(command, "command", True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        line.addWidget(label, 1)
        copy = tr.button("Копіювати")
        tr.set(copy, "setAccessibleName", "Копіювати команду · {command}", command=command)
        copy.setObjectName("chip")
        copy.setAutoDefault(False)
        restore = QTimer(copy)
        restore.setSingleShot(True)
        restore.timeout.connect(lambda: tr.set(copy, "setText", "Копіювати"))

        def copy_command():
            QApplication.clipboard().setText(command)
            tr.set(copy, "setText", "Скопійовано")
            restore.start(1600)

        copy.clicked.connect(copy_command)
        line.addWidget(copy)
        body.addLayout(line)

    def change_language(self, language):
        self.ui_text.apply_language(language, self)
        self.language_changed.emit(language)
