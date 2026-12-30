"""Tiny dictionary-based UI translation and theme preference.

English source strings are the keys. Preferences live in cookies (``lang``, ``theme``) so they
survive logout and need no server-side state.
"""
from __future__ import annotations

from flask import current_app, g, request

from .dates import FORMAT_KEY

LANGUAGES = {"ru": "Русский", "en": "English"}
DEFAULT_LANG = "ru"
THEMES = ("dark", "light")
DEFAULT_THEME = "dark"


def current_lang() -> str:
    if "lang" not in g:
        lang = request.cookies.get("lang", DEFAULT_LANG)
        g.lang = lang if lang in LANGUAGES else DEFAULT_LANG
    return g.lang


def prefer_native() -> bool:
    """Show native-spelling names first when the UI is in Russian."""
    return current_lang() == "ru"


def display_settings() -> dict:
    """The tree's display settings (settings.json), read once per request."""
    if "settings" not in g:
        g.settings = current_app.extensions["storage"].load_settings()
    return g.settings


def date_words() -> dict | None:
    """Month/qualifier words and the date format for dates.display() (None = English words, text format)."""
    words = DATE_WORDS.get(current_lang())
    if display_settings()["date_format"] == "iso":
        words = {**(words or {}), FORMAT_KEY: "iso"}
    return words


def current_theme() -> str:
    theme = request.cookies.get("theme", DEFAULT_THEME)
    return theme if theme in THEMES else DEFAULT_THEME


# English source strings that carry a disambiguating suffix and need it stripped.
ENGLISH_FORMS = {"living (female)": "living", "deceased (female)": "deceased", "Living (male)": "Living", "Living (female)": "Living",
                 "Deceased (male)": "Deceased", "Deceased (female)": "Deceased"}
# person status -> (neutral, male, female) source strings
STATUS_FORMS = {"living": ("Living", "Living (male)", "Living (female)"),
                "deceased": ("Deceased", "Deceased (male)", "Deceased (female)"),
                "unknown": ("Unknown", "Unknown", "Unknown")}


def _(text: str, **kw) -> str:
    """Translate ``text`` into the current language, then apply str.format with ``kw``."""
    out = TRANSLATIONS.get(current_lang(), {}).get(text, text)
    if out is text:
        out = ENGLISH_FORMS.get(text, text)
    return out.format(**kw) if kw else out


def living_label(sex: str) -> str:
    """'living' agreed with the person's sex where the language needs it (Russian: жив/жива)."""
    return _("living (female)") if sex == "F" else _("living")


def deceased_label(sex: str) -> str:
    """'deceased' agreed with the person's sex (Russian: умер/умерла)."""
    return _("deceased (female)") if sex == "F" else _("deceased")


def status_label(status: str, sex: str) -> str:
    """Person status agreed with sex where the language needs it (Russian: жив/жива, умер/умерла)."""
    neutral, male, female = STATUS_FORMS[status]
    return _(male) if sex == "M" else _(female) if sex == "F" else _(neutral)


def _n(singular: str, plural: str, n: int) -> str:
    """Count-aware noun: returns e.g. '3 people' / '3 человека'."""
    lang = current_lang()
    if lang == "ru":
        forms = PLURALS_RU.get(plural)
        if forms:
            return f"{n} {forms[_ru_form(n)]}"
    return f"{n} {singular if n == 1 else plural}"


def _ru_form(n: int) -> int:
    n = abs(n) % 100
    if 11 <= n <= 19:
        return 2
    n %= 10
    if n == 1:
        return 0
    if 2 <= n <= 4:
        return 1
    return 2


DATE_WORDS = {"ru": {
    "January": "января", "February": "февраля", "March": "марта", "April": "апреля", "May": "мая", "June": "июня",
    "July": "июля", "August": "августа", "September": "сентября", "October": "октября", "November": "ноября",
    "December": "декабря", "BC": "до н. э.", "about": "ок.", "calculated": "вычисл.", "estimated": "оценочно",
    "before": "до", "after": "после", "between": "между", "and": "и", "from": "с", "to": "по", "(unnamed)": "(имя неизвестно)",
}}

# (one, few, many)
PLURALS_RU = {
    "people": ("человек", "человека", "человек"),
    "families": ("семья", "семьи", "семей"),
    "media files": ("медиафайл", "медиафайла", "медиафайлов"),
    "media records": ("медиазапись", "медиазаписи", "медиазаписей"),
    "warnings": ("предупреждение", "предупреждения", "предупреждений"),
    "data errors": ("ошибка данных", "ошибки данных", "ошибок данных"),
    "errors": ("ошибка", "ошибки", "ошибок"),
    "lines": ("строка", "строки", "строк"),
    "events": ("событие", "события", "событий"),
    "unknown records": ("неизвестная запись", "неизвестные записи", "неизвестных записей"),
}

