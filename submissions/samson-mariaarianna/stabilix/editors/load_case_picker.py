"""Category menus for load-case selectors while retaining their case IDs."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QMenu

from core.load_system import PRIMARY_LOAD_GROUPS, case_group

CATEGORY_ROLE = Qt.ItemDataRole.UserRole + 1
GROUP_ORDER = (*PRIMARY_LOAD_GROUPS, "Unclassified", "Load combinations")


class LoadCasePicker(QComboBox):
    """Keep the regular combo-box item model and organize its popup by category."""

    def add_case(self, case):
        self.addItem(case.name, case.id)
        self.setItemData(self.count() - 1, case_group(case), CATEGORY_ROLE)

    def showPopup(self):
        groups = {}
        for index in range(self.count()):
            groups.setdefault(self.itemData(index, CATEGORY_ROLE), []).append(index)
        if not any(groups):
            super().showPopup()
            return

        menu = QMenu(self)
        for group in (None, *GROUP_ORDER):
            if group not in groups:
                continue
            indices = groups[group]
            category = [i for i in indices if self.itemData(i) == ("category", group)]
            target = menu.addMenu(group) if group and not category else menu
            for index in category or indices:
                action = target.addAction(self.itemIcon(index), self.itemText(index).replace("&", "&&"))
                action.setData(self.itemData(index))
                action.setCheckable(True)
                action.setChecked(index == self.currentIndex())
        selected = menu.exec(self.mapToGlobal(self.rect().bottomLeft()))
        data = selected.data() if selected is not None else None
        menu.deleteLater()
        self.hidePopup()
        if selected is not None:
            for index in range(self.count()):
                if self.itemData(index) == data:
                    self.setCurrentIndex(index)
                    self.activated.emit(index)
                    break
