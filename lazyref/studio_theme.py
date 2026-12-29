"""Shared dark palette and high-contrast keyboard focus indicators."""
from pathlib import Path

ASSETS = Path(__file__).with_name("ui_assets").as_posix()
STYLE = """
QWidget { background: #10191a; color: #ebf2ed; font-family: 'Segoe UI'; font-size: 14px; }
QMainWindow, QDialog { background: #10191a; }
QLabel { background: transparent; }
QLabel#muted { color: #a4b7b2; }
QFrame#scanStats { background: #192827; border: 1px solid #314644; border-radius: 12px; }
QLabel#scanNumber { font-size: 23px; font-weight: 600; color: #bceba0; }
QLabel#brand { font-size: 23px; font-weight: 700; letter-spacing: -1px; }
QLabel#eyebrow { color: #b7e79e; font-size: 11px; font-weight: 600; letter-spacing: 1.5px; }
QLabel#title { font-size: 24px; font-weight: 600; }
QLabel#panelTitle { font-size: 22px; font-weight: 600; }
QLabel#section { font-size: 15px; font-weight: 600; }
QLabel#subheading { font-size: 15px; font-weight: 600; color: #c3ecac; }
QLabel#fieldLabel { color: #c8d6d1; font-size: 13px; font-weight: 600; }
QLabel#command { font-family: 'Consolas', monospace; font-size: 13px; color: #c7edb5; }
QLabel#time { font-size: 13px; font-weight: 600; color: #c0e8b3; }
QLabel#countPill { background: #223b33; padding: 5px 9px; color: #c5edb2; border-radius: 10px; font-weight: 600; }
QFrame#sidebar { background: #192626; border: 1px solid #2e4140; border-radius: 16px; }
QFrame#noticePanel { background: #1e302d; border: 1px solid #374f48; border-radius: 11px; }
QFrame#home { background: #142021; border: 1px solid #283939; border-radius: 16px; }
QFrame#home[hovered="true"] { border: 2px dashed #b5eb9e; background: #1c302c; }
QWidget#sidebarFields, QWidget#generationRow, QWidget#emptyExamples, QWidget#emptyActions,
QWidget#inputImage, QWidget#inlinePane, QWidget#emptyArt { background: transparent; }
QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background: #101c1d; border: 1px solid #3a504f; border-radius: 8px; padding: 8px 10px;
    selection-background-color: #456b55; selection-color: #ffffff;
}
QLineEdit:hover, QPlainTextEdit:hover, QSpinBox:hover, QComboBox:hover { border-color: #67857d; }
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #b7e79e; }
QSpinBox { padding: 0px 10px; min-height: 34px; font-size: 16px; font-weight: 600; }
QSpinBox QLineEdit { padding: 0px; border: none; background: transparent; }
QComboBox { padding-right: 28px; }
QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: center right; border: none; width: 30px; }
QComboBox::down-arrow { image: url("@ASSETS@/down.svg"); width: 14px; height: 14px; }
QComboBox:disabled, QSpinBox:disabled, QLineEdit:disabled, QPlainTextEdit:disabled { color: #93a6a2; border-color: #2f4240; }
QComboBox QAbstractItemView { background: #203332; border: 1px solid #476360; selection-background-color: #37594b;
                             selection-color: #f0fff1; padding: 5px; outline: 0; }
QComboBox QAbstractItemView::item { min-height: 26px; }
QPushButton { background: #263b38; color: #e3eee8; border: 1px solid #3c544e; border-radius: 8px;
              padding: 8px 13px; font-weight: 600; }
QPushButton:hover { background: #314d45; border-color: #71917b; }
QPushButton:pressed { background: #3d5d4b; }
QPushButton:disabled { color: #7d918b; background: #1e2c2b; border-color: #2b3c38; }
QPushButton:focus { border-color: #b8e9a1; }
QPushButton#primary { background: #bceba0; color: #112217; border: 1px solid #bceba0; font-size: 15px; padding: 12px 14px; }
QPushButton#primary:hover { background: #d3f8ba; border-color: #d3f8ba; }
QPushButton#primary:pressed { background: #a2d28a; }
QPushButton#primary:focus { border: 2px solid #f6ffda; padding: 11px 13px; }
QPushButton#primary:disabled { background: #435b45; color: #d1decc; border-color: #435b45; }
QPushButton#upload { color: #c8efb7; background: #233d32; border-color: #45664e; padding: 10px 18px; }
QPushButton#upload:hover, QPushButton#upload:focus { background: #31503c; border-color: #bceba0; }
QPushButton#ghost { background: transparent; color: #b4c7c1; border: 1px solid transparent; padding: 6px 6px; }
QPushButton#ghost:hover { background: #1f3130; color: #e7f2eb; }
QPushButton#ghost:disabled { color: #748780; }
QPushButton#ghost:focus { border-color: #8daf95; }
QPushButton#navigation { color: #c8d7d2; background: transparent; border: 1px solid transparent; padding: 7px 10px; }
QPushButton#navigation:hover, QPushButton#navigation:focus { color: #f1f8f3; background: #213431; border-color: #39514a; }
QPushButton#navigation:disabled { color: #778982; }
QPushButton#creditRoute { color: #afd0c2; background: #192b29; border: 1px solid #345049; border-radius: 14px;
                          padding: 6px 12px; font-size: 12px; }
QPushButton#creditRoute[armed="true"] { color: #eed1a1; background: #392e22; border-color: #8d744c; }
QPushButton#creditRoute:hover, QPushButton#creditRoute:focus { color: #e6f5eb; border-color: #6f9b85; }
QPushButton#stop { color: #ffcab9; border-color: #735247; background: #372b27; }
QPushButton#stop:hover { background: #5a3730; }
QPushButton#chip, QPushButton#segment { font-size: 13px; font-weight: 400; padding: 6px 11px; border-radius: 13px; }
QPushButton#chip { color: #b8ccc5; background: #1a2a29; border-color: #334844; }
QPushButton#chip:hover, QPushButton#chip:focus { color: #cff2ba; border-color: #71967c; }
QPushButton#segment { background: #1a2929; border-color: #283b39; color: #b4c5c0; }
QPushButton#segment:checked { color: #d2f3c4; border-color: #4a7056; background: #274133; font-weight: 600; }
QPushButton#segment:hover, QPushButton#segment:focus { border-color: #79a685; }
QPushButton#modelSummary { background: #192b29; border: 1px solid #37544b; color: #cbe5d3;
                           padding: 7px 13px; font-size: 13px; border-radius: 14px; }
QPushButton#modelSummary:checked, QPushButton#disclosure:checked { background: #233d33; color: #c9efb3; }
QPushButton#modelSummary:disabled { background: #192625; color: #869c93; }
QFrame#modelPanel { background: #192626; border: 1px solid #324640; border-radius: 11px; }
QPushButton#disclosure { text-align: left; background: #1a2a29; border: 1px solid #344d46; color: #d3e6dc; padding: 10px 12px; }
QPushButton#modelSummary:hover, QPushButton#modelSummary:focus,
QPushButton#disclosure:hover, QPushButton#disclosure:focus { border-color: #9ac890; }
QPushButton#verify { background: #292a23; border-color: #66573c; color: #f1cf9d; text-align: left; }
QPushButton#verify:checked { background: #243d35; border-color: #456a54; color: #c4e7b6; }
QPushButton#verify:hover, QPushButton#verify:focus { border-color: #abcb9e; }
QFrame#card { background: #192626; border: 1px solid #304341; border-radius: 13px; }
QFrame#card:hover { border-color: #577168; }
QLabel#photoSurface { background: #0c1516; border-radius: 9px; }
QLabel#photoSurface:focus { border: 2px solid #b7e79e; }
QLabel#badge { background: #2a4432; color: #cef0b6; border-radius: 6px; padding: 4px 8px; font-size: 12px; }
QLabel#previewBanner { background: #243b31; color: #cff0bc; border-radius: 8px; padding: 7px 10px; font-size: 13px; }
QLabel#approx { background: #423725; color: #f0cf9d; border-radius: 6px; padding: 4px 8px; font-size: 12px; }
QLabel#unverified { color: #e9c38b; font-size: 12px; }
QLabel#dimensions { font-size: 12px; color: #a8bdb6; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 1px 2px; }
QScrollBar::handle:vertical { background: #435e58; border-radius: 3px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: #68887c; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QProgressBar { border: none; background: #263937; border-radius: 3px; height: 6px; }
QProgressBar::chunk { background: #b9ea9f; border-radius: 3px; }
QCheckBox, QRadioButton { spacing: 8px; background: transparent; }
QCheckBox::indicator { width: 17px; height: 17px; border: 1px solid #6c837b; border-radius: 4px; background: #11211c; }
QRadioButton::indicator { width: 14px; height: 14px; border: 1px solid #6c837b; border-radius: 8px; background: #11211c; }
QCheckBox::indicator:checked { image: url("@ASSETS@/check.svg"); background: #b8e5a0; border-color: #b8e5a0; }
QRadioButton::indicator:checked { background: #bceba0; border: 3px solid #486b46; width: 10px; height: 10px; }
QCheckBox:disabled, QRadioButton:disabled { color: #839790; }
QToolTip { color: #eef4e9; background: #233431; border: 1px solid #5b7c66; padding: 7px; }
QMenu { background: #1d302d; border: 1px solid #526b61; padding: 5px; }
QMenu::item { padding: 8px 20px; }
QMenu::item:selected { background: #3b5a4b; }
QTabWidget::pane { border: none; }
QTabBar::tab { background: #1b2b29; padding: 10px 17px; border-bottom: 2px solid #314642; }
QTabBar::tab:selected { color: #cef0b6; border-bottom: 2px solid #b8e5a0; }
""".replace("@ASSETS@", ASSETS)