TRANSLATIONS: dict[str, dict[str, str]] = {"ru": {
    # base / navigation
    "Tree": "Дерево", "People": "Люди", "Data": "Данные", "Import": "Импорт", "Export": "Экспорт", "More actions": "Ещё действия",
    "Settings": "Настройки", "Main": "Основное",
    "Search people": "Поиск людей", "Search people…": "Поиск людей…", "Sign out": "Выйти",
    "Private family archive · runs entirely on your own hardware": "Частный семейный архив · работает только на вашем оборудовании",
    "Dark theme": "Тёмная тема", "Light theme": "Светлая тема", "Language": "Язык",
    # login
    "Sign in": "Вход", "Private family archive": "Частный семейный архив",
    "Sign in to open the register.": "Войдите, чтобы открыть реестр.",
    "Username": "Имя пользователя", "Password": "Пароль",
    "Invalid username or password.": "Неверное имя пользователя или пароль.",
    "Close myGenTree": "Закрыть myGenTree", "Dismiss": "Закрыть", "Uploading…": "Загрузка…",
    "This file is larger than the upload limit of {mb} MB.": "Файл больше допустимого размера загрузки ({mb} МБ).",
    "Did you mean …?": "Возможно, вы имели в виду …?", "This looks like someone already in the tree.": "Похоже, этот человек уже есть в дереве.",
    "No, create a new person": "Нет, создать нового человека", "Create anyway": "Всё равно создать",
    "Files and more": "Файлы и другое",
    "Restored {people} people and {families} unions from JSON.": "Восстановлено из JSON: {people} чел., {families} союзов.",
    "Restored {people} people, {families} unions and {media} media files.": "Восстановлено: {people} чел., {families} союзов, {media} медиафайлов.",
    "Pulled {people} people, {families} unions and {media} files from the data repository.": "Загружено из репозитория данных: {people} чел., {families} союзов, {media} файлов.",
    "For every field that differs, choose the version to keep or edit the merged value. Other events, alternative names and unions are combined automatically. A backup is written first.": "Для каждого различающегося поля выберите, какую версию оставить, или исправьте итоговое значение. Остальные события, другие имена и союзы объединяются автоматически. Сначала будет сохранена резервная копия.",
    "This removes the person and their links in {n} unions. Events, notes and media attached to the person are deleted too.": "Будут удалены человек и его связи в союзах ({n}). События, заметки и медиа этого человека также удаляются.",
    "That union does not belong to this person.": "Этот союз не относится к данному человеку.",
    "Union saved.": "Союз сохранён.",
    "Union deleted; the people in it were kept.": "Союз удалён; люди сохранены.",
    "Delete this union?": "Удалить этот союз?",
    "Unlinked from the union.": "Отвязано от союза.",
    "union": "союз",
    "Undo": "Отменить", "Undone: {action}": "Отменено: {action}",
    "This can no longer be undone.": "Это действие уже нельзя отменить.",
    "This can no longer be undone: the tree has been changed since.": "Это действие уже нельзя отменить: после него дерево изменилось.",
    "Move these children into the chosen union and remove this one?": "Перенести этих детей в выбранный союз и удалить этот?",
    "myGenTree is closed": "myGenTree закрыт",
    "You can close this browser tab. To open the family tree again, start myGenTree.":
        "Эту вкладку браузера можно закрыть. Чтобы снова открыть древо, запустите myGenTree.",
    "Too many failed sign-in attempts. Try again in a few minutes.": "Слишком много неудачных попыток входа. Повторите через несколько минут.",
    "Enter the current 2-step verification code of your NAS account.":
        "Введите текущий код двухэтапной проверки вашей учётной записи NAS.",
    "2-step verification code (if enabled for your NAS account)":
        "Код двухэтапной проверки (если включена для учётной записи NAS)",
    "You have been signed out.": "Вы вышли из системы.",
    "Invalid or missing CSRF token. Reload the page and try again.": "Неверный или отсутствующий CSRF-токен. Обновите страницу и попробуйте снова.",
    # dashboard
    "Register overview": "Обзор реестра",
    "no validation issues": "ошибок проверки нет",
    "Add a person": "Добавить человека", "Open tree": "Открыть дерево", "Import GEDCOM": "Импорт GEDCOM",
    "The register is empty": "Реестр пуст",
    "Start by adding a person, importing a GEDCOM file, or loading the fictional sample tree from": "Начните с добавления человека, импорта файла GEDCOM или загрузки вымышленного примера дерева в разделе",
    "Surnames": "Фамилии",
    # people list
    "of": "из", "Search": "Поиск", "Search by any name…": "Поиск по любому имени…",
    "Filters": "Фильтры", "Living people": "Живые", "Deceased people": "Умершие", "No dates": "Без дат",
    "No portrait": "Без портрета", "No parents": "Без родителей", "Pages": "Страницы", "Previous": "Назад",
    "Next": "Далее", "Show all": "Показать всех", "Show pages": "Показать по страницам",
    "Page {page} of {pages}": "Страница {page} из {pages}",
    "Clear": "Сбросить", "Name": "Имя", "Sex": "Пол", "Born": "Родился", "Died": "Умер",
    "tree": "дерево", "edit": "изменить", "delete": "удалить", "living": "жив", "living (female)": "жива", "deceased": "умер", "deceased (female)": "умерла",
    "No people match": "Никто не найден",
    # person profile
    "Person": "Человек", "also": "также", "Show in tree": "Показать в дереве",
    "Edit": "Изменить", "Delete": "Удалить", "Events": "События", "Notes": "Заметки",
    "No events recorded.": "События не записаны.", "Media": "Медиа",
    "Remove": "Убрать", "File": "Файл", "Title": "Название", "optional": "необязательно", "Attach": "Прикрепить",
    "GEDCOM details": "Сведения GEDCOM", "Original reference:": "Исходная ссылка:",
    "Preserved unsupported tags:": "Сохранённые неподдерживаемые теги:",
    "Parents": "Родители", "None recorded.": "Не записаны.", "Siblings": "Братья и сёстры",
    "Unlink from parents": "Отвязать от родителей", "Edit parents' union": "Изменить союз родителей",
    "Add parent": "Добавить родителя", "Existing person": "Существующий человек", "— choose —": "— выберите —",
    "Type a name…": "Начните вводить имя…", "No one found": "Никого не найдено", "child of {names}": "родители: {names}",
    "Find on the people list": "Найти в списке людей",
    "or create": "или создать", "Given names": "Имя", "Patronymic": "Отчество", "From father’s name:": "По имени отца:", "Surname": "Фамилия", "Relation": "Родство",
    "biological": "родной", "adopted": "приёмный", "foster": "опека", "step": "неродной",
    "Partners & children": "Партнёры и дети", "with": "с", "partner unknown": "партнёр неизвестен",
    "m.": "бр.", "No children recorded.": "Дети не записаны.", "Edit union": "Изменить союз",
    "Unlink partner": "Отвязать партнёра", "Specify partner": "Указать партнёра",
    "The children of this union stay linked; they get the new partner as their other parent.": "Дети этого союза остаются привязанными; новый партнёр станет их вторым родителем.",
    "Move these children into": "Перенести этих детей в", "union with {name}": "союз с {name}",
    "another union with unknown partner": "другой союз с неизвестным партнёром", "Merge unions": "Объединить союзы",
    "Unions merged.": "Союзы объединены.", "Union": "Союз", "new union": "новый союз",
    "existing union with unknown partner": "союз с неизвестным партнёром", "Children with this partner": "Дети от этого партнёра",
    "Ticked children get the new partner as their other parent.": "Отмеченные дети получат нового партнёра вторым родителем.", "Add child to this union": "Добавить ребёнка в этот союз",
    "Add child": "Добавить ребёнка", "No unions recorded.": "Союзы не записаны.", "Add partner": "Добавить партнёра",
    "Add child (new union)": "Добавить ребёнка (новый союз)",
    # person edit
    "New person": "Новый человек", "New record": "Новая запись",
    "Names": "Имена", "Given names (native spelling)": "Имя (в родном написании)", "Surname (native spelling)": "Фамилия (в родном написании)", "Birth surname": "Фамилия при рождении", "if different": "если отличается",
    "Status": "Статус", "Living": "Жив(а)", "Living (male)": "Жив", "Living (female)": "Жива",
    "Deceased": "Умер(ла)", "Deceased (male)": "Умер", "Deceased (female)": "Умерла",
    "a death date is optional": "дата смерти необязательна", "Alternative names": "Другие имена",
    "one per line": "по одному в строке",
    "Create person": "Создать", "Save changes": "Сохранить", "Discard unsaved changes?": "Отменить несохранённые изменения?",
    "Cancel": "Отмена",
    # event editor
    "Type": "Тип", "Date": "Дата", "Place": "Место", "Description": "Описание",
    "Event type": "Тип события", "e.g. 12.03.1850 or about 1850": "напр. 12.03.1850 или около 1850",
    "Type dates the usual way, for example 12.03.1901, March 1901, about 1850, before 1900 or between 1850 and 1852; they are saved in GEDCOM notation (ABT 1850). Put a free phrase in parentheses.":
        "Даты вводятся как обычно, например 12.03.1901, март 1901, около 1850, до 1900 или между 1850 и 1852; сохраняются они в нотации GEDCOM (ABT 1850). Произвольную фразу заключите в скобки.",
    "Date precision": "Точность даты", "exactly": "точно", "about": "около", "before": "до", "after": "после", "between": "между",
    "⚠ Not a recognised date; it will be kept as typed.": "⚠ Дата не распознана и будет сохранена как введена.",
    "A free phrase, kept as typed.": "Произвольная фраза, сохраняется как введена.",
    # family edit
    "Unknown partners": "Партнёры неизвестны", "Delete union": "Удалить союз",
    "Children": "Дети", "Child": "Ребёнок",
    "No children linked. Add children from a partner's profile.": "Дети не привязаны. Добавьте детей из профиля партнёра.",
    "Save union": "Сохранить союз", "Back to {name}": "Назад к {name}", "Partners": "Партнёры",
    "Unlink": "Отвязать", "No partners linked.": "Партнёры не привязаны.", "Unlink a child": "Отвязать ребёнка",
    "Unlink {name}": "Отвязать {name}",
    "Save": "Сохранить",
    # gedcom import
    "Interoperability": "Совместимость", "File rejected": "Файл отклонён", "Nothing was changed.": "Ничего не изменено.",
    "GEDCOM file (.ged, UTF-8)": "Файл GEDCOM (.ged, UTF-8)",
    "GEDCOM 5.5.1 is fully supported; GEDCOM 7 files are read on a best-effort basis. You will see a preview with warnings and possible duplicates before anything is written.":
        "GEDCOM 5.5.1 поддерживается полностью; файлы GEDCOM 7 читаются по мере возможности. Перед записью вы увидите предварительный просмотр с предупреждениями и возможными дубликатами.",
    "Upload and preview": "Загрузить и просмотреть", "Preview of": "Просмотр файла", "unknown version": "версия неизвестна",
    "preserved": "сохранено", "How should the data be applied?": "Как применить данные?",
    "Add": "Добавить", "to the existing tree ({n} people). Imported records get new IDs; nothing is merged.":
        "к существующему дереву ({n} чел.). Импортированные записи получают новые ID; ничего не объединяется.",
    "Replace": "Заменить", "the whole tree. A timestamped backup of the current tree is written first.":
        "всё дерево. Сначала будет сохранена резервная копия текущего дерева.",
    "Apply import": "Применить импорт", "Possible duplicates": "Возможные дубликаты",
    "Same name and birth year. Choose Merge to combine them with your tree, or review them after import.":
        "Совпадают имя и год рождения. Выберите «Объединить», чтобы совместить их с вашим деревом, или проверьте после импорта.",
    "Merge": "Объединить",
    "with the existing tree: people already in your tree are matched, you choose which version of each differing field to keep, the rest is added. A backup is written first.":
        "с текущим деревом: люди, которые уже есть в дереве, сопоставляются, вы выбираете, какую версию "
        "каждого различающегося поля оставить, остальное добавляется. Сначала будет сохранена резервная копия.",
    "Merge trees": "Объединение деревьев", "Merge trees · step 1 of 2": "Объединение деревьев · шаг 1 из 2",
    "Merge trees · step 2 of 2": "Объединение деревьев · шаг 2 из 2", "Match people": "Сопоставьте людей",
    "Imported people that may already be in your tree are listed below. Pick the existing person each one is, or keep them separate.":
        "Ниже перечислены импортированные люди, которые, возможно, уже есть в вашем дереве. Укажите, "
        "кому из существующих людей соответствует каждый, или оставьте их отдельно.",
    "Without a likely match, added as new:": "Без вероятного совпадения, будут добавлены как новые:",
    "Imported person": "Импортированный человек", "Same person in your tree": "Тот же человек в вашем дереве",
    "— not in my tree, add as new —": "— нет в дереве, добавить как нового —",
    "No imported person resembles anyone in your tree; everybody will be added as new.":
        "Никто из импортированных людей не похож на людей из вашего дерева; все будут добавлены как новые.",
    "Next: resolve differences": "Далее: устранить различия", "Resolve differences": "Устраните различия",
    "Apply merge": "Объединить", "Back": "Назад", "(empty)": "(пусто)", "Field": "Поле", "Your tree": "Ваше дерево",
    "Imported": "Импорт", "Merged value": "Итоговое значение", "No differences": "Без различий",
    "Matched:": "Сопоставлено:", "added as new:": "будут добавлены как новые:",
    "Merge complete": "Объединение завершено", "Trees merged": "Деревья объединены", "Updated:": "Обновлено:", "Added:": "Добавлено:",
    "A backup of the tree as it was before the merge is listed on the backup page.":
        "Резервная копия дерева до объединения доступна на странице резервных копий.",
    "Show tree": "Показать дерево", "Birth date": "Дата рождения", "Birth place": "Место рождения",
    "Death date": "Дата смерти", "Death place": "Место смерти",
    "(within file)": "(внутри файла)", "(already in tree)": "(уже в дереве)", "None detected.": "Не обнаружено.",
    "Warnings": "Предупреждения", "Errors": "Ошибки", "Line": "Строка", "Record": "Запись", "Message": "Сообщение",
    "Showing first 200.": "Показаны первые 200.", "No warnings.": "Предупреждений нет.",
    "Import complete": "Импорт завершён", "Tree replaced": "Дерево заменено", "Records added": "Записи добавлены",
    "were imported with": "импортированы с",
    "Media files referenced by the GEDCOM are not copied automatically. Place them in": "Медиафайлы, на которые ссылается GEDCOM, не копируются автоматически. Поместите их в",
    "using the file names shown on each profile, or attach them through the interface.": "с именами файлов, указанными в профилях, или прикрепите через интерфейс.",
    "Browse people": "К списку людей", "Validation report": "Отчёт проверки", "Import rejected": "Импорт отклонён",
    "This import preview has expired. Upload the file again.": "Предварительный просмотр устарел. Загрузите файл ещё раз.",
    # gedcom export
    "Scope": "Область",
    "Entire tree": "Всё дерево", "Ancestors of the focus person (and the person)": "Предки выбранного человека (и сам человек)",
    "Descendants of the focus person (and their partners' unions)": "Потомки выбранного человека (и союзы их партнёров)",
    "Focus person (for ancestors / descendants)": "Человек (для предков / потомков)",
    "For other genealogy programs. Output is UTF-8 GEDCOM 5.5.1. Living-person flags and step relationships are written with custom": "Для других генеалогических программ. Результат — GEDCOM 5.5.1 в UTF-8. Флаги живых людей и сводное родство записываются пользовательскими тегами",
    "tags; see the compatibility notes in": "— см. примечания о совместимости в файле", "Download .ged": "Скачать .ged",
    # backup
    "Backup & restore": "Резервные копии и восстановление", "Portability": "Переносимость", "Download": "Скачать",
    "The canonical data is a single JSON file plus the media folder. Both downloads are complete and can be restored here.":
        "Основные данные — один JSON-файл и папка медиа. Обе загрузки полные и могут быть восстановлены здесь.",
    "Full ZIP (JSON + media)": "Полный ZIP (JSON + медиа)", "Automatic snapshots": "Автоматические снимки",
    "Written to": "Записываются в", "before destructive imports, restores and sample loading. They are never deleted automatically.":
        "перед заменяющим импортом, восстановлением и загрузкой примера. Автоматически не удаляются.",
    "No snapshots yet.": "Снимков пока нет.", "Restore": "Восстановить", "Add event": "Добавить событие",
    "Restoring replaces the current tree after validation. A snapshot of the current tree is written first. Upload limit: {mb} MB; ZIP contents limit: {zmb} MB uncompressed.":
        "Восстановление заменяет текущее дерево после проверки. Сначала записывается снимок текущего дерева. Лимит загрузки: {mb} МБ; лимит содержимого ZIP: {zmb} МБ без сжатия.",
    "Replace the current tree with this JSON file?": "Заменить текущее дерево этим JSON-файлом?",
    "Restore from JSON": "Восстановить из JSON", "Backup ZIP": "ZIP резервной копии",
    "Replace the current tree and add media from this ZIP?": "Заменить текущее дерево и добавить медиа из этого ZIP?",
    "Restore from ZIP": "Восстановить из ZIP",
    # settings
    "Settings & about": "Настройки и о программе", "About": "О программе", "This installation": "Эта установка",
    "Application version": "Версия приложения", "Release date": "Дата выпуска", "Schema version": "Версия схемы", "Data directory": "Каталог данных",
    "Upload limit": "Лимит загрузки", "Secure cookies": "Защищённые cookie", "on": "вкл",
    "off (HTTP development mode)": "выкл (режим HTTP для разработки)", "Records": "Записи", "Appearance": "Оформление",
    "Sample data": "Пример данных",
    "Replace the current tree with the fictional sample? A backup is written first.": "Заменить текущее дерево вымышленным примером? Сначала будет создана резервная копия.",
    "Load fictional sample tree": "Загрузить пример дерева",
    "No issues found.": "Проблем не найдено.",
    # tree
    "No people yet": "Пока никого нет", "Add a person or import a GEDCOM file to draw a tree.": "Добавьте человека или импортируйте GEDCOM, чтобы построить дерево.",
    "Focus": "Человек",
    "Generations": "Поколений", "Redraw": "Перестроить",
    "Interactive tree": "Интерактивное дерево", "Zoom": "Масштаб", "Zoom in": "Увеличить", "Zoom out": "Уменьшить", "Fit": "Вписать",
    "Click a card to unfold · right-click it for actions · drag to pan · wheel to zoom":
        "Клик по карточке раскрывает ветвь · правый клик — действия · перетаскивайте для сдвига · колесо — масштаб",
    "Tap a card to unfold · hold it for actions · drag to pan · pinch to zoom":
        "Касание карточки раскрывает ветвь · удержание — действия · ведите пальцем для сдвига · сведите или разведите пальцы для масштаба",
    "Open profile": "Открыть профиль", "Center the tree here": "Построить дерево от этого человека",
    "Add sibling": "Добавить брата или сестру",
    "Unfold": "Раскрыть", "Fold": "Свернуть", "Family of": "Семья",
    "Vertical layout": "Вертикально", "Horizontal layout": "Горизонтально",
    "Full names": "Полные имена", "Short names": "Краткие имена",
    "Family tree diagram": "Схема семейного дерева", "Text outline": "Текстовая структура", "unknown partner": "партнёр неизвестен",
    # confirm / errors
    "Destructive action": "Опасное действие",
    "You can undo this right afterwards, as long as nothing else is changed first.":
        "Удаление можно сразу же отменить, если перед этим ничего больше не менять.",
    "Yes, delete": "Да, удалить", "Go back": "Назад",
    "Upload too large": "Слишком большой файл", "The upload exceeds the configured limit of {mb} MB.": "Загрузка превышает установленный лимит {mb} МБ.",
    "Not found": "Не найдено", "That page or record does not exist.": "Такой страницы или записи не существует.",
    "Request rejected": "Запрос отклонён",
    "Delete {name}?": "Удалить {name}?",
    "Deletes the union and its {n} event(s); the people stay in the register.": "Удаляет союз и его события ({n}); люди остаются в реестре.",
    # flashes / form errors
    "Person created.": "Человек создан.", "Person saved.": "Изменения сохранены.", "Deleted {name}.": "Удалён(а) {name}.",
    "Added {role}: {name}.": "Добавлен {role}: {name}.", "parent": "родитель", "partner": "партнёр", "child": "ребёнок", "sibling": "брат или сестра",
    "A person needs at least a given name or a surname.": "Нужно указать хотя бы имя или фамилию.",
    "Nothing was saved. Please correct the following:": "Ничего не сохранено. Исправьте, пожалуйста:",
    "Choose what kind of event this is.": "Выберите тип события.",
    "Choose an existing person or enter a name for a new one.": "Выберите существующего человека или введите имя нового.",
    "A person cannot be related to themselves.": "Нельзя связать человека с самим собой.",
    "These two people are already partners.": "Эти люди уже партнёры.",
    "Add portrait": "Добавить портрет", "Replace portrait": "Заменить портрет",
    "Portrait saved.": "Портрет сохранён.", "Portrait adjusted.": "Положение портрета сохранено.",
    "No portrait to adjust.": "Нет портрета для настройки.", "Adjust": "Настроить", "Adjust portrait": "Настройка портрета",
    "Reset": "Сбросить", "Drag the photo to centre it; the mouse wheel or the slider zooms.":
    "Перетащите снимок, чтобы выровнять его в круге; колесо мыши или ползунок меняют масштаб.", "Use as portrait": "Сделать портретом", "add photo": "добавить фото",
    "file missing": "файл отсутствует",
    "Photos": "Фотографии", "Main portrait": "Основной портрет", "Make main": "Сделать основным",
    "Add photo": "Добавить фото", "Also used for {names}": "Также используется для: {names}",
    "Choose an existing picture": "Выбрать имеющийся снимок", "Choose a picture": "Выбор снимка",
    "Pictures of other people, e.g. a group photo. It is stored once; this person gets their own circle on it.":
    "Снимки других людей, например групповое фото. Снимок хранится один раз, а у этого человека будет на нём свой круг.",
    "Photo added.": "Фотография добавлена.", "Photo removed.": "Фотография удалена.",
    "Main portrait changed.": "Основной портрет изменён.", "Unknown picture.": "Неизвестный снимок.",
    "This is not one of the person's photos.": "Это не фотография данного человека.",
    "This attachment is not an image file stored on this server.": "Это вложение не является файлом изображения, хранящимся на этом сервере.", "Portrait removed.": "Портрет удалён.",
    "File attached.": "Файл прикреплён.", "File removed.": "Файл удалён.", "No file selected.": "Файл не выбран.",
    "File type not allowed. Allowed: {types}.": "Недопустимый тип файла. Разрешены: {types}.",
    "File content type {mime} does not match the .{ext} extension.": "Тип содержимого {mime} не соответствует расширению .{ext}.",
    "Not a valid myGenTree JSON file: {err}": "Некорректный JSON-файл myGenTree: {err}",
    "The file is inconsistent: {problems}": "Файл противоречив: {problems}",
    "The imported data is inconsistent: {problems}": "Импортируемые данные противоречивы: {problems}",
    "The file is not UTF-8 encoded.": "Файл не в кодировке UTF-8.",
    "Not a ZIP archive.": "Это не ZIP-архив.",
    "Archive uncompressed size exceeds the configured limit.": "Размер архива без сжатия превышает лимит.",
    "Unsafe or unexpected entry in archive: {name}": "Небезопасная или неожиданная запись в архиве: {name}",
    "Archive does not contain tree.json.": "Архив не содержит tree.json.",
    "Could not pull from the data repository: {err}": "Не удалось загрузить данные из репозитория: {err}",
    "The data repository does not contain tree.json.": "В репозитории данных нет файла tree.json.",
    "Replace the current tree with the copy in the data repository?": "Заменить текущее древо копией из репозитория данных?",
    "Data repository": "Репозиторий данных",
    "Pull from data repository": "Загрузить из репозитория данных",
    "Sample tree loaded. Your previous tree was backed up.": "Пример дерева загружен. Прежнее дерево сохранено в резервной копии.",
    # labels
    "Male": "Мужской", "Female": "Женский", "Other": "Другой", "Unknown": "Неизвестно", "Not recorded": "Не указан",
    "Birth": "Рождение", "Death": "Смерть", "Burial": "Погребение", "Christening": "Крещение", "Residence": "Место жительства",
    "Occupation": "Занятие", "Other event": "Другое событие", "Marriage": "Брак", "Divorce": "Развод", "Engagement": "Помолвка",
    # readable report
    "Tree options": "Параметры дерева", "Start person (the tree opens on them)": "Начальный человек (дерево открывается с него)",
    "Leave empty to start from the oldest root ancestor.": "Оставьте пустым, чтобы начинать с самого раннего предка.",
    "Show nothing": "Не показывать", "Show only “deceased”": "Показывать только «умер(ла)»",
    "Show “living” or “deceased”": "Показывать «жив(а)» или «умер(ла)»",
    "Life status on profiles, lists and tree cards": "Статус жизни в профилях, списках и карточках дерева",
    "Settings saved.": "Настройки сохранены.",
    "Date format": "Формат дат", "2024-03-12 (YYYY-MM-DD)": "2024-03-12 (ГГГГ-ММ-ДД)", "12 March 2024": "12 марта 2024",
    "Only changes how dates are shown; they are stored as entered.": "Меняет только отображение дат; хранятся они в том виде, как введены.",
    # desktop app data folder
    "Data folder": "Папка данных", "Folder of the tree (full path)": "Папка дерева (полный путь)",
    "The tree in this folder opens now and at every later start. A folder without tree.json starts an empty tree; nothing is copied or moved.":
        "Дерево из этой папки откроется сейчас и при каждом следующем запуске. Папка без tree.json начинает пустое дерево; ничего не копируется и не перемещается.",
    "The DATA_DIR environment variable is set and takes precedence at the next start.":
        "Задана переменная окружения DATA_DIR — при следующем запуске она имеет приоритет.",
    "Use this folder": "Использовать эту папку", "Enter the full path of a folder.": "Укажите полный путь к папке.",
    "{path} is a file; choose the folder that holds tree.json.": "{path} — это файл; выберите папку, в которой лежит tree.json.",
    "Cannot use {path}: {error}": "Не удаётся использовать {path}: {error}",
    "Now using the tree in {path}.": "Теперь используется дерево из {path}.",
    "Now using {path}; it holds no tree yet, so you start with an empty one.":
        "Теперь используется {path}; дерева там ещё нет, поэтому оно начинается пустым.",
    "Important dates": "Важные даты", "A simple list of births, deaths, weddings and other dated events.":
        "Простой список рождений, смертей, свадеб и других датированных событий.",
    "Event": "Событие", "Order": "Порядок", "Chronological": "По времени",
    "By calendar day (birthdays and anniversaries)": "По дню календаря (дни рождения и годовщины)",
    "Plain text": "Обычный текст", "CSV (spreadsheet)": "CSV (таблица)", "Download dates": "Скачать даты",
    "Readable report": "Отчёт для чтения", "Format": "Формат", "Include": "Включить",
    "A numbered list of people, grouped by generation, with links between relatives inside the document.":
        "Нумерованный список людей по поколениям со ссылками между родственниками внутри документа.",
    "Ancestors of the focus person, with their partners": "Предки выбранного человека и их супруги",
    "Descendants of the focus person, with their partners": "Потомки выбранного человека и их супруги",
    "Immediate family (parents, siblings, partners) and descendants of the focus person":
        "Ближайшая семья (родители, братья и сёстры, супруги) и потомки выбранного человека",
    "All relatives of the focus person (blood relatives and partners)": "Все родственники выбранного человека (кровные и супруги)",
    "Generations from the focus person": "Поколений от выбранного человека", "unlimited": "без ограничения",
    "Names are always included.": "Имена включаются всегда.",
    "Birth and death dates": "Даты рождения и смерти", "Birth and death places": "Места рождения и смерти",
    "Parents, partners and children": "Родители, супруги и дети", "Other events and unions": "Прочие события и союзы",
    "Other names": "Другие имена",
    "Relationship to the focus person (aunt, cousin…)": "Родство с выбранным человеком (тётя, двоюродный брат…)", "Word (DOCX)": "Word (DOCX)", "Download report": "Скачать отчёт",
    "Generations must be a number from 0 to {n}.": "Число поколений должно быть от 0 до {n}.",
    "No Unicode TrueType font found for PDF; set PDF_FONT or choose another format.":
        "Не найден Unicode-шрифт TrueType для PDF; задайте PDF_FONT или выберите другой формат.",
    "Family tree": "Семейное древо", "Generation {n}": "Поколение {n}", "{n} people": "Человек: {n}",
    "Ancestors of {name}": "Предки: {name}", "Descendants of {name}": "Потомки: {name}", "Family and descendants of {name}": "Семья и потомки: {name}",
    "Relatives of {name}": "Родственники: {name}", "Also known as": "Также известен(а) как",
    "Sync": "Синхронизация", "Sync with a repository": "Синхронизация с репозиторием", "Two-way sync": "Двусторонняя синхронизация",
    "Keeps this tree and a copy in a private git repository (e.g. on GitHub) in step, so several computers or family members can work on the same tree.":
        "Поддерживает это древо и его копию в закрытом git-репозитории (например, на GitHub) в одинаковом состоянии, чтобы с одним древом могли работать несколько компьютеров или членов семьи.",
    "Sync combines both copies person by person and detail by detail: changes made here and changes made elsewhere are both kept. Only if the same detail was changed differently in both places are you asked which version to keep. Then the result is uploaded. A safety copy of this tree is saved first.":
        "Синхронизация объединяет обе копии по людям и по отдельным сведениям: сохраняются и изменения, сделанные здесь, и изменения, сделанные в другом месте. Только если одно и то же сведение изменено в обоих местах по-разному, вас спросят, какой вариант оставить. Затем результат выгружается. Перед этим сохраняется резервная копия древа.",
    "Access token": "Токен доступа", "saved": "сохранён", "SSH key": "SSH-ключ", "none (reading only)": "нет (только чтение)",
    "Last sync": "Последняя синхронизация", "never": "ещё не было", "Sync now": "Синхронизировать",
    "Not set up yet. Fill in the form to connect a repository.": "Ещё не настроено. Заполните форму, чтобы подключить репозиторий.",
    "Repository settings": "Настройки репозитория", "How to set it up on GitHub": "Как настроить на GitHub",
    "Create a new repository on github.com and make it Private — the tree contains personal data.":
        "Создайте новый репозиторий на github.com и сделайте его закрытым (Private) — древо содержит личные данные.",
    "Create an access token: GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token. Choose “Only select repositories” and this repository, and under Repository permissions set “Contents” to “Read and write”.":
        "Создайте токен доступа: GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token. Выберите «Only select repositories» и этот репозиторий, а в разделе Repository permissions установите для «Contents» значение «Read and write».",
    "Copy the repository address (the green “Code” button → HTTPS) and the token into this form, save, and click “Sync now”.":
        "Скопируйте адрес репозитория (зелёная кнопка «Code» → HTTPS) и токен в эту форму, сохраните и нажмите «Синхронизировать».",
    "Repository address": "Адрес репозитория", "saved — leave empty to keep it": "сохранён — оставьте пустым, чтобы не менять",
    "Advanced": "Дополнительно", "Branch": "Ветка", "the repository’s default": "ветка репозитория по умолчанию",
    "User name": "Имя пользователя", "not needed for GitHub": "для GitHub не требуется",
    "The token is stored only on this computer, outside the data folder ({path}, readable only by you), is never shown again and is never uploaded.":
        "Токен хранится только на этом компьютере, вне папки данных ({path}, доступен только вам), больше не показывается и никуда не выгружается.",
    "The repository is currently set by environment variables; settings saved here take precedence.":
        "Сейчас репозиторий задан переменными окружения; настройки, сохранённые здесь, имеют приоритет.",
    "Save settings": "Сохранить настройки", "Disconnect": "Отключить",
    "Remove the repository settings and the saved token from this installation? The tree and the repository stay as they are.":
        "Удалить настройки репозитория и сохранённый токен из этой установки? Древо и репозиторий останутся без изменений.",
    "Enter the address of the repository, e.g. https://github.com/you/family-tree.git":
        "Введите адрес репозитория, например https://github.com/you/family-tree.git",
    "Repository settings saved. Click “Sync now” to synchronize.": "Настройки репозитория сохранены. Нажмите «Синхронизировать».",
    "The repository settings and the saved access token were removed from this installation.":
        "Настройки репозитория и сохранённый токен доступа удалены из этой установки.",
    "A sync is already running. Try again in a minute.": "Синхронизация уже выполняется. Повторите через минуту.",
    "Could not connect to the data repository: {err}": "Не удалось подключиться к репозиторию данных: {err}",
    "The combined tree would be inconsistent ({problems}). Nothing was changed; correct it in one of the copies and sync again.":
        "Объединённое древо было бы противоречивым ({problems}). Ничего не изменено; исправьте это в одной из копий и синхронизируйте снова.",
    "Someone changed the repository while this sync was running. Nothing was changed here; click “Sync now” again.":
        "Кто-то изменил репозиторий во время синхронизации. Здесь ничего не изменено; нажмите «Синхронизировать» ещё раз.",
    "Could not upload to the data repository: {err}. Check that the access token is allowed to write to it.":
        "Не удалось выгрузить данные в репозиторий: {err}. Проверьте, что токен доступа разрешает запись.",
    "Synchronized: {received} records updated here, {sent} sent to the repository.":
        "Синхронизировано: здесь обновлено записей — {received}, отправлено в репозиторий — {sent}.",
    "Everything was already in sync.": "Всё уже было синхронизировано.",
    "Choose which version to keep": "Выберите, какой вариант оставить",
    "These details were changed both here and in the repository ({repo}), in different ways. Everything else has been combined automatically. Pick the version to keep for each one; nothing is saved until you continue.":
        "Эти сведения были изменены по-разному и здесь, и в репозитории ({repo}). Всё остальное объединено автоматически. Выберите, какой вариант оставить для каждого; ничего не сохраняется, пока вы не продолжите.",
    "Detail": "Сведение", "This copy": "Эта копия", "Repository": "Репозиторий", "Continue sync": "Продолжить синхронизацию",
    "Whole record": "Вся запись", "(removed)": "(удалено)", "yes": "да", "no": "нет",
    "kept, with changes": "сохранить с изменениями", "Files": "Файлы", "Portrait": "Портрет", "GEDCOM": "GEDCOM",
}}
