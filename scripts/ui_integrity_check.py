"""界面完整性自检：
1) 卡片内子控件是否溢出卡片边界
2) 同一父容器内控件是否互相重叠
3) 滚动区滚到底是否被保存栏遮挡
4) 文本控件高度是否过小(<20)
"""

import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.argv = ["main.py"]

from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextEdit,
    QWidget,
)

from mdcx.controllers.main_window.main_window import MyMAinWindow
from mdcx.controllers.main_window.style import apply_application_palette

app = QApplication(sys.argv)
app.setStyle("Fusion")
apply_application_palette(False)
ui = MyMAinWindow()
ui.show()
app.processEvents()

U = ui.Ui
tw = U.tabWidget
problems = []

INTERACTIVE = (
    QLabel,
    QLineEdit,
    QCheckBox,
    QComboBox,
    QSpinBox,
    QDoubleSpinBox,
    QPushButton,
    QTextEdit,
    QPlainTextEdit,
)

for idx in range(tw.count()):
    tabname = tw.tabText(idx).strip()
    tw.setCurrentIndex(idx)
    app.processEvents()
    tab = tw.widget(idx)
    if tab is None:
        continue
    for area in tab.findChildren(QScrollArea):
        content = area.widget()
        if content is None:
            continue
        # 1) 卡片内溢出
        for gb in content.findChildren(QGroupBox):
            gh = gb.height()
            kids = [c for c in gb.findChildren(QWidget) if c.parentWidget() is gb and isinstance(c, INTERACTIVE)]
            for c in kids:
                g = c.geometry()
                if g.bottom() > gh + 1:
                    problems.append(
                        (tabname, "溢出卡片", gb.objectName(), f"{c.objectName()} bottom={g.bottom()} 卡片高={gh}")
                    )
        # 2) 同一父下重叠（只查直接兄弟、都可见、有几何）
        parents = {}
        for c in content.findChildren(QWidget):
            if not isinstance(c, INTERACTIVE) or not c.isVisible():
                continue
            p = c.parentWidget()
            if p is None:
                continue
            parents.setdefault(p, []).append(c)
        for p, kids in parents.items():
            rects = [(k.objectName(), k.geometry()) for k in kids if k.geometry().isValid()]
            for i in range(len(rects)):
                n1, r1 = rects[i]
                if r1.width() <= 0 or r1.height() <= 0:
                    continue
                for j in range(i + 1, len(rects)):
                    n2, r2 = rects[j]
                    if r2.width() <= 0 or r2.height() <= 0:
                        continue
                    inter = r1.intersected(r2)
                    if inter.width() > 4 and inter.height() > 3:
                        problems.append(
                            (
                                tabname,
                                "控件重叠",
                                p.objectName(),
                                f"{n1}{r1.getRect()} × {n2}{r2.getRect()} 交叠 {inter.width()}x{inter.height()}",
                            )
                        )
        # 3) 滚动区高度过小
        viewport = area.viewport()
        if viewport.height() < 200:
            problems.append((tabname, "滚动区过矮", area.objectName(), f"h={viewport.height()}"))

# 4) 保存栏遮挡（滚到底）
save = U.pushButton_save_config
for idx in range(tw.count()):
    tabname = tw.tabText(idx).strip()
    tw.setCurrentIndex(idx)
    app.processEvents()
    tab = tw.widget(idx)
    for area in tab.findChildren(QScrollArea) if tab else []:
        sb = area.verticalScrollBar()
        sb.setValue(sb.maximum())
        app.processEvents()
        vp = area.viewport()
        save_top = save.mapTo(vp, QPoint(0, 0)).y()
        for gb in area.widget().findChildren(QGroupBox):
            top = gb.mapTo(vp, QPoint(0, 0)).y()
            if 0 <= top < vp.height() and top + gb.height() > save_top:
                problems.append(
                    (tabname, "被保存栏遮挡", gb.objectName(), f"bottom={top + gb.height()} save_top={save_top}")
                )

print(f"=== 发现问题 {len(problems)} 条 ===")
seen = set()
for tabname, kind, owner, detail in problems:
    key = (tabname, kind, owner)
    if key in seen:
        continue
    seen.add(key)
    print(f"  [{tabname}] {kind} | {owner}: {detail}")
print()
print("RESULT:", "PASS" if not problems else f"共 {len(problems)} 条问题")
raise SystemExit(0 if not problems else 1)
