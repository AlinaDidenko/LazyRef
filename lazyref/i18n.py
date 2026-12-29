"""Language preferences and translations for built-in messages."""

from contextlib import contextmanager
from contextvars import ContextVar

DEFAULT_LANGUAGE = "uk"
LANGUAGES = {"uk": "Українська", "en": "English"}
_message_language = ContextVar("message_language", default=DEFAULT_LANGUAGE)


def current_language():
    return _message_language.get()


def response_language(*, article=False):
    """Language for generated explanations. Never rewrite user-supplied text."""
    if current_language() == "en":
        return "an English" if article else "English"
    return "a Ukrainian" if article else "Ukrainian"


def translate(source, language=None, **fields):
    if language is None:
        language = _message_language.get()
    message = ENGLISH.get(source, source) if language == "en" else source
    if language == "en" and not fields and isinstance(source, str) and message == source and "\n" in source:
        # Cleanup and export can append independent errors to an earlier one.
        message = "\n".join(ENGLISH.get(line, line) for line in source.split("\n"))
    return message.format(**fields) if fields else message


@contextmanager
def message_language(language):
    """Scope UI messages, model instructions and exports to one worker."""
    token = _message_language.set(language)
    try:
        yield
    finally:
        _message_language.reset(token)


ENGLISH = {
    "Ці зображення не завантажені й не оцінені. Відкрий сторінку джерела у своєму браузері. Сайт може попросити увійти.": "These images were not downloaded or reviewed. Open the source page in your browser. The site may ask you to sign in.",
    "Відкрити сторінку джерела": "Open source page",
    "Фото недоступне.": "Photo unavailable.",
    "потрібна взаємодія зі сторінкою згоди": "consent required",
    "потрібен вхід або перевірка доступу": "sign-in or access check required",
    "CAPTCHA / перевірка людини": "CAPTCHA / human verification",
    "перевірка браузера": "browser check",
    "HTTP 401: доступ обмежений": "HTTP 401: access restricted",
    "HTTP 403: доступ обмежений": "HTTP 403: access restricted",
    "HTTP 429: доступ обмежений": "HTTP 429: access restricted",
    "У файлі є параметри дифузійного генератора.": "The file includes diffusion model parameters.",
    "Програмне забезпечення у метаданих позначене як генератор ШІ.": "The metadata identifies the software as an AI generator.",
    "У файлі є граф генерації ComfyUI.": "The file contains a ComfyUI generation workflow.",
    "Вичерпано час запасного скріншота.": "The fallback screenshot timed out.",
    "Забагато послідовних кодувань HTTP-відповіді.": "Too many nested HTTP content encodings.",
    "Непідтримуване кодування HTTP-відповіді.": "Unsupported HTTP content encoding.",
    "Некоректна або неповна стиснена HTTP-відповідь.": "Invalid or incomplete compressed HTTP response.",
    "Розпакований файл перевищує допустимий розмір.": "The decompressed file exceeds the size limit.",
    "Не вдалося запустити ізольований браузер для запасного скріншота. ": "Could not start the isolated browser for a fallback screenshot. ",
    "Для ізольованого запасного скріншота потрібен Microsoft Edge.": "Microsoft Edge is required for isolated fallback screenshots.",
    "Некоректна приватна адреса керування браузером.": "Invalid private browser control address.",
    "Playwright не передав потрібні CDP pipes.": "Playwright did not supply the required CDP pipes.",
    "Некоректний профіль ізольованого браузера.": "Invalid isolated browser profile.",
    "Некоректний тимчасовий каталог браузера.": "Invalid temporary browser folder.",
    "Ізольований запасний скріншот підтримується лише у Windows.": "Isolated fallback screenshots are available only on Windows.",
    "Некоректний контрольний запис ізольованого браузера.": "Invalid isolated browser control record.",
    "Тимчасовий браузерний каталог виходить за межі свого запуску.": "The temporary browser folder is outside the current run.",
    "Не вдалося запустити ізольований браузер.": "Could not start the isolated browser.",
    "Windows не ізолював браузер; запуск скасовано.": "Windows could not isolate the browser. Startup cancelled.",
    "AppContainer отримав неочікувані можливості; запуск скасовано.": "Unexpected AppContainer capabilities. Startup cancelled.",
    "Неочікуваний AppContainer SID; запуск скасовано.": "Unexpected AppContainer SID. Startup cancelled.",
    "Ізольований рендерер не запустився вчасно.": "The isolated renderer did not start in time.",
    "Ізольований браузер завершився до встановлення зв'язку.": "The isolated browser closed before a connection was established.",
    "Ізольований браузер не запустився вчасно.": "The isolated browser did not start in time.",
    "Неочікувана відповідь стартового рендерера.": "Unexpected response from the initial renderer.",
    "Ізольований рендерер завершився під час запуску.": "The isolated renderer closed during startup.",
    "Вичерпано час запасного скріншота. Переходжу до наступного кандидата.": "The fallback screenshot timed out. Moving to the next candidate.",
    "Не знайшла видиму фотографію без перекриття. Пропускаю скріншот.": "No unobstructed photo was visible. Skipping the screenshot.",
    "Завеликий запит запасного скріншота.": "The fallback screenshot request is too large.",
    "Некоректна відповідь ізольованого браузера.": "Invalid response from the isolated browser.",
    "Некоректний розмір запасного скріншота.": "Invalid fallback screenshot dimensions.",
    "Завершення дерева браузера не підтверджено; тимчасові дані збережено.": "Browser shutdown could not be confirmed. Temporary data was kept.",
    "Ізольований браузер не повернув результат.": "The isolated browser returned no result.",
    "Не вдалося зробити запасний скріншот.": "Could not capture a fallback screenshot.",
    "Завеликий стан cookies анонімної сесії.": "The anonymous session cookie data is too large.",
    "Некоректний стан cookies анонімної сесії.": "Invalid anonymous session cookies.",
    "Забагато cookies анонімної сесії.": "Too many cookies in the anonymous session.",
    "Завершення попереднього HTTP-процесу не підтверджено.": "Shutdown of the previous HTTP process could not be confirmed.",
    "Некоректне обмеження розміру HTTP-відповіді.": "Invalid HTTP response size limit.",
    "Завеликий HTTP-запит.": "The HTTP request is too large.",
    "Завершення дерева HTTP-процесу не підтверджено.": "Shutdown of the HTTP process tree could not be confirmed.",
    "Завелика відповідь HTTP-процесу.": "The response from the HTTP worker is too large.",
    "Некоректний стан доступу HTTP-процесу.": "Invalid access state from the HTTP worker.",
    "Файл перевищує допустимий розмір.": "The file exceeds the size limit.",
    "HTTP-процес не повернув коректний результат.": "The HTTP worker did not return a valid result.",
    "Некоректна відповідь HTTP-процесу.": "Invalid response from the HTTP worker.",
    "Не вдалося завантажити ресурс.": "Could not download the resource.",
    "Не вдалося зберегти опис генерації. Уже скопійовані зображення залишено в папці добірки. ": "Could not save the generation details. Copied images are still in the selection folder. ",
    "Не вдалося отримати файл ШІ-зразка від Codex. ": "Could not get the AI reference file from Codex. ",
    "Не вдалося завантажити фото.": "Could not download the photo.",
    "Не вдалося завантажити мініатюру.": "Could not download the thumbnail.",
    "Фото завелике.": "The photo is too large.",
    "Фото замале для референсу.": "The photo is too small to use as a reference.",
    "Локальний файл завеликий.": "The local file is too large.",
    "Мініатюра замала навіть для попереднього відбору.": "The thumbnail is too small for initial screening.",
    "Некоректний шлях зображення.": "Invalid image path.",
    "Шлях зображення має бути відносним до добірки.": "The image path must be relative to the selection folder.",
    "Завеликий або непридатний маніфест": "The manifest is too large or invalid",
    "Маніфест має бути об’єктом": "The manifest must be an object",
    "Некоректний список зображень": "Invalid image list",
    "Мережеві папки та посилання пропущено": "Network folders and links were skipped",
    "Це не папка": "This is not a folder",
    "Некоректний запис зображення": "Invalid image entry",
    "Локальні й приватні мережеві адреси не завантажуються.": "Local and private network addresses are excluded.",
    "Не вдалося підключитися до публічного джерела.": "Could not connect to the public source.",
    "Забагато перенаправлень джерела.": "Too many redirects from the source.",
    "Фоновий перегляд дозволяє лише читання ресурсів.": "Background browsing only supports reading resources.",
    "Неоднозначна адреса перенаправлення джерела.": "Ambiguous redirect address from the source.",
    "Джерело надто довго не відповідає.": "The source took too long to respond.",
    "перенаправлення API: потрібна перевірка доступу": "API redirect requires an access check",
    "ліміт запитів HTTP 429": "request limit reached (HTTP 429)",
    "звільнити блокування сесії": "release the session lock",
    "завершити фоновий браузер": "close the background browser",
    "завершити мережевий процес": "stop the network process",
    "Джерело позначає зображення як згенероване.": "The source identifies this image as generated.",
    "Ліміт пам'яті має бути додатним цілим числом байтів у межах SIZE_T.": "The memory limit must be a positive number of bytes within the SIZE_T range.",
    "Обмеження пам'яті дерева процесів підтримується лише у Windows.": "Memory limits for process trees are only available on Windows.",
    "Не вдалося визначити призупинений початковий потік процесу.": "Could not identify the initial thread of the suspended process.",
    "Дерево дочірніх процесів не завершилося вчасно.": "The child processes did not exit in time.",
    "Не вдалося безпечно запустити призупинений процес.": "Could not safely start the suspended process.",
    "очистити тимчасові файли пошуку": "remove temporary search files",
    "закрити кеш": "close the cache",
    "Не вдалося перевірити налаштування автоматичного вибору моделі. Повторне використання оцінки зупинено.": "Could not check the automatic model settings. The previous assessment cannot be reused.",
    "Некоректний ідентифікатор сесії відновлення оцінок.": "Invalid assessment recovery session ID.",
    "Некоректна кількість оцінок у журналі відновлення.": "Invalid number of assessments in the recovery log.",
    "Завеликий журнал відновлення оцінок.": "The assessment recovery log is too large.",
    "Журнал відновлення оцінок не може бути посиланням.": "The assessment recovery log cannot be a link.",
    "Журнал відновлення не відповідає цій сесії.": "The recovery log belongs to another session.",
    "Некоректний запис оцінки в журналі відновлення.": "Invalid assessment entry in the recovery log.",
    "Оцінки неможливо записати в журнал відновлення.": "Could not save the assessments to the recovery log.",
    "Пошкоджений журнал відновлення оцінок.": "The assessment recovery log is damaged.",
    "Збережене фото відсутнє або змінене. Повторний аналіз не запущено.": "A saved photo is missing or has changed. Review did not start.",
    "Завеликий файл збереженого аналізу.": "The saved review file is too large.",
    "Це не підтримуваний файл збереженого аналізу LazyRef.": "This is not a supported LazyRef review file.",
    "Некоректний стан збереження добірки.": "Invalid selection save status.",
    "У збереженому плані відсутні критерії пошуку.": "The saved plan has no search criteria.",
    "Некоректна статистика збереженої сесії.": "Invalid statistics in the saved session.",
    "У збереженому аналізі повторюються ідентифікатори фото.": "The saved review contains duplicate photo IDs.",
    "Codex не повернув повну оцінку пакета. Фото залишені для повторної спроби.": "Codex returned an incomplete review. The photos were kept for another attempt.",
    "Режим перевірки оцінки не відповідає збереженому запиту.": "The verification mode does not match the saved request.",
    "Профіль оцінки не відповідає збереженому запиту.": "The assessment profile does not match the saved request.",
    "Оцінка стосується невідомого або повторного фото.": "The assessment refers to an unknown or duplicate photo.",
    "Некоректні збережені параметри оцінювання.": "Invalid saved assessment settings.",
    "Збережений план не відповідає підтвердженим умовам.": "The saved plan does not match the confirmed criteria.",
    "Некоректний запис збереженого фото.": "Invalid saved photo entry.",
    "Некоректна прив'язка збереженої оцінки до умов.": "The saved assessment does not match its criteria.",
    "Некоректне посилання збереженої сесії.": "Invalid link in the saved session.",
    "Фото або дані джерела змінилися під час аналізу.": "The photo or its source data changed during review.",
    "Некоректна збережена оцінка.": "Invalid saved assessment.",
    "Codex не виконав пошук. Посилання без пошукового виклику не приймаються.": "Codex did not run a search. Links require a confirmed search call.",
    "Codex повернув некоректний результат пошуку зображень.": "Codex returned an invalid image search result.",
    "Codex повернув некоректний список обмежень джерел.": "Codex returned an invalid list of source restrictions.",
    "Невідоме походження.": "Unknown origin.",
    "Початковий файл налаштувань недоступний; його не перезаписано.": "The original settings file is unavailable and was left unchanged.",
    "Не вдалося прочитати налаштування. Застосовано типові значення; початковий файл не буде перезаписано.": "Could not read settings. Defaults are in use. The original file will be kept.",
    "Некоректне зовнішнє посилання.": "Invalid external link.",
    "Дозволені лише публічні HTTP/HTTPS-посилання.": "Only public HTTP and HTTPS links are allowed.",
    "Локальна адреса.": "Local address.",
    "Приватна адреса.": "Private address.",
    "Некоректні критерії збереженого плану.": "Invalid criteria in the saved plan.",
    "Некоректні дані або посилання збереженого кандидата.": "Invalid data or URL for a saved candidate.",
    "Збережена оцінка неповна або не відповідає плану й режиму перевірки.": "The saved assessment is incomplete or does not match the plan and verification mode.",
    "Неповна перевірка джерел.": "Incomplete source check.",
    "Невідома категорія джерела.": "Unknown source category.",
    "Зразків видалено або переміщено: {count}. Відкрито решту збережених зображень.": "Missing or moved samples: {count}. The remaining images were opened.",
    "Не вдалося {label}: {detail}": "Could not {label}: {detail}",
    "формат файла": "file format",
    "Як встановити Codex CLI для Windows ↗": "Install Codex CLI for Windows ↗",
    "Перед першим пошуком": "Before your first search",
    "Потрібні інтернет і Codex CLI. Відкрий PowerShell, перевір команду codex --version і виконай codex login. Після встановлення закрий та знову відкрий LazyRef. Якщо потрібно, вкажи шлях до codex.exe у «Налаштування → Основне → Додаткові налаштування».": "You need an internet connection and Codex CLI. In PowerShell, run codex --version, then codex login. Restart LazyRef after installing the CLI. If necessary, select codex.exe in Settings → General → Advanced settings.",
    "Для першого пошуку ключі фотокаталогів не потрібні. Залиш «Codex · API вимкнено». Додаткові джерела можна налаштувати на вкладці «Джерела й ключі API».": "You can start without photo catalog keys. Leave Codex · API off selected. To add optional sources, open Sources and API keys.",
    "Опис і вибраний зразок можуть передаватися моделі, а пошукові запити — зовнішнім сервісам. Використовуй лише матеріали, якими можна ділитися.": "The model may receive your description and reference image. Search providers may receive search terms. Only use material you can share.",
    "Почни з опису, наприклад «Людина сидить навпочіпки, видно все тіло, ракурс збоку». Обери 6 фото й натисни «Знайти референси» або Ctrl+Enter.": "Try “A person squatting, full body, side view.” Choose 6 photos and click Find references or press Ctrl+Enter.",
    "Перетягни фото у вікно або натисни «З комп’ютера». За бажанням уточни, що важливо, наприклад «положення рук», і натисни «Знайти референси». У галереї збережеться копія.": "Drop a photo into the window or select From computer. Optionally add a detail such as “hand position” and click Find references. A copy is saved in Galleries.",
    "Опиши позу й натисни «Створити ШІ-варіанти». Якщо генерація доступна, під потрібним зразком вибери «Шукати фото з цією позою». Зразки зберігаються окремо від знайдених фото.": "Describe a pose and click Generate AI variants. If generation is available, choose Find photos with this pose under a sample. Samples are saved separately from the photos you find.",
    "«Усі деталі» враховує весь опис. «Поза й ракурс» допускає інший одяг і фон. У «Власних пріоритетах» підтвердь хоча б одну обов’язкову умову.": "All details uses the full description. Pose and angle allows different clothing and backgrounds. For Custom priorities, mark at least one criterion as Required and confirm.",
    "«Більше варіантів» показує також часткові збіги. Якщо обрано 6 фото, можна побачити до 18. «Точна поза» залишає до 6 близьких збігів. Коли перемикач є над готовою добіркою, зміна режиму не запускає новий пошук.": "More options includes partial matches. A target of 6 can show up to 18 photos. Exact pose shows up to 6 close matches. When the switch appears above the results, you can change views without another search.",
    "Де збережено фото": "Where photos are saved",
    "Вибери «Відкрити папку» або «Папка» у вузькому вікні. У sources.csv є посилання на джерела, а в partial — часткові збіги, якщо вони є. Попередні добірки відкриваються в «Галереях».": "Choose Open folder, or Folder in a narrow window. See sources.csv for source links and partial for any partial matches. Open Galleries to revisit previous results.",
    "Якщо пошук перервався": "If a search stops early",
    "Натисни «Зупинити пошук» і дочекайся завершення. Якщо частина фото ще потребує перевірки або збереження, відкрий «Незавершені добірки». Повторне збереження вже оцінених фото не потребує виклику моделі.": "Click Stop search and wait for it to finish. If photos still need review or saving, open Pending reviews. Saving already reviewed photos again does not call the model.",
    "Повернутися до інструкції можна через «Налаштування → Відкрити інструкцію».": "Reopen this guide from Settings → Open quick start guide.",
    "Вхід у Codex і доступ через окремий ключ API — різні налаштування. Сам ключ не вмикає API. Програма не перевіряє твій баланс. Якщо є сумніви щодо оплати, залиш «Codex · API вимкнено».": "Codex sign-in and optional API access are separate settings. A key alone does not enable the API. LazyRef cannot check your balance. If you are unsure about costs, leave Codex · API off selected.",
    "Власні пріоритети: ": "Custom priorities: ",
    "потрібен вхід": "sign-in required",
    "платний доступ": "subscription required",
    "ліміт HTTP 429": "rate limit (HTTP 429)",
    "Умови джерела — див. сторінку фото": "Check the terms on the source page",
    "Джерело не вказане": "No source provided",
    "Джерело не підтверджене.": "Source not confirmed.",
    "Фото з вебпошуку": "Web search photo",
    "Вебпошук": "Web search",
    "Пошук зображень недоступний. ": "Image search is unavailable. ",
    "Пошук зображень недоступний у цьому запуску Codex. ": "Image search is unavailable in this Codex session. ",
    "Не всі оцінені фото вдалося скопіювати. Повтори збереження добірки.": "Some reviewed photos could not be copied. Try saving the selection again.",
    "Не вдалося зберегти: {title}": "Could not save: {title}",
    "Оцінка моделі не підтверджує походження фото. Перевіряй джерело.": "A model assessment cannot confirm a photo’s origin. Check the original source.",
    "Походження не перевірено. Оцінено відповідність пози; зображення може бути згенерованим або намальованим.": "Origin unverified. Only the pose was assessed. The image may be generated or drawn.",
    "Ліцензія вказана джерелом; перед використанням перевір її на оригінальній сторінці.": "Check the license on the original page before using the image.",
    "Увімкнена; автентичність не гарантована": "Enabled. Authenticity is not guaranteed.",
    "Назва": "Title",
    "Посилання": "Link",
    "Статус": "Status",
    "Файл": "File",
    "Автор": "Creator",
    "Ліцензія": "License",
    "Посилання на ліцензію": "License URL",
    "Відповідність": "Match score",
    "Пояснення": "Explanation",
    "Спосіб збереження": "Capture method",
    "Перевірка походження": "Source verification",
    "Музейна колекція": "Museum collection",
    "Вид і дата": "Type and date",
    "Запис музею (API)": "Museum record (API)",
    "Важливі людина, поза, опора й ракурс. Одяг та оточення можуть відрізнятися.": "The subject, pose, support and camera angle matter. Clothing and surroundings may differ.",
    "Висока роздільність": "High resolution",
    "Вкажи, що обов’язково має збігатися. «Точна поза» показує близькі збіги. «Більше варіантів» додає часткові збіги. Над готовими фото перемикай добірки без нового пошуку.": "Choose what must match. Exact pose shows close matches. More options adds partial matches. Switch above the results without running another search.",
    "Відкрий «Налаштування → Джерела», увімкни потрібні каталоги й натисни «Зберегти».": "Go to Settings → Sources, enable the catalogs you want and select Save.",
    "Для пошуку й генерації потрібен Codex CLI. Встанови його й виконай codex login у PowerShell. Якщо програма не знаходить codex.exe, вкажи шлях у «Налаштування → Основне → Додаткові налаштування».": "Search and generation require Codex CLI. Install it and run codex login in PowerShell. If LazyRef cannot find codex.exe, set its path under Settings → General → Advanced settings.",
    "Для того самого опису й зразка в одній папці програма пам’ятає видані фото навіть після перезапуску. Папку можна змінити в «Налаштування → Основне». Кеш і пам’ять повторів працюють окремо.": "For the same description and sample in one folder, LazyRef remembers photos even after a restart. Change the folder under Settings → General. Caching and photo history work independently.",
    "Добірка": "Selection",
    "Добірка й пріоритети": "Selection and priorities",
    "Додаткові налаштування": "Advanced settings",
    "За чим шукати": "Search by",
    "Кандидатів": "Candidates",
    "Кеш пришвидшує повторні пошуки. «Тільки нові фото» й далі приховує видані кадри.": "Caching speeds up repeat searches. New photos only still hides photos you have already seen.",
    "Кеш фото й оцінок": "Cache photos and ratings",
    "Класичний відбір": "Classic selection",
    "Модель Codex": "Codex model",
    "Модель для створення зразків. Модель пошуку обирай над галереєю.": "Used to generate samples. Select the search model above the gallery.",
    "Модель пошуку й рівень міркування": "Search model and reasoning effort",
    "Натисни кнопку з назвою моделі над галереєю. Модель ШІ-зразків можна змінити окремо в режимі «За ШІ-зразком».": "Select the model button above the gallery. You can change the generation model separately when searching with an AI sample.",
    "Обрати папку": "Choose folder",
    "Основне": "General",
    "Поза й ракурс": "Pose and angle",
    "Поза, ракурс, одяг і сцена з опису обов’язкові.": "The pose, angle, outfit and setting in the description are required.",
    "Раундів": "Rounds",
    "Спочатку збережи вибір папки.": "Save the folder change first.",
    "У кожної папки своя історія для «Тільки нові фото».": "Each folder has its own New photos only history.",
    "Усі деталі": "All details",
    "Фото": "Photos",
    "Що обов’язково має збігатися": "What must match",
    "Нових збігів немає": "No new matches",
    "Пропущено попередніх фото · {count}. Щоб дозволити повтори, вимкни «Тільки нові фото» й повтори пошук.": "Previously returned photos skipped · {count}. To allow repeats, turn off New photos only and repeat the search.",
    "Невідомий режим добірки.": "Unknown selection mode.",
    "Перемикач «Тільки нові фото» має бути ON або OFF.": "The New photos only setting must be ON or OFF.",
    "Історія фото недоступна. Перевір папку результатів або вимкни «Тільки нові фото».": "Photo history is unavailable. Check the results folder or turn off New photos only.",
    "Не вдалося записати історію фото. У наступній добірці можливі повтори.": "Could not save photo history. The next collection may include repeats.",
    "Точних збігів немає. Відкрий «Більше варіантів» без нового пошуку.": "No exact matches. Open More options without running another search.",
    "Більше варіантів": "More options",
    "Точна поза": "Exact pose",
    "Додає придатні часткові збіги з уже перевірених фото.": "Includes eligible partial matches from photos already reviewed.",
    "Лише близькі збіги з усіма підтвердженими обов’язковими умовами.": "Only close matches that meet every required criterion.",
    "До {limit} фото, включно з частковими збігами.": "Up to {limit} photos, including partial matches.",
    "До {limit} фото без часткових збігів.": "Up to {limit} photos, excluding partial matches.",
    "Без нового пошуку": "No new search",
    "Показати всі варіанти. Додаткові фото збережуться в окремій підпапці цієї добірки.": "Show all options. Extra photos are saved in a separate subfolder of this collection.",
    "Більше варіантів · {count}": "More options · {count}",
    "Точна поза · {count}": "Exact pose · {count}",
    "Точних збігів немає": "No exact matches",
    "Відкрий «Більше варіантів», щоб переглянути вже перевірені фото.": "Choose More options to see photos already reviewed.",
    "Показано фото без нового пошуку · {count}": "Photos shown without another search · {count}",
    "Тільки нові фото · пропущено з попередніх добірок — {count}.": "New photos only · previously returned photos skipped — {count}.",
    "Режим добірки": "Selection mode",
    "Скільки близьких збігів шукати. Ширша добірка доповнюється вже оціненими фото.": "How many close matches to aim for. More options also includes other photos already assessed.",
    "Тільки нові фото": "New photos only",
    "Пропускати видані фото для того самого опису та зразка в цій папці, навіть після перезапуску. Якщо вимкнути, повтори дозволено. Нові добірки теж запам’ятовуються.": "Skip photos returned for the same description and reference in this folder, even after restart. Turn off to allow repeats. New collections are still remembered.",
    "«Повторити пошук» використовує попередній опис і зразок. Режим та «Тільки нові фото» обери ліворуч.": "Repeat search uses the previous description and reference. Choose the selection mode and New photos only on the left.",
    "Повторний пошук за тим самим описом і зразком. Видані фото буде пропущено.": "Repeating with the same description and reference. Previously returned photos will be skipped.",
    "Повторний пошук за тим самим описом і зразком. Повтори дозволено.": "Repeating with the same description and reference. Repeats are allowed.",
    "Неповна добірка · {count}": "Partial collection · {count}",
    "Основна добірка · {count}": "Main collection · {count}",
    "Нових збігів немає. Пропущено попередніх фото · {count}": "No new matches. Previously returned photos skipped · {count}",
    "Також забути фото з попередніх добірок": "Also forget photos from previous collections",
    "Після цього ті самі кадри можуть з’явитися в пошуку знову. Файли залишаться.": "These photos may appear again in later searches. The files are kept.",
    "Спершу схожі пози": "Similar poses first",
    "Спочатку фото з найбільш схожим положенням тіла. Решта лишаються в списку.":
        "Show photos with the most similar body position first. All other photos remain in the list.",
    "Перетягни фото або вибери його з галереї. Опис можна не заповнювати. "
    "Напиши, що особливо важливо, і натисни «Знайти референси».":
        "Drop a photo or choose one from the library. You can leave the description blank. "
        "Mention any important details and click Find references.",
    "Як порівняти позу": "Comparing poses",
    "У широкому пошуку з одночасним відбором поза порівнюється локально у фоні. "
    "Для перегляду відкрий «Порівняти» й увімкни «Показати позу». Стрілки перемикають фото.":
        "The wide search pipeline compares poses locally in the background. "
        "Open Compare and enable Show pose. Use arrow keys to browse photos.",
    "Захист від витрат API": "API spending protection",
    "За замовчуванням працює Codex із входом у ChatGPT. Наявність ключа не вмикає API. "
    "Якщо є сумніви щодо оплати, залиш «Codex · API вимкнено». Програма не купує кредити.":
        "Codex uses your ChatGPT login by default. A key alone cannot enable API use. "
        "When in doubt, keep Codex · API off. The app does not purchase credits.",
    "API повідомив про вичерпання балансу. Продовжую через Codex.":
        "The API reported an exhausted balance. Continuing with Codex.",
    "Модель із налаштувань Codex доступна тільки через Codex.":
        "The default Codex model is only available through Codex.",
    "Ключ API змінився або недоступний. Продовжую через Codex.":
        "The API key is unavailable or has changed. Continuing with Codex.",
    "Спочатку OpenAI API. Якщо баланс вичерпано, пошук продовжить Codex.":
        "Using the OpenAI API first. Codex will take over when the API reports an exhausted balance.",
    "Дозвіл на API недійсний. Використовую Codex.": "API permission is no longer valid. Using Codex.",
    "Відповідь API завелика.": "The API response is too large.",
    "Забагато запитів до API. Спробуй пізніше. Це не повідомлення про вичерпаний баланс.":
        "Too many API requests. Try again later. This does not indicate an exhausted balance.",
    "Помилка OpenAI API (HTTP {code}). Повторного запиту не було.":
        "OpenAI API error (HTTP {code}). No retry was made.",
    "Не вдалося прочитати відповідь API.": "Could not read the API response.",
    "Вхідні зображення перевищують ліміт API. Зменш розмір зразка.":
        "Images exceed the API input limit. Reduce the size of the reference.",
    "Час очікування OpenAI API минув. Відповідь не підтверджена.":
        "The OpenAI API timed out. No response was confirmed.",
    "Зв’язок з OpenAI API перервано. Відповідь не підтверджена.":
        "The OpenAI API connection was interrupted. No response was confirmed.",
    "Не вдалося підготувати зображення для API. Перевір формат і розмір.":
        "Could not prepare the image for the API. Check its format and size.",
    "API шукає зображення за запитом «{query}»": "Searching for images via the API for “{query}”",
    "API не надав списку знайдених фото.": "The API returned no image list.",
    "API не підтвердив адреси фото в результатах пошуку.":
        "The API returned no verifiable photo URLs in the search results.",
    "API не завершив запит. Повторного запиту не було.":
        "The API did not complete the request. No retry was made.",
    "OpenAI API відхилив запит. Зміни опис або зразок.":
        "The OpenAI API declined the request. Change the description or reference.",
    "API не надав одного завершеного ШІ-зразка.": "The API did not return a single completed AI reference.",
    "Використання API": "API access",
    "ВИКОРИСТАННЯ КРЕДИТІВ": "CREDIT USAGE",
    "Спочатку API, потім Codex": "API first, then Codex",
    "За замовчуванням працює Codex через вхід у ChatGPT. LazyRef не купує кредити й не змінює платіжних налаштувань.":
        "By default, Codex uses your ChatGPT login. LazyRef does not purchase credits or change billing settings.",
    "Локальний ключ знайдено": "Local key found",
    "Ключ не обмежує витрати пільговими кредитами. Якщо підключено оплату, OpenAI може списати кошти автоматично.":
        "The key cannot limit usage to free credits. If billing is enabled, OpenAI may charge you automatically.",
    "Для цієї функції потрібен OPENAI_API_KEY у локальному файлі .env.local. Без нього пошук працює через Codex.":
        "This feature requires OPENAI_API_KEY in the local .env.local file. Without it, search runs through Codex.",
    "Баланс API": "API balance",
    "Умови оплати": "Billing settings",
    "Сумісні запити починатимуться з API. Якщо ліміт вичерпано, програма може "
    "продовжити через Codex. Одна дія може включати кілька запитів.":
        "Compatible requests start with the API. If the limit is reached, LazyRef may continue through Codex. "
        "One action can include several requests.",
    "Запам’ятати вибір після перезапуску": "Remember after restart",
    "Лише для цього ключа. Щоб вимкнути, натисни «API → Codex».":
        "Only for this key. Click “API → Codex” to turn it off.",
    "Зберегти режим": "Save mode",
    "Ключ змінився або недоступний. Відкрий це вікно ще раз.":
        "The key has changed or is unavailable. Reopen this dialog.",
    "Не вдалося зберегти режим API. Перевір ключ і доступ до папки налаштувань.":
        "Could not save API mode. Check the key and access to the settings folder.",
    "API вимкнено у цьому вікні. Не вдалося видалити збережений вибір. Перевір режим після перезапуску.":
        "The API is off in this window. Could not clear the saved choice. Check the mode after restarting.",
    "Підтверджую, що доступні лише пільгові кредити": "I confirm that only free credits are available",
    "У цій організації API немає платіжного засобу, куплених кредитів, оплати за використання чи автопоповнення.":
        "This API organization has no payment method, purchased credits, pay-as-you-go billing or auto-recharge.",
    "Лише Codex": "Codex only",
    "Дозволити на один запуск": "Allow for one run",
    "Локальний ключ недоступний": "Local key unavailable",
    "Порівняння зі зразком": "Compare with reference",
    "Перегляд фото": "Photo viewer",
    "Попереднє фото": "Previous photo",
    "Наступне фото": "Next photo",
    "Зразок поруч": "Side by side",
    "Показати позу": "Show pose",
    "Кандидати": "Candidates",
    "Оцінені мініатюри": "Thumbnails reviewed",
    "Перспективні": "Promising",
    "Перспективні кадри пройшли попередній відбір. Остаточна оцінка може змінитися.": "Promising photos have passed the first screening. Their final rating may change.",
    "Показує орієнтовне положення тіла на зразку. На порядок фото не впливає.": "Show the estimated pose on your guide. This does not affect the photo order.",
    "Перші фото з’являться після детальної перевірки.": "The first photos will appear after a detailed review.",
    "Орієнтовні опорні точки на фото. Обчислення локальне, без викликів API й Codex.":
        "Estimated body landmarks. Runs locally without API or Codex calls.",
    "ЗРАЗОК": "REFERENCE",
    "Обране": "Favorite",
    "ЗНАЙДЕНЕ ФОТО": "FOUND PHOTO",
    "ТВІР МИСТЕЦТВА": "ARTWORK",
    "Зображення недоступне": "Image unavailable",
    "Зразок недоступний": "Reference unavailable",
    "Оцінка ШІ {score}/100": "AI score {score}/100",
    "В обраному": "Favorited",
    "В обране": "Favorite",
    "Визначаю положення тіла на цьому комп’ютері…": "Detecting body landmarks on this computer…",
    "Кілька людей у кадрі. Для точнішого порівняння обери фрагмент з однією людиною.":
        "Multiple people in the photo. Choose a crop with one person for a more precise comparison.",
    "На одному із зображень замало видимих опорних точок.":
        "Too few landmarks are visible in one of the images.",
    "Лінії показують приблизну позу. Стрілки на клавіатурі перемикають фото.":
        "Lines show the approximate pose. Use the arrow keys to browse photos.",
    "Показати результати": "Show results",
    "Порівняти": "Compare",
    "Порівняти зі зразком поруч": "Compare side by side with the reference",
    "Переглянути фото по одному": "View photos one at a time",
    "Усі": "All",
    "Близькі": "Close",
    "Часткові": "Partial",
    "Обрані": "Favorites",
    "Натисни зірочку на фото, щоб додати його в обране.":
        "Click the star on a photo to add it to your favorites.",
    "У цій добірці немає таких фото.": "No photos in this selection match the filter.",
    "Переглянути": "View",
    "У добірці не залишилося фото": "No photos left in this selection",
    "Можна почати новий пошук або відкрити галерею.": "Start a new search or open your library.",
    "Джерела": "Sources",
    "Фотокаталоги": "Photo collections",
    "Глибина пошуку": "Search depth",
    "Перші фото видно ще під час пошуку. За наявності зразка Hybrid у фоні порівнює позу за видимими частинами тіла. За слабких ознак зберігається звичайний відбір.":
        "The first photos appear as the search progresses. With a reference, Hybrid compares visible body parts in the background. When the evidence is weak, it keeps the original selection.",
    "Детальних оцінок": "Detailed reviews",
    "Ліміти визначають максимум перевірок. Коли точних збігів достатньо, Hybrid може зупинитися раніше.":
        "These limits set the maximum number of checks. Hybrid can stop early once it finds enough close matches.",
    "Новий пошук": "New search",
    "За описом": "By description",
    "За ШІ-зразком": "By AI reference",
    "За зображенням": "By image",
    "З комп’ютера": "From computer",
    "Кількість фото": "Photo count",
    "Почати пошук · Ctrl+Enter": "Start search · Ctrl+Enter",
    "Описи й зображення обробляються у хмарі.": "Descriptions and images are processed in the cloud.",
    "Обрати фото": "Choose photo",
    "Обрати фото з комп’ютера · Ctrl+O": "Choose a local photo · Ctrl+O",
    "З галереї": "From library",
    "Папка": "Folder",
    "Незавершені": "Unfinished",
    "Опис за бажанням": "Optional description",
    "Перед пошуком обери, які умови обов’язкові.": "Before searching, choose which criteria are required.",
    "Головне — поза, ракурс і точки опори.": "Focus on pose, angle and points of support.",
    "Усі деталі з опису обов’язкові.": "All details in the description are required.",
    "Codex · API вимкнено": "Codex · API off",
    "Наступний запуск почнеться з API. Натисни, щоб вимкнути.":
        "Your next run will start with the API. Click to switch it off.",
    "Захист увімкнено. Ключ API не використовується. Натисни, щоб переглянути умови.":
        "Protection is on. The API key is not being used. Click to review the conditions.",
    "API → Codex · 1 запуск": "API → Codex · 1 run",
    "API → Codex · завжди": "API → Codex · always",
    "Кожен запуск починається з API. Натисни, щоб повернутися до Codex.":
        "Every run starts with the API. Click to switch back to Codex.",
    "Збережений вибір недоступний. Натисни, щоб перевірити ключ і вибрати режим.":
        "The saved choice is unavailable. Click to check the key and choose a mode.",
    "Одноразовий режим API. Подробиці в обліку токенів.": "Single-use API mode. Details in the token report.",
    "Знайди фото з такою самою позою й ракурсом. Порівняй видиме положення тіла, кінцівки й точки опори. Для фрагмента або предмета враховуй лише те, що видно.":
        "Find a photo with the same pose and camera angle. Compare the visible body position, limbs and points of support. For a crop or an object, consider only what is visible.",
    "Після генерації обери зразок для пошуку фото.":
        "After generation, select a reference to search for photos.",
    "Триває пошук…": "Searching…",
    "Є один перспективний кадр. Пошук триває.": "One promising photo so far. The search continues.",
    "Групу мініатюр оцінено. Пошук триває.": "Thumbnail batch reviewed. The search continues.",
    "Перші результати з’являться тут.": "The first results will appear here.",
    "Відкрити перегляд · права кнопка для дій з фото": "Open viewer · Right-click for photo actions",
    "Переглянути фото {number}": "View photo {number}",
    "Інші перевірені · {count}": "More reviewed · {count}",
    "Токени": "Tokens",
    "Сховати перебіг пошуку": "Hide search progress",
    "З чого почнемо?": "Where shall we start?",
    "Опиши позу ліворуч або перетягни сюди фото.\nКопія фото збережеться в галереї.":
        "Describe a pose on the left or drop a photo here.\nA copy of the photo will be saved in your library.",
    "Можна шукати без опису. Щоб зосередитися на окремій деталі, уточни її ліворуч.":
        "You can search without a description. To focus on a specific detail, mention it on the left.",
    "Пошук за зразком": "Search by reference",
    "Без опису порівняю позу й ракурс. Або вкажи, що важливо саме тобі.":
        "Leave the description blank to compare pose and angle, or enter the details that matter to you.",
    "{name} · викликів {calls} · токенів {total}": "{name} · {calls} calls · {total} tokens",
    "API повідомив про вичерпання балансу. Пошук продовжив Codex.":
        "The API reported an exhausted balance. Codex continued the search.",
    "API недоступний. Запити виконано через Codex.": "The API was unavailable. Requests were handled by Codex.",
    "менш як 1 с": "under 1 s",
    "{seconds} с": "{seconds} s",
    "{minutes} хв {seconds} с": "{minutes} min {seconds} s",
    "До першого результату — {first} · увесь пошук — {total}":
        "First result in {first} · total search time {total}",
    "Тривалість пошуку — {total}": "Search time {total}",
    "Знайти ще": "Find more",
    "Інші фото за тими ж умовами. Уже показані в цій серії кадри не займають місць у новій добірці.":
        "Find different photos with the same criteria. Photos already shown in this series do not take up new slots.",
    "Шукаю додаткові фото. Кадри з попередніх добірок цієї серії буде пропущено.":
        "Finding additional photos. Photos from earlier collections in this series will be skipped.",
    "Пропущено фото з попередніх добірок цієї серії — {count}.":
        "Skipped {count} photos from earlier collections in this series.",
    "Продовжити можна лише широкий пошук.": "Only wide searches can be continued.",
    "Виконання пошуку": "Search timing",
    "LazyRef Hybrid — фотореференси для художників": "LazyRef Hybrid — photo references for artists",
    "Вебпошук і відбір ідуть разом. Спершу накопичується більша група фото. "
    "Вебраунди йдуть по одному, зразок використовується під час детальної перевірки.":
        "Search and screening overlap. More photos are collected before the first review. "
        "Web rounds run one at a time. The guide is used for detailed review.",
    "Hybrid 3. Перші перевірені кадри видно під час пошуку. Два повільні раунди можуть іти одночасно. "
    "Якщо збігів достатньо, пошук може завершитися раніше.":
        "Hybrid 3. See reviewed images during search. Two slow rounds can run together. "
        "The search may finish early once enough matches are available.",
    "Ліміт пошуку повторився. Тимчасово запускаю по одному раунду пошуку.":
        "Search limits repeated. Temporarily running one web search at a time.",
    "Частина запитів отримала HTTP 429. Зберігаю знахідки й продовжую пошук.":
        "Some queries returned HTTP 429. Keeping the photos and continuing the search.",
    "Два раунди без обмежень. Повертаю звичайний темп пошуку.":
        "Two rounds without limits. Resuming the normal search schedule.",
    "Ліміт пошуку HTTP 429. До наступного вебзапиту до {seconds} с. Відбір може тривати.":
        "Search rate limit HTTP 429. Up to {seconds} s until the next web request. Photo review may continue.",
    "Ліміт пошуку HTTP 429. Час паузи вже минув під час відбору фото.":
        "Search rate limit HTTP 429. The wait elapsed during photo review.",
    "Сервіс надіслав Retry-After. Завершую пошук із доступними фото.":
        "The service sent Retry-After. Finishing with the photos available.",
    "Ліміт пошуку HTTP 429. Пауза {seconds} с, далі послідовно.":
        "Search rate limit HTTP 429. Waiting {seconds} s before continuing sequentially.",
    "Пошук і відбір разом": "Search while screening",
    "Інші перевірені фото": "More reviewed photos",
    "Інші перевірені фото ({count}) · без нового пошуку": "More reviewed photos ({count}) · no new search",
    "Переглянути більше відібраних кадрів без повторного пошуку або звернення до Codex.":
        "See more shortlisted photos without another search or Codex request.",
    "Додаткові фото недоступні. Перевір, чи збереглася історія пошуку.":
        "Additional photos are unavailable. Check that the search history is still present.",
    "Недоступна папка перевірених фото.": "The reviewed photos folder is unavailable.",
    "Набір перевірених фото змінився.": "The selection of reviewed photos has changed.",
    "Ці кадри не ввійшли до основної добірки. Збережи потрібні в галерею до очищення історії пошуку.":
        "These photos were outside the final selection. Save any you want to the gallery before clearing the search history.",
    "До галереї": "Save to gallery",
    "Збережено в галереї": "Saved to gallery",
    "{first}–{last} із {count}": "{first}–{last} of {count}",
    "Послідовно": "Sequential",
    "Поки триває відбір мініатюр, починається наступний раунд. "
    "Дві групи відібраних фото можуть оцінюватися одночасно. Ліміти не змінюються.":
        "Start the next round while screening thumbnails. Two shortlisted batches can be assessed at once. "
        "Search limits stay the same.",
    "Один запит до Codex за раз. Обери цей режим, якщо сервіс обмежує одночасні запити.":
        "Run one Codex request at a time. Choose this if the service limits concurrent requests.",
    "Невідомий режим виконання пошуку.": "Unknown search timing mode.",
    # Local search history
    "Очистити історію пошуків…": "Clear search history…",
    "Історія пошуків": "Search history",
    "Очистити історію пошуків?": "Clear search history?",
    "Лише в цій папці результатів": "Only in this results folder",
    "LazyRef видалить службові копії завершених пошуків, їхні журнали витрат і текстові записи кешу. "
    "Наступний пошук може потребувати нових оцінок Codex.":
        "LazyRef will remove internal copies of completed searches, their usage logs and cached text. "
        "The next search may require fresh Codex assessments.",
    "Збережені референси, звіти з описами й джерелами, обране, колекції, ШІ-зразки та незавершені добірки залишаться. "
    "Кешовані фото зберігаються до звичайного очищення кешу.":
        "Saved references, reports with descriptions and sources, favorites, collections, AI guides and unfinished "
        "sessions will be kept. Cached photos expire on the usual schedule.",
    "Цю дію неможливо скасувати.": "This action cannot be undone.",
    "Очистити історію": "Clear history",
    "Очищаю історію…": "Clearing history…",
    "Не вдалося очистити історію. Перевір папку результатів і права доступу.":
        "Could not clear history. Check the results folder and your access to it.",
    "Видалено пошуків: {sessions} · журналів: {logs} · записів кешу: {entries}. "
    "Залишено незавершених добірок: {pending}.":
        "Removed {sessions} searches, {logs} logs and {entries} cache entries. Kept {pending} unfinished sessions.",
    "Пропущено зайнятих або недоступних записів: {count}.": "Skipped {count} busy or unavailable records.",

    # Quick start
    "Інструкція LazyRef": "LazyRef quick start",
    "Як користуватися LazyRef": "How to use LazyRef",
    "Для першого пошуку ключі фотокаталогів не потрібні. Щоб додати Pexafy або підвищити ліміт Openverse, "
    "відкрий вкладку «Джерела й ключі API».":
        "You can run your first search without photo catalog keys. To add Pexafy or raise your Openverse request "
        "limit, open “Sources and API keys”.",
    "Опиши позу, ракурс і важливі деталі. Спробуй «Людина сидить навпочіпки, видно все тіло, ракурс збоку». "
    "Обери кількість і натисни «Знайти референси».":
        "Describe the pose, angle and important details. Try “A person squatting, full body, side view.” Choose a "
        "count and click “Find references”.",
    "Натисни «Створити ШІ-варіанти» й вибери позу. LazyRef використає зразок для пошуку фотографій. "
    "Згенеровані зразки зберігаються в окремій галереї.":
        "Click “Generate AI variants” and pick a pose. LazyRef uses that guide to find photos and keeps generated "
        "guides in a separate gallery.",
    "Попередні результати": "Preliminary results",
    "Перші збіги можна відкрити, поки пошук триває. Нові кадри можуть змінити добірку й порядок фото. "
    "Після завершення пошуку можна додати фото до обраного або обрізати його.":
        "You can open early matches while the search continues. New matches may change which images appear and in "
        "what order. Once the search finishes, you can add a photo to your favorites or crop it.",
    "Як оцінити результати": "How to read your results",
    "Увімкни «Перевірку джерела», якщо важливе походження фото. Це додаткова перевірка, яка не гарантує "
    "автентичності. Кількість збігів залежить від запиту та фільтрів.":
        "Turn on “Source verification” if photo origin matters. This extra check cannot guarantee authenticity. "
        "The number of matches depends on your query and filters.",
    "Перший пошук": "First search",
    "Джерела й ключі API": "Sources and API keys",
    "Як підключити фотокаталоги": "How to connect photo catalogs",
    "Відкрий «Налаштування → Пошук і підключення». У полі «Алгоритм агента» вибери «Широкий пошук · новий». "
    "Увімкни потрібні джерела й натисни «Зберегти».":
        "Open Settings → Search and connection. Set “Agent algorithm” to “Wide search · new”. Enable the sources "
        "you want and click “Save”.",
    "Що працює без ключів": "What works without keys",
    "«Відкриті фотокаталоги» додають Wikimedia Commons і Openverse. Без реєстрації в Openverse діє нижчий "
    "ліміт запитів.":
        "“Open photo catalogs” adds Wikimedia Commons and Openverse. Openverse allows fewer requests without "
        "registration.",
    "У «Музейних колекціях» обери «Архівні фотографії», «Твори мистецтва» або обидві категорії. Art Institute "
    "of Chicago і The Met не потребують ключів. Обидва музеї й відкриті фотокаталоги отримують лише текст.":
        "In “Museum collections”, choose “Archival photographs”, “Artworks” or both. The Art Institute of Chicago "
        "and The Met need no keys. Both museums and the open photo catalogs receive text only.",
    "Власні ключі для ширшого пошуку": "Personal keys for a wider search",
    "Кожен користувач реєструє власні ключі. Для Pexafy ключ обов’язковий. Для Openverse реєстрація потрібна "
    "лише для вищого ліміту. Можна підключити один сервіс або обидва.":
        "Register your own credentials for each service you want. Pexafy requires a key. Openverse only requires "
        "registration for a higher limit. You can set up either service or both.",
    "LazyRef зберігає ключі в диспетчері облікових даних Windows для поточного користувача. Не ділися ключами "
    "й не вставляй їх в опис пошуку або у файли програми.":
        "LazyRef saves credentials in Windows Credential Manager for the current user. Keep keys private and out "
        "of search descriptions and program files.",
    "Як виконати команди нижче": "How to run the commands below",
    "Відкрий папку програми кнопкою нижче. В адресному рядку Провідника введи powershell і натисни Enter. "
    "Скопіюй у це вікно команду для обраного сервісу й натисни Enter.":
        "Open the program folder below. In the File Explorer address bar, type powershell and press Enter. Paste "
        "the command for your chosen service into that window and press Enter.",
    "Відкрити папку програми": "Open program folder",
    "Папка цієї копії LazyRef": "This copy of LazyRef",
    "Pexafy · пошук за описом і фото": "Pexafy · search by text and image",
    "1. Виконай команду й дочекайся запиту «Pexafy API key».":
        "1. Run this command and wait for the “Pexafy API key” prompt.",
    "2. Увійди в Pexafy або зареєструйся. Вибери «Pexafy API», натисни «Create API Key», потім «Copy key». "
    "Встав ключ у PowerShell, коли з’явиться запит, і натисни Enter. Символи залишаться прихованими.":
        "2. Sign in to Pexafy or create an account. Choose “Pexafy API”, click “Create API Key”, then “Copy key”. "
        "Paste the key at the PowerShell prompt and press Enter. The characters will stay hidden.",
    "Створити ключ на сайті Pexafy ↗": "Create a key on Pexafy ↗",
    "3. Знову відкрий налаштування, увімкни «Пошук у Pexafy» й збережи зміни. Ця команда перевіряє доступ і "
    "кількість використаних запитів.":
        "3. Reopen Settings, enable “Search Pexafy” and save. This command checks access and usage.",
    "За замовчуванням Pexafy отримує лише опис. Якщо обрати «лише фото» або «фото й опис» над кнопкою пошуку, "
    "сервіс отримає зменшену копію зразка без метаданих. Наступний пошук знову почнеться з «лише опис».":
        "Pexafy defaults to text only. If you choose “image only” or “image and text” above the search button, it "
        "receives a smaller copy of the reference without metadata. Each new search defaults to text only.",
    "Openverse · вищий ліміт запитів": "Openverse · higher request limit",
    "1. Один раз виконай команду реєстрації та введи свою електронну адресу. LazyRef збереже дані доступу "
    "автоматично.":
        "1. Run the registration command once and enter your email address. LazyRef saves the credentials "
        "automatically.",
    "2. Перейди за посиланням у листі Openverse. До підтвердження пошти діє анонімний ліміт. Перевір стан "
    "реєстрації цією командою.":
        "2. Follow the link in the Openverse email. The anonymous limit applies until you verify your email. Run "
        "this command to check your registration.",
    "3. Переконайся, що біля «Openverse email verified» стоїть True. Знову відкрий налаштування, увімкни "
    "«Відкриті фотокаталоги» й збережи зміни.":
        "3. Look for True next to “Openverse email verified”. Reopen Settings, enable “Open photo catalogs” and "
        "save.",
    "Якщо ключ уже збережено, достатньо команди перевірки. Кожен сервіс має власні ліміти. Додаткові джерела "
    "розширюють вибір, але не гарантують більше збігів.":
        "If a key is already saved, just run the check command. Each service has its own limits. More sources give "
        "you a wider selection but do not guarantee more matches.",
    "Копіювати": "Copy",
    "Скопійовано": "Copied",
    "Не вдалося відкрити посилання або папку. Скопіюй адресу й відкрий її вручну.":
        "Could not open the link or folder. Copy the address and open it manually.",
    "У цій копії бракує файлів для налаштування ключів. Скористайся повною збіркою LazyRef або вихідним кодом "
    "із папкою tools.":
        "This copy is missing key setup files. Use a complete LazyRef build or the source package with its tools "
        "folder.",
    "Копіювати команду · {command}": "Copy command · {command}",
    "Агент Codex · пошук зображень": "Codex agent · image search",
    "ШІ-зразок → реальні фото": "AI pose guide → real photos",
    "Зображення → референси": "Image → references",
    "Обери фото з комп’ютера або галереї. Уточни, що знайти за зразком, і натисни «Знайти референси».":
        "Choose a photo from your computer or the galleries. Describe what to look for and click “Find references.”",
    "Результати й галереї": "Results and galleries",
    "Кнопка «Відкрити папку» покаже файли поточної добірки. У «Галереях» можна переглянути збережені фото й ШІ-зразки.":
        "Click “Open folder” to see the current results on disk. Open “Galleries” to browse saved photos and AI guides.",
    "Не показувати більше": "Don't show again",
    "Зрозуміло": "Got it",
    "Закрити": "Close",

    # Settings
    "Пошук неповний. Використовую лише успішно перевірені мініатюри. Причина: {reason}":
        "Search incomplete. Using only successfully screened thumbnails. Reason: {reason}",
    "Пошук неповний.": "Search incomplete.",
    "Codex не виконав пошук. Непідтверджені адреси не приймаються.":
        "Codex did not run the search. Unconfirmed URLs were skipped.",
    "Некоректна відповідь пошукового агента.": "The search agent returned an invalid response.",
    "Неповний відбір мініатюр. Завершені результати збережено.":
        "Thumbnail screening was incomplete. Completed results were saved.",
    "Не вдалося зіставити попередній відбір із фото.": "Could not match the screening results to the photos.",
    "Некоректні обмеження джерел у відповіді Codex.": "Codex returned invalid source restrictions.",
    "Неповний пошук · результати: {count} із {requested}": "Partial search · results: {count} of {requested}",
    "Налаштування LazyRef": "LazyRef settings",
    "Мова інтерфейсу": "Interface language",
    "Відкрити інструкцію": "Open quick start guide",
    "Пошук і підключення": "Search and connection",
    "Посилений відсів повторів": "Enhanced duplicate filtering",
    "Додатково порівнює перевірені фото з помірним обрізанням або водяним знаком. Локально, без окремих викликів Codex.":
        "Checks for near-duplicates among reviewed photos, including moderate crops or watermarks. Runs locally.",
    "Довша сторона ≥ 1200 px, коротша ≥ 800 px. Без збільшення маленьких фото.":
        "Minimum dimensions are 1200 px on the long side and 800 px on the short side.",
    "Широкий пошук · новий": "Wide search · new",
    "Відкриті фотокаталоги": "Open photo catalogs",
    "Пошук у Pexafy": "Search Pexafy",
    "Музейні колекції": "Museum collections",
    "Архівні фотографії": "Archival photographs",
    "Твори мистецтва": "Artworks",
    "Твір мистецтва": "Artwork",
    "Архівне фото": "Archival photo",
    "Живопис": "Painting",
    "Рисунок": "Drawing",
    "Скульптура": "Sculpture",
    "Автор · {creator}": "Artist · {creator}",
    "Пози, рух та історичний одяг.": "Poses, movement and historical clothing.",
    "Живопис, рисунки та скульптури.": "Paintings, drawings and sculptures.",
    "Art Institute of Chicago та The Met отримують лише короткий текстовий запит. "
    "LazyRef добирає зображення з відкритим доступом.":
        "The Art Institute of Chicago and The Met receive only a short text query. "
        "LazyRef selects open access images.",
    "Параметри пошуку в музеях мають бути ON або OFF.": "Museum search settings must be ON or OFF.",
    "Шукаю твори мистецтва в {catalogue}…": "Searching for artworks in {catalogue}…",
    "Шукаю архівні фото в {catalogue}…": "Searching for archival photos in {catalogue}…",
    "Відкриті каталоги додали {count} кандидатів.": "Open catalogs added {count} candidates.",
    "Ключ Pexafy збережено у Windows.": "Pexafy key saved in Windows.",
    "Потрібен ключ Pexafy.": "A Pexafy key is required.",
    "Не вдалося прочитати ключ Pexafy у Windows.": "Could not read the Pexafy key in Windows.",
    "Pexafy отримує текст із плану пошуку. Передавання зменшеного фото можна "
    "вибрати окремо для кожного пошуку зі зразком.":
        "Pexafy receives text from the search plan. For each search with a reference, "
        "you can choose to send a smaller copy of the image.",
    "Що надіслати в Pexafy": "What to send to Pexafy",
    "Pexafy · лише опис": "Pexafy · text only",
    "Pexafy · лише фото": "Pexafy · image only",
    "Pexafy · фото й опис": "Pexafy · image and text",
    "У Pexafy буде надіслано зменшену копію зразка без метаданих.":
        "A smaller copy of the reference will be sent to Pexafy without metadata.",
    "Знайди фото зі схожим ракурсом і композицією зразка.":
        "Find photos with a similar angle and composition to the reference.",
    "Невідомий режим Pexafy.": "Unknown Pexafy mode.",
    "Обери зображення для пошуку в Pexafy.": "Select an image for Pexafy search.",
    "Codex шукає зображення у вебі за описом.": "Codex searches the web for images matching your description.",
    "Pexafy шукає за описом…": "Searching Pexafy by text…",
    "Pexafy шукає за зразком…": "Searching Pexafy by image…",
    "Pexafy шукає за зразком і описом…": "Searching Pexafy by image and text…",
    "Ключ Openverse збережено у Windows.": "Openverse key saved in Windows.",
    "Openverse без ключа має нижчий ліміт запитів.": "Openverse has a lower request limit without a key.",
    "Не вдалося прочитати ключ Openverse у Windows.": "Could not read the Openverse key in Windows.",
    "У широкому пошуку LazyRef використовує Wikimedia Commons та Openverse. "
    "Обидва сервіси отримають короткий текстовий запит із плану пошуку без зображення. "
    "Openverse не схвалював і не сертифікував LazyRef.":
        "LazyRef uses Wikimedia Commons and Openverse in wide search. Both services receive a short text query "
        "from the search plan without your image. Openverse has not endorsed or certified LazyRef.",
    "Шукаю додаткові фото у Wikimedia Commons та Openverse…":
        "Searching Wikimedia Commons and Openverse for more photos…",
    "Каталог {catalogue} недоступний. Продовжую пошук в інших джерелах.":
        "{catalogue} is unavailable. Continuing with other sources.",
    "Каталог {catalogue} перевантажений. Продовжую пошук в інших джерелах.":
        "{catalogue} is busy. Continuing with other sources.",
    "{catalogue} досяг ліміту запитів (HTTP 429). Продовжую пошук в інших джерелах.":
        "{catalogue} rate limit reached (HTTP 429). Continuing with other sources.",
    "Не вдалося авторизуватися в {catalogue}. Продовжую пошук в інших джерелах.":
        "Could not authenticate with {catalogue}. Continuing with other sources.",
    "Відкриті фотокаталоги додали {count} кандидатів.": "Open photo catalogs added {count} candidates.",
    "Пошук у фотокаталогах має бути ON або OFF.": "Photo catalog search must be ON or OFF.",
    "Новий: максимум кандидатів": "Wide search candidate limit",
    "Новий: нових детальних оцінок": "Wide search review limit",
    "Знайти codex.exe автоматично": "Find codex.exe automatically",
    "Модель пошуку": "Search model",
    "Модель генерації ШІ-зразків": "AI guide generation model",
    "Скріншот, якщо фото не завантажується": "Try a screenshot when a photo fails to download",
    "Дозволяти художню натуру дорослих (18+)": "Allow artistic nudity (adults only)",
    "Дозволяє нееротичні анатомічні референси дорослих в обох режимах перевірки.":
        "Allows non-erotic adult anatomy references with either source verification setting.",
    "Новий алгоритм: збір кандидатів → короткий відбір мініатюр → перевірка джерел і детальний огляд найкращих. "
    "Ліміти — максимуми, а не гарантована кількість фото. Попередній алгоритм доступний для порівняння й повернення до старого пошуку.":
        "Wide search gathers candidates, screens thumbnails, and reviews the best photos and their sources in detail. "
        "The limits cap how many candidates it can process. Choose Legacy search to use the previous algorithm.",
    "Перевірка джерела ON/OFF перемикається в головному вікні. OFF оцінює відповідність пози без перевірки походження. "
    "Скріншот зі сторінки доступний лише при ON. Навіть ON не гарантує автентичність.":
        "Toggle source verification in the main window. With verification OFF, LazyRef reviews the pose only. "
        "Turn verification ON to check photo origins and allow page screenshots. Treat the authenticity assessment as an estimate.",
    "Зберегти": "Save",
    "Скасувати": "Cancel",
    "Некоректні налаштування: {fields}. Застосовано типові значення для цих полів. Перед збереженням "
    "початковий файл буде збережено окремою резервною копією.":
        "Invalid settings: {fields}. Defaults were applied to these fields. "
        "LazyRef will back up the original file before saving changes.",
    "Початкові налаштування збережено: {path}": "Original settings backed up to {path}",
    "Не вдалося зберегти налаштування; поточний пошук доступний.":
        "Could not save settings. You can continue with the current search.",

    # Main window
    "LazyRef — фотореференси для художників": "LazyRef — photo references for artists",
    "Знайди позу. Почни малювати.": "Find a pose. Start drawing.",
    "Галереї": "Galleries",
    "Усі збережені референси й ШІ-зображення, включно з архівами":
        "Browse all saved references and AI images, including archived images",
    "Відкрити папку": "Open folder",
    "Відкрити папку поточної добірки; до першого пошуку — папку збереження":
        "Open the current results folder or the save folder before your first search",
    "Налаштування": "Settings",
    "НОВА ДОБІРКА": "NEW SEARCH",
    "Що шукаємо?": "What should we find?",
    "Опиши позу, ракурс і важливі деталі.": "Describe the pose, camera angle, and important details.",
    "Опис референсу": "Reference description",
    "Чоловік навпочіпки, корпус у ¾, руки витягнуті до камери біля підлоги…":
        "A man squatting in three-quarter view, arms reaching toward the camera near the floor…",
    "Кількість референсів": "Number of references",
    "Менше референсів": "Fewer references",
    "Більше референсів": "More references",
    "Обрати зображення з галереї": "Choose an image from the gallery",
    "Обрати фото з комп’ютера": "Choose a photo from your computer",
    "Перевірка джерела ON OFF": "Toggle source verification",
    "ON: перевіряти походження й ознаки генерації. OFF: оцінювати позу; джерело необов’язкове, результати неперевірені.":
        "ON checks photo origins and signs of AI generation. OFF reviews pose matches only.",
    "Перевірка джерела: {state}": "Source verification: {state}",
    "Перевірка походження та фотографічності.": "Check the origin and photographic qualities.",
    "Лише відповідність пози. Походження не перевірено.": "Review the pose only. Image origins are unverified.",
    "Точний опис · попередній": "Exact description · legacy",
    "Поза й анатомія · новий": "Pose and anatomy · new",
    "Власні пріоритети": "Custom priorities",
    "Перед пошуком з’явиться список умов: обери обов’язкові, бажані й ті, що можна не враховувати.":
        "Before searching, mark each condition as required, preferred, or ignored.",
    "ШІ-варіантів": "AI variants",
    "Кількість ШІ-варіантів": "Number of AI variants",
    "Менше ШІ-варіантів": "Fewer AI variants",
    "Більше ШІ-варіантів": "More AI variants",
    "Відкрити ШІ-зразки": "Open AI guides",
    "Відкрити збережену добірку без повторної генерації": "Open a saved set of AI guides",
    "Папка збереження": "Save folder",
    "Куди зберігати референси": "Choose where to save references",
    "Обери папку для результатів.": "Choose a folder for the results.",
    "Знайти референси  →": "Find references  →",
    "Створити ШІ-варіанти  →": "Generate AI variants  →",
    "Зупинити пошук": "Stop search",
    "Через твій Codex. Описи й зображення обробляються у хмарі.":
        "Codex processes your descriptions and images in the cloud.",
    "Референси": "References",
    "З налаштувань Codex": "Use Codex default",
    "LazyRef використовує модель із налаштувань Codex.": "LazyRef uses the model configured in Codex.",
    "Рівень міркування": "Reasoning effort",
    "Рівень для пошуку й генерації. Sol 6.2 та Astra 6.3 починають із Medium і запам’ятовують вибір окремо.":
        "Applies to search and generation. Sol 6.2 and Astra 6.3 each start at Medium and remember your choice separately.",
    "Повторити пошук": "Repeat search",
    "Новий пошук обраною моделлю й рівнем міркування за попереднім описом і зразком. Попередня добірка залишається у своїй папці.":
        "Run the search again with the original description and guide, using the selected model and reasoning effort.",
    "Інформація про пошук": "Search information",
    "Розгорнути або згорнути інформацію про пошук": "Expand or collapse search information",
    " · Згорнути": " · Collapse",
    " · Розгорнути": " · Expand",
    "Обери модель й рівень та повтори пошук. Опис і зразок залишаться тими самими; попередні результати не використовуються.":
        "Choose a model and reasoning effort to run a fresh search with the same description and guide.",
    "Це займе більше часу. Хочете перервати пошук?": "The search is taking longer than expected.",
    "Очікування триває. Автоматична зупинка — після 500 секунд поточного виклику.":
        "This call automatically stops after 500 seconds.",
    "Перервати пошук": "Cancel search",
    "Обраний зразок\nУ добірці нижче — знайдені референси.": "Selected guide\nMatching references appear below.",
    "Обрати інший зразок": "Choose another guide",
    "Почни з того, що уявляєш": "Describe the pose you have in mind",
    "Опиши референс — агент шукатиме зображення,\nперевірятиме їх і уточнюватиме пошук до добірки.":
        "Codex will find photos, review them, and refine the search to build your results.",
    "Поза навпочіпки": "Squatting pose",
    "Людина сидить навпочіпки, видно все тіло, ракурс збоку": "A person squatting, full body, side view",
    "Руки в перспективі": "Foreshortened arms",
    "Людина простягає руку до камери, кисть на передньому плані":
        "A person reaching toward the camera, with the hand in the foreground",
    "Готова до пошуку": "Ready to search",
    "Показати перебіг пошуку": "Show search activity",
    "Оцінка ШІ не є підтвердженням походження фото.": "Photo origins are estimated by AI.",
    "Створи ШІ-варіанти, обери позу й шукай референси через Codex.":
        "Generate AI variants, choose a pose, and use Codex to find references.",
    "Обери фото з комп’ютера або галереї та опиши, що потрібно знайти. Власне фото збережеться в галереї як копія.":
        "Choose a photo from your computer or gallery and describe what to look for. Imports are copied to your gallery.",
    "Codex шукає зображення у вебі за описом. Окремі бібліотеки й API-ключі не потрібні.":
        "Codex searches the web for images that match your description.",
    "Обери зображення повторно": "Choose the image again",
    "Перевір параметри": "Check search settings",
    "Пошук триває. Складні пози можуть потребувати кількох хвилин.":
        "Search in progress. Complex poses may take a few minutes.",
    "Попередні результати ({count}) · Під час пошуку добірка й порядок фото можуть змінитися.":
        "Preliminary results ({count}) · The selection and order may change as the search continues.",
    "Шукаю референси…": "Finding references…",
    "Модель Codex: {model}": "Codex model: {model}",
    "з налаштувань Codex; у LazyRef не вказана": "from Codex settings",
    "Рівень міркування: {effort}": "Reasoning effort: {effort}",
    "Пріоритети: {profile}": "Priorities: {profile}",
    "OFF — походження не перевірено": "OFF — origin unverified",
    "Не вдалося повторити пошук": "Could not repeat the search",
    "Повторний пошук: попередній опис і зразок, без використання попередніх результатів.":
        "Started a fresh search using the previous description and guide.",
    "Уточни умови пошуку. Поки вікно відкрите, Codex не працює.":
        "Review the search conditions. Codex is paused while the editor is open.",
    "Зупиняю… Уже завершені результати буде збережено.": "Stopping… Completed results will be saved.",

    "ШІ-варіантів: {variants} · реальних фото після вибору: {photos}":
        "AI variants requested: {variants} · real photos to find after selection: {photos}",
    "Створюю ШІ-варіанти…": "Generating AI variants…",
    "Модель генерації ШІ-зразків: {model} · {effort}": "AI guide generation model: {model} · {effort}",
    "Обери збережені ШІ-зразки": "Choose saved AI guides",
    "ШІ-зразки LazyRef (generation.json)": "LazyRef AI guides (generation.json)",
    "Не вдалося відкрити зразки": "Could not open AI guides",
    "Відкрито збережені ШІ-зразки. Нових викликів генератора немає.": "Opened saved AI guides.",
    "ШІ-варіантів доступно: {count} · запитано: {requested}. Обери зразок для пошуку фото.":
        "AI variants available: {count} · requested: {requested}. Choose a guide to find photos.",
    "ШІ-варіантів створено: {count} із {requested}. Обери зразок для пошуку фото.":
        "Generated {count} of {requested} AI variants. Choose a guide to find photos.",
    "Згенеровані зразки · це не справжні фотографії": "AI-generated pose guides",
    "ШІ-зразки поки не створено": "No AI guides available",
    "Можна повторити генерацію або перейти до пошуку за описом.":
        "Try generating guides again or search using the description.",
    "Генерацію зупинено. Уже створені варіанти збережено; можна обрати будь-який із них.":
        "Generation stopped. You can choose from the variants already saved.",
    "Обери найточнішу позу. ШІ-зразок не буде включено до знайдених фото.":
        "Choose the closest pose to use as a guide for the photo search.",
    "ШІ-ЗРАЗОК ПОЗИ · ВАРІАНТ {index}": "AI POSE GUIDE · VARIANT {index}",
    "Відкрити зразок": "Open guide",
    "Шукати фото з цією позою  →": "Find photos with this pose  →",
    "Обрати ШІ-варіант {index}": "Choose AI variant {index}",
    "Перевір зразок": "Check the guide",
    "ШІ-зразок: {path} · опис: {description}": "AI guide: {path} · description: {description}",

    "Близький збіг": "Close match",
    "Часткова альтернатива": "Partial match",
    "Походження не перевірено": "Origin unverified",
    "Фото: {creator}": "Photo by {creator}",
    "{reason}\n\nВідмінності: {misses}": "{reason}\n\nDifferences: {misses}",
    "Не підтверджено: {criteria}": "Unconfirmed criteria: {criteria}",
    "Відмінності в деталях: {details}": "Differences in details: {details}",
    "Зображення можна відкрити кнопкою нижче.": "Use the button below to open the image.",
    "Відкрити фото": "Open photo",
    "Джерело": "Source",
    "{notes}\nВідомості джерела не гарантують автентичність.": "{notes}\nTreat the source information as one clue about authenticity.",
    "Близьких: {close} · часткових: {partial} · запитано: {requested} · оцінено: {examined}":
        "Close matches: {close} · partial matches: {partial} · requested: {requested} · reviewed: {examined}",
    "Збережено {count} із {requested} · оцінено {examined} · повторів {duplicates}":
        "Saved {count} of {requested} · reviewed {examined} · duplicates {duplicates}",
    " · посилань без фото: {count}": " · links only: {count}",
    "Пошук зупинено.": "Search stopped.",
    "Пошук не завершено.": "Search did not finish.",
    "Кандидатів: {discovered} · відбір мініатюр: {screened} · оцінок із кешу: {reused}":
        "Candidates: {discovered} · thumbnails screened: {screened} · cached assessments: {reused}",
    "OFF · Походження не перевірено": "OFF · origin unverified",
    "Посилений відсів повторів: {dedup} · повторів: {duplicates} · Висока роздільність: {quality}":
        "Enhanced duplicate filtering: {dedup} · duplicates: {duplicates} · high resolution: {quality}",
    " · замалих фото відсіяно: {count}": " · low-resolution photos removed: {count}",
    "Модель цієї спроби: {model} · {effort}": "Model used: {model} · {effort}",
    "Відповідних референсів поки не знайдено": "No matching references found yet",
    "Переглянута вибірка не дала достатніх збігів.\nСлабкі результати не додано до добірки; подробиці — у звіті пошуку.":
        "The reviewed photos did not match closely enough. See the search report for details.",
    "Кандидати збережені, аналіз не завершено": "Candidates saved, review incomplete",
    "Фото вже є на комп’ютері. Натисни «Повторити аналіз»,\nщоб оцінити їх без нового пошуку.":
        "Click “Resume review” to assess the photos already saved on your computer.",
    "Оцінки збережені, добірка очікує експорту": "Assessments saved, export pending",
    "Натисни «Повторити збереження», щоб створити добірку\nз уже оцінених фото без нового виклику Codex.":
        "Click “Retry save” to export the photos that have already been reviewed.",
    "Близькі пози — оточення й одяг можуть відрізнятися": "Close poses · setting and clothing may vary",
    "Близькі збіги — усі ключові ознаки": "Close matches · all key criteria met",
    "Часткові збіги — підтверджено не всі умови": "Partial matches · some criteria are unconfirmed",
    "Порівняно позу зразка з {count} фото. Замін у добірці — {changed}.":
        "Compared the reference pose with {count} photos. Replacements in the selection — {changed}.",
    "На зразку замало надійних орієнтирів для порівняння пози. Застосовано звичайний відбір.":
        "Too few reliable landmarks in the reference pose. Used the standard selection.",
    "На знайдених фото замало видимих орієнтирів для порівняння пози.":
        "Too few visible landmarks in the results to compare poses.",
    "Щоб не затримувати пошук, добірку збережено до завершення порівняння поз.":
        "Saved the selection without waiting for the pose comparison.",
    "Локальне порівняння поз недоступне. Застосовано звичайний відбір.":
        "Local pose comparison unavailable. Used the standard selection.",
    "За позою на зразку уточнено вибір {count} фото.":
        "The reference pose helped select {count} photos.",
    "Результати: {count} із {requested}": "Results: {count} of {requested}",
    "Зупинено. Уже оцінені фото й звіт збережено.": "Search stopped. Reviewed photos and the report were saved.",
    "Знайдено близьких збігів: {count}. Часткові альтернативи — окремо в partial.":
        "Close matches found: {count}. Partial matches are saved in the partial folder.",
    "Знайдено близьких збігів: {count}. Посилання й пояснення — у звіті.":
        "Close matches found: {count}. See the report for links and assessments.",
    "Близьких збігів не знайдено. Нижче лише часткові альтернативи; файли — у папці partial.":
        "Partial matches are shown below and saved in the partial folder.",
    "Фото не завантажені. Збережено посилання на роботи для ручного перегляду.":
        "Source links are available for review in your browser.",
    "Збігів недостатньо. Спробуй ширший опис або інше джерело.":
        "Too few matches. Try a broader description or a different source.",
    "Посилання для ручного перегляду": "Links to review in your browser",
    "Переглянути збережені посилання ({count})": "View saved links ({count})",
    "Роботи з обмеженим доступом": "Images with restricted access",
    "Відкрити на DeviantArt": "Open on DeviantArt",

    "Повторити аналіз": "Resume review",
    "Повторити аналіз ({count})": "Resume review ({count})",
    "Повторити збереження": "Retry save",
    "Відновимо готові оцінки. Якщо потрібно оцінити більше фото, спершу запитаємо.":
        "LazyRef will recover existing assessments and ask before reviewing additional photos.",
    "Зберегти вже оцінені фото та звіт. Новий виклик Codex не потрібен.":
        "Save reviewed photos and their report locally.",
    # Resume a saved review
    "Незавершені добірки": "Pending reviews",
    "Продовжити аналіз або збереження фото без нового пошуку.":
        "Resume reviewing or exporting photos without starting another search.",
    "Шукаю незавершені добірки…": "Looking for pending reviews…",
    "Оцінено {count} із {total}": "Reviewed {count} of {total}",
    "Скільки фото передати Codex для аналізу? Модель — {model}.":
        "How many photos should Codex review with {model}?",
    "Інший рівень міркування може вимагати повторної оцінки фото й додаткових токенів.":
        "Changing the reasoning level may require reviewing photos again and using additional tokens.",
    "Для аналізу потрібно більше фото, ніж очікувалося. Це використає додаткові токени.":
        "More photos need review than expected. This will use additional tokens.",
    "Збережений {level} · {count} фото": "Saved {level} · {count} to review",
    "Поточний {level} · {count} фото": "Current {level} · {count} to review",
    "Кількість фото для аналізу змінилася. Відкрий добірку повторно.":
        "The number of photos to review changed. Open the saved review again.",
    "Збережені кандидати та добірки": "Saved candidates and results",
    "Продовжити аналіз фото": "Resume photo review",
    "Збережений опис, пріоритети й зразок залишаються тими самими. Спочатку перевіримо фото й відновимо готові оцінки у фоні. "
    "Якщо всі оцінки готові, повторюється лише збереження файлів.":
        "LazyRef checks the photos and recovers completed assessments in the background. "
        "If every photo has been reviewed, it retries the export.",
    "очікує перевірки: {count}": "{count} awaiting review",
    "очікує збереження": "awaiting export",
    "У цій папці немає незавершених оцінок або добірок, що очікують збереження.":
        "No pending reviews or exports in this folder.",
    "Відкрити review.json…": "Open review.json…",
    "Продовжити": "Continue",
    "Обери збережений аналіз": "Choose a saved review",
    "Аналіз LazyRef (review.json)": "LazyRef review (review.json)",
    "Кількість у збереженому запиті має бути від 1 до 40.": "The saved request must specify between 1 and 40 references.",
    "Некоректний режим перевірки джерел у збереженому запиті.": "The saved request has an invalid source verification setting.",
    "Не вдалося відкрити збережений аналіз": "Could not open the saved review",
    "Перевіряю збережені фото…": "Checking saved photos…",
    "Перевіряю збережені фото й відновлюю готові оцінки у фоні.":
        "Checking saved photos and recovering completed assessments in the background.",
    "Аналізую збережені фото…": "Reviewing saved photos…",
    "Зберігаю добірку…": "Saving results…",
    "Продовжую аналіз за збереженим описом, пріоритетами й зразком.":
        "Continuing the review with the saved description, priorities, and guide.",
    "Повторюю збереження вже оцінених фото без виклику Codex.":
        "Retrying the local export of reviewed photos.",

    "Windows не вдалося відкрити папку: {path}": "Windows could not open the folder: {path}",
    "Обери фото для пошуку референсів": "Choose a photo to find references",
    "Зображення (*.png *.jpg *.jpeg *.webp)": "Images (*.png *.jpg *.jpeg *.webp)",
    "Не вдалося імпортувати фото: {error}": "Could not import the photo: {error}",
    "Фото скопійовано в галерею. Оригінал залишився на місці.": "A copy of the photo was added to the gallery.",
    "Не вдалося обрати зразок": "Could not select this guide",
    "Зображення готове до пошуку": "Image ready for search",
    "Уточни, що саме знайти за зразком,\nі натисни «Знайти референси».":
        "Describe what to find in the guide and click “Find references.”",
    "Новий пошук за обраним зображенням або фрагментом.": "Start a new search using the selected image or crop.",
    "Наприклад: черевики в такому ракурсі, як на обраному фрагменті":
        "For example, boots from the same angle as in the selected crop",
    "Прибрати": "Clear",
    "Зняти вибір зображення. Файл залишиться в галереї.": "Clear the selection and keep the image in the gallery.",
    "Для пошуку\n{filename}": "Search input\n{filename}",
    "Обери режим пошуку й уточни опис.": "Choose a search mode and refine the description.",
    "Вибір зображення знято.": "Image selection cleared.",
    "Зразок обрано з галереї. Генерація не потрібна; пошук почнеться після натискання кнопки.":
        "Guide selected from the gallery. Click “Find references” to start the search.",
    "Обрізану копію збережено в галереї: {path}": "Cropped copy saved to the gallery: {path}",
    "Зображення переміщено до Кошика: {filename}": "Moved image to the Recycle Bin: {filename}",

    # Galleries, cropping, and collections
    "LazyRef — галереї": "LazyRef — galleries",
    "Твої зображення": "Your images",
    "Мої добірки…": "My collections…",
    "Оновити": "Refresh",
    "Збережені добірки й ШІ-зразки з поточних папок та архівів.":
        "Browse saved references and AI guides from current and archived folders.",
    "Пошук за описом, моделлю, файлом, музеєм або автором…": "Find by description, model, filename, museum or artist…",
    "Пошук у галереях": "Search galleries",
    "Усі папки": "All folders",
    "Поточні": "Current",
    "Архів": "Archive",
    "Лише обране": "Favorites only",
    "Показати лише обрані зображення": "Show favorite images only",
    "Зірочки з обох галерей, включно з архівними фото": "Favorites from both galleries, including archived images",
    "Фільтр за добіркою": "Filter by collection",
    "Усі зображення": "All images",
    "Обране й добірки недоступні: {error}": "Favorites and collections are unavailable: {error}",
    "Зірочка — обране. ПКМ → добірки, пошук за фото, обрізання, знайти файл або видалити до Кошика.":
        "Click the star to add an image to Favorites. Right-click for collections, search, crop, locate, or delete.",
    "Переглядаю збережені добірки й архіви…": "Scanning saved results and archives…",
    "Обрізану копію збережено. Можна обрати її для пошуку; оригінал незмінний.":
        "Cropped copy saved. You can select it for a search.",
    "Знайдено {count} зображень.": "Images found: {count}.",
    "Пропущених записів або недоступних папок: {count}.": "Skipped records or inaccessible folders: {count}.",
    "Зображення переміщено до Кошика. Після відновлення натисни «Оновити».":
        "Image moved to the Recycle Bin. Click “Refresh” after restoring it.",
    "Зображень: {count} із {total} · в архіві: {archived}": "Images: {count} of {total} · archived: {archived}",
    "Сторінка {page} із {pages}": "Page {page} of {pages}",
    "Збережених зображень поки немає.": "No saved images yet.",
    "За цим фільтром нічого не знайдено.": "No images match these filters.",
    "← Назад": "← Previous",
    "Далі →": "Next →",
    "ШІ-зображення": "AI images",
    "Референс": "Reference",
    " · фрагмент": " · crop",
    "Мініатюра недоступна": "Thumbnail unavailable",
    "Права кнопка: обрати для пошуку, добірки, обрізати, знайти файл або видалити":
        "Right-click for search, collections, crop, locate, or delete",
    "Добірки: {names}": "Collections: {names}",
    "Відкрити зображення": "Open image",
    "Обрати для пошуку": "Use for search",
    "Шукати референси за цим зображенням": "Find references using this image",
    "Прибрати з обраного": "Remove from Favorites",
    "Додати в обране": "Add to Favorites",
    "Додати до добірок…": "Add to collections…",
    "Знайти зображення": "Locate image",
    "Видалити": "Delete",
    "Перемістити цей файл до Кошика Windows": "Move this file to the Windows Recycle Bin",
    "Це службова копія збереженого аналізу. Видалення недоступне, "
    "щоб не пошкодити відновлення добірки.":
        "This working copy is required to recover the saved review.",
    "Не вдалося виконати дію": "Could not complete the action",
    "Не вдалося відкрити папку зображення.": "Could not open the image folder.",
    "Не вдалося відкрити зображення.": "Could not open the image.",
    "Не вдалося перемістити файл до Кошика. Файл залишено на місці.":
        "Could not move the file to the Recycle Bin. The file is still in its original location.",
    "Зображення завелике для мініатюри": "Image too large to preview",
    "Непідтримуване зображення": "Unsupported image",
    "Файл змінився після відкриття галереї. Натисни «Оновити».": "This file has changed. Click “Refresh” in the gallery.",
    "Файл поза папкою галереї.": "The file is outside the gallery folder.",
    "Посилання на інші файли або папки не підтримуються.": "Choose a file or folder directly.",
    "Зображення недоступне або має непідтримуваний формат.": "The image is unavailable or has an unsupported format.",

    "Обрізати й зберегти копію": "Crop and save a copy",
    "Виділи потрібний фрагмент": "Select an area to crop",
    "Намалюй рамку мишею. Перетягни її або потягни за кути й краї. Оригінал залишиться незмінним.":
        "Drag to draw a selection. Move it by dragging inside, or resize it using the corners and edges.",
    "Що шукатимемо за фрагментом? (можна дописати пізніше)": "What should we look for in this crop? (Optional)",
    "Наприклад: черевики в такому ракурсі": "For example, boots from this angle",
    "Скинути рамку": "Reset selection",
    "Зберегти копію": "Save a copy",
    "Зберегти й обрати для пошуку": "Save and use for search",
    "Фрагмент: {width} × {height} px": "Crop: {width} × {height} px",
    "Виділи область не менше {side} × {side} px.": "Select an area of at least {side} × {side} px.",
    "Для обрізання потрібен файл до 50 МБ.": "Choose a file of 50 MB or less to crop.",
    "Непридатний формат або розмір зображення.": "The image format or size is unsupported.",
    "Зображення завелике для обрізання.": "This image is too large to crop.",
    "Некоректна рамка обрізання.": "Select a valid crop area.",
    "Рамка має бути всередині зображення.": "Keep the selection within the image.",
    "Виділи фрагмент не менше 32 × 32 пікселів.": "Select an area of at least 32 × 32 pixels.",
    "Невідомий тип зображення.": "Unknown image type.",
    "Підпис фрагмента має містити до 2000 символів.": "Enter up to 2,000 characters for the crop description.",
    "Копію можна зберегти лише в локальну папку програми.": "Save the copy in the local LazyRef folder.",
    "Папка копій не може бути посиланням на інший каталог.": "Choose a regular folder to store copies.",
    "Копія завелика для повторного аналізу (до 20 МБ). Виділи меншу область.":
        "The copy exceeds the 20 MB review limit. Select a smaller area.",

    "Добірки для зображення": "Image collections",
    "Мої добірки": "My collections",
    "Додати до добірок": "Add to collections",
    "Познач усі потрібні добірки. Файл залишиться один.":
        "Select all the collections where you want this image to appear.",
    "Створюй добірки для проєктів і деталей: руки, черевики, персонажі…":
        "Create collections for projects or subjects such as hands, boots, or characters.",
    "Добірки зображень": "Image collections",
    "Назва нової добірки": "New collection name",
    "Назва добірки": "Collection name",
    "Створити": "Create",
    "Перейменувати": "Rename",
    "Видалити добірку": "Delete collection",
    "Видаляє лише добірку. Фото залишаються на місці.": "Delete the collection and keep its photos.",
    "Зняття позначки або видалення добірки не видаляє фотографій.":
        "Photos remain in the galleries when removed from a collection.",
    "Створи першу добірку вище.": "Enter a name above to create your first collection.",
    "Введи назву добірки.": "Enter a collection name.",
    "Назва добірки має містити від 1 до 80 видимих символів.": "Use 1 to 80 visible characters for the collection name.",
    "Обране та добірки зберігаються лише локально.": "Favorites and collections are stored locally.",
    "Папка обраного не може бути посиланням на інший каталог.": "Use a regular folder to store favorites.",
    "Непридатний службовий файл добірок.": "Invalid collections data file.",
    "Файл добірок недоступний або завеликий.": "The collections file is unavailable or too large.",
    "Невідомий формат файлу добірок; його залишено без змін.": "Unknown collections file format.",
    "Непідтримуваний формат файлу добірок; його залишено без змін.": "Unsupported collections file format.",
    "Не вдалося прочитати або зберегти обране й добірки. Попередні дані не перезаписано.":
        "Could not read or save favorites and collections. The previous data was preserved.",
    "Некоректний запис добірки.": "Invalid collection entry.",
    "Неповний запис добірки.": "Incomplete collection entry.",
    "Добірка з такою назвою вже існує.": "A collection with this name already exists.",
    "Добірку вже видалено. Онови список.": "This collection was deleted. Refresh the list.",
    "Некоректна позначка обраного.": "Invalid favorite status.",
    "Некоректний список добірок.": "Invalid collection list.",

    "Власні пріоритети пошуку": "Custom search priorities",
    "Що важливо знайти?": "What matters for this search?",
    "Обери обов’язкові умови, бажані деталі й те, що можна не враховувати. Формулювання можна змінити.":
        "Edit each criterion and choose whether it is required, preferred, or ignored.",
    "Зразок недоступний для попереднього перегляду": "Guide preview unavailable",
    "+ Додати умову": "+ Add criterion",
    "Обов’язково — визначає близький збіг. Бажано — допомагає обрати кращі фото. Не враховувати — не впливає на пошук та оцінку.":
        "Required criteria define a close match. Preferred criteria help rank photos. Ignored criteria are skipped.",
    "Скасувати пошук": "Cancel search",
    "Почати пошук із цими умовами": "Start search with these criteria",
    "Наприклад: черевик спирається на носок": "For example, the boot rests on its toe",
    "Умова пошуку": "Search criterion",
    "Важливість умови": "Criterion priority",
    "Прибрати умову": "Remove criterion",
    "Прибрати цю умову зі списку": "Remove this criterion from the list",
    "Обов’язково": "Required",
    "Бажано": "Preferred",
    "Не враховувати": "Ignore",
    "Додай від 1 до 10 умов пошуку.": "Add 1 to 10 search criteria.",
    "Перевір умови: непорожній опис до 240 символів і вибраний пріоритет.":
        "Enter 1 to 240 characters and choose a priority for each criterion.",
    "Познач хоча б одну умову як «Обов’язково».": "Mark at least one criterion as required.",
    "Власні пріоритети потребують підтвердження умов перед пошуком.": "Confirm your custom criteria before starting the search.",

    # Usage report
    "Витрати Codex": "Codex usage",
    "Облік токенів": "Token usage",
    "Відкрити файл звіту": "Open report file",
    "немає даних": "unavailable",
    " · неповні": " · incomplete",
    "Генерація ШІ-зразків": "AI guide generation",
    "Планування": "Planning",
    "Пошук зображень": "Image search",
    "Попередній відбір мініатюр": "Thumbnail screening",
    "Перевірка джерел": "Source verification",
    "Аналіз фото": "Photo review",
    "Інші виклики": "Other calls",
    "Це токени, повідомлені Codex або OpenAI API. Витрати інструмента генерації зображень та інших "
    "сервісів можуть не мати окремого лічильника в цьому звіті. Це не відсоток ліміту й не сума грошей.":
        "Codex and OpenAI API report token counts. Other tools may report usage separately. These counts do not show charges or credit balances.",
    "Не вдалося записати облік витрат на диск. Показано дані з пам’яті.": "Could not save usage to disk. Showing usage for this session.",
    "Для цього запуску статистику токенів не збережено.": "No token usage was saved for this run.",
    "{title}: викликів не було.": "{title}: zero calls.",
    " (неповні дані)": " (incomplete data)",
    "{title}: {total} токенів за отриманими лічильниками": "{title}: {total} tokens reported",
    "  Вхід: {input} · вихід: {output}": "  Input: {input} · output: {output}",
    "  Із входу — кеш: {cached}; із виходу — міркування: {reasoning}":
        "  Cached input: {cached} · reasoning output: {reasoning}",
    "  Викликів — {count} · з повними лічильниками — {complete}":
        "  Calls — {count} · with complete counts — {complete}",
    "  Облік неповний: невідома витрата незавершених/неповністю звітованих запусків не дорівнює нулю.":
        "  The total may be higher because some calls have missing usage data.",
    "Поточний запуск": "Current run",
    "Попередні спроби цієї добірки (не входять у поточний запуск):": "Previous attempts for these results",
    "Спроба {index}": "Attempt {index}",
    "Разом усі спроби цієї добірки": "Total for all attempts",
    "Генерація обраного пакета зразків — окремо від поточного пошуку:": "Usage for generating the selected AI guides",
    "Раніше створені ШІ-варіанти": "Previously generated AI variants",
    "Це весь пакет варіантів. При повторному пошуку за ним генерація не нараховується заново.":
        "This covers the full batch. Reusing a guide uses search tokens only.",
    "Даних немає: для цього пакета облік не збережено.": "No saved usage data for this batch.",
    "Разом = вхід + вихід. Кеш і міркування повторно не додаються.":
        "Total = input + output. Input includes cached tokens, and output includes reasoning tokens.",

    # Search, generation, and review progress
    "Codex уточнює опис і готує пошукові запити…": "Codex is refining the description and preparing search queries…",
    "Шукаю: {summary}": "Searching for: {summary}",
    "Відхилено позначену генерацію: {title}": "Skipped an image marked as generated: {title}",
    "Фото {width} × {height} px замале: потрібно від 1200 × 800 px (або вертикально).":
        "Photo at {width} × {height} px is too small. Minimum dimensions are 1200 × 800 px in either orientation.",
    "Codex переглядає {count} фото · уже оцінено {examined}": "Codex is reviewing {count} photos · reviewed so far: {examined}",
    "Оцінено {examined} · близьких {close} · часткових {partial} · повторів {duplicates}":
        "Reviewed {examined} · close matches {close} · partial matches {partial} · duplicates {duplicates}",
    "Завантажую кандидат {attempt} · у вибірці {count}…": "Downloading candidate {attempt} · candidates found: {count}…",
    "Пряме завантаження не вдалося. Пробую скріншот фото…": "Download failed. Trying a screenshot…",
    "Цикл агента {stage}/{total} · шукаю нові фото з урахуванням попередніх оцінок…":
        "Agent round {stage}/{total} · finding new photos using earlier assessments…",
    "Близьких збігів поки недостатньо.": "Too few close matches so far.",
    "Переглядаю наступні сторінки…": "Checking more pages…",
    "Шукаю інші формулювання тієї ж сцени…": "Trying other ways to describe the scene…",
    "Оцінюю знайдених кандидатів…": "Reviewing candidates…",
    "Етап {stage}/{total} · нових кандидатів {added}, загалом {count}. Перевіряю фото…":
        "Stage {stage}/{total} · {added} new candidates, {count} total. Checking photos…",
    "Зупиняю пошук і зберігаю вже оцінені фото…": "Stopping the search and saving reviewed photos…",
    "Зберігаю добірку та посилання на джерела…": "Saving photos and source links…",
    "Codex пропонує умови. Потім ти зможеш уточнити їх перед пошуком…":
        "Codex is drafting criteria for you to review before the search…",
    "Codex складає план і описує позу для пошуку…": "Codex is planning the search and describing the pose…",
    "Використовую збережений план того самого запиту й зразка.": "Reusing the saved plan for this request and guide.",
    "Швидкий відбір: {count} мініатюр · уже переглянуто {screened}":
        "Screening {count} thumbnails · screened so far: {screened}",
    "Широкий пошук {round}/{total} · кандидатів {count}/{limit}": "Wide search round {round}/{total} · candidates {count}/{limit}",
    "Завантажую зображення «{title}»": "Downloading “{title}”",
    "Перевіряю джерела відібраних зображень · {count}": "Checking sources for {count} selected images",
    "Детальний аналіз зображень · у групі {count} · нових оцінок {examined}/{limit}":
        "Reviewing {count} images in detail · new assessments {examined}/{limit}",
    "Зберігаю референси та звіт про пошук…": "Saving references and the search report…",
    "сторінка": "page",
    "Codex перевіряє джерело: {host}": "Codex is checking the source: {host}",
    "Codex шукає зображення: {query}": "Codex is searching for images: {query}",
    "Codex створює ШІ-варіант {variant}/{count}. Це може тривати кілька хвилин…":
        "Codex is generating AI variant {variant}/{count}. This may take a few minutes…",
    "Codex повернув {count} файли за один виклик; збережено нових зразків: {saved}.":
        "Codex returned {count} files in one call. New guides saved: {saved}.",
    "Файл ШІ-варіанта знайдено в папці цього запуску Codex.": "Found the generated image in the folder for this Codex run.",
    "Повторний аналіз: {batch} фото · завершено {reviewed} із {pending}. Новий пошук не запускається.":
        "Reviewing {batch} saved photos · completed {reviewed} of {pending}.",
    "Зберігаю добірку з попередніми та новими завершеними оцінками…":
        "Saving results with the completed assessments…",

    "Опиши референс: від 5 до 2000 символів.": "Describe the reference in 5 to 2,000 characters.",
    "Невідомий режим зразка.": "Unknown guide mode.",
    "Обери зображення для пошуку з галереї або комп’ютера.": "Choose an image from the gallery or your computer to search with.",
    "Кількість має бути від 1 до 40.": "Choose between 1 and 40 references.",
    "Ліміт кандидатів має бути від 8 до 120.": "Choose a candidate limit between 8 and 120.",
    "Кількість циклів агента має бути від 1 до 8.": "Choose between 1 and 8 agent rounds.",
    "Обери відомий варіант пріоритетів пошуку.": "Choose an available search priority profile.",
    "Ручні умови потребують режиму «Власні пріоритети».": "Select Custom priorities to use your own criteria.",
    "Невідомий алгоритм пошуку.": "Unknown search algorithm.",
    "Перевірка джерела має бути ON або OFF.": "Set source verification to ON or OFF.",
    "Фільтри повторів і якості мають бути ON або OFF.": "Set the duplicate and resolution filters to ON or OFF.",
    "Новий пошук: 20–300 кандидатів і 8–120 детальних оцінок.":
        "Wide search supports 20–300 candidates and 8–120 detailed assessments.",
    "Пошук за зображенням працює в режимі агента Codex.": "Use Codex agent mode to search by image.",
    "Пошук працює лише через агент Codex.": "Select the Codex agent to search.",
    "Обери рівень міркування: Low, Medium, High або Extra high.": "Choose a reasoning effort of Low, Medium, High, or Extra high.",
    "Опис має містити до 2000 символів.": "Enter a description of up to 2,000 characters.",
    "Обери фото розміром до 20 МБ.": "Choose a photo of 20 MB or less.",
    "Потрібне PNG, JPG або WEBP: від 32 пікселів на сторону, до 40 мегапікселів.":
        "Choose a PNG, JPG, or WEBP at least 32 pixels on each side and up to 40 megapixels.",
    "Обери звичайне фото або окремий кадр замість анімації.": "Choose a still photo or a single animation frame.",
    "Не вдалося прочитати фото. Обери інший файл.": "Could not read this photo. Choose another file.",
    "Копію можна зберегти лише в локальній папці програми.": "Save the copy in the local LazyRef folder.",
    "Зображення-зразок відсутнє або завелике (до 50 МБ).": "The guide is missing or exceeds 50 MB.",
    "Непридатний формат або розмір зображення-зразка.": "The guide image format or size is unsupported.",
    "Не вдалося прочитати зразок. Обери інше зображення.": "Could not read the guide. Choose another image.",
    "Кількість ШІ-варіантів має бути від 1 до 8.": "Choose between 1 and 8 AI variants.",
    "Не вдалося відкрити звіт із ШІ-зразками.": "Could not open the AI guide report.",
    "Це не добірка ШІ-зразків LazyRef.": "Choose a set of AI guides created with LazyRef.",
    "У добірці немає збережених зразків або пошкоджені дані.": "The guide set is empty or its data is damaged.",
    "Некоректний шлях до збереженого ШІ-зразка.": "Invalid path to a saved AI guide.",
    "Зразок має бути в папці обраної добірки.": "The guide must be in the selected folder.",
    "Збережений ШІ-зразок змінений або його контрольна сума пошкоджена.":
        "A saved guide has changed or its checksum is damaged.",
    "Усі зразки цієї добірки видалені або переміщені.": "All guides in this set have been deleted or moved.",
    "Стара добірка не містить контрольних сум усіх зразків; цілісність цих файлів не підтверджено.":
        "Some guides in this older set are missing checksums.",
    "Codex не підтвердив ідентифікатор цього запуску генерації.": "Codex did not confirm the generation run ID.",
    "Codex не повернув один файл ШІ-варіанта.": "Codex did not return a file for one of the AI variants.",
    "Codex не повернув файл із папки своєї генерації.": "Codex did not return a file from its generation folder.",
    "Час створення ШІ-зразка не відповідає цьому запуску генерації.": "The image timestamp falls outside this generation run.",
    "Codex повернув непридатні файли ШІ-зразка. Уже створені варіанти збережено.":
        "Codex returned unusable image files. Guides from earlier in the run were saved.",
    "Codex повернув повторний варіант. Уже створені зразки збережено.":
        "Codex returned a duplicate variant. Guides from earlier in the run were saved.",
    "Обраний файл Codex не знайдено. Вкажи codex.exe в налаштуваннях.":
        "The selected Codex executable is missing. Choose codex.exe in Settings.",
    "Codex CLI не знайдено. Вкажи шлях до codex.exe в налаштуваннях.":
        "Codex CLI was not found. Enter the path to codex.exe in Settings.",
    "Потрібно увійти в Codex CLI: відкрий термінал і виконай codex login.":
        "Open a terminal and run codex login to sign in to Codex CLI.",
    "Вичерпано ліміт Codex. Спробуй пізніше або перевір ліміти свого плану.":
        "You have reached your Codex usage limit. Try again later or check your plan limits.",
    "Codex не бачить профіль Windows. Запусти LazyRef звичайним подвійним кліком.":
        "Codex could not find your Windows profile. Double-click the LazyRef shortcut to launch it.",
    "Codex не повернув оцінку. Спробуй ще раз.": "Codex did not return an assessment. Try again.",
    "Не вдалося прочитати відповідь Codex.": "Could not read the Codex response.",
    "Codex повернув неочікуваний формат відповіді.": "Codex returned an unexpected response format.",
    "Невідомі пріоритети пошуку.": "Unknown search priorities.",
    "Codex не сформував пошукові запити.": "Codex did not produce search queries.",
    "Codex не сформував критерії пошуку.": "Codex did not produce search criteria.",
    "Codex не визначив персонажа й механіку пози. Неповний план не використовується.":
        "The search plan is missing the subject and pose mechanics.",
    "Codex не описав позу обраного зразка. Пошук за неповним планом не починається.":
        "The search plan is missing the pose description for the selected guide.",
    "Codex не сформував план розширення пошуку.": "Codex did not produce a plan to broaden the search.",
    "Власні умови не підтверджено.": "Confirm your custom criteria first.",
    "Codex оцінив не всі фотографії. Пошук зупинено, щоб не зберегти неперевірені файли.":
        "Search stopped because Codex returned an incomplete set of photo assessments.",
    "Не вдалося зіставити оцінки Codex із фотографіями.": "Could not match the Codex assessments to the photos.",
    "Codex повернув невідому категорію зображення.": "Codex returned an unknown image category.",
    "Codex повернув некоректну оцінку.": "Codex returned an invalid assessment.",
    "Codex не визначив придатність зображення як художнього референсу.":
        "The Codex assessment is missing a verdict on the image’s usefulness as a reference.",
    "Codex повернув некоректне пояснення.": "Codex returned an invalid explanation.",
    "Codex не перевірив усі обов’язкові ознаки. Неповна оцінка не зберігається.":
        "The assessment is missing required criteria and could not be saved.",
    "Аналіз цієї добірки вже триває в іншому вікні.": "This review is already running in another window.",
    "Локальне збереження неможливе: є неоцінені фото або готові оцінки не відповідають збереженим умовам. Новий аналіз не запускався.":
        "Local export requires a completed assessment for each photo under the saved criteria.",
    "Усі збережені кандидати вже оцінені. Повторний виклик Codex не потрібен.": "All saved candidates have already been reviewed.",
    "У перевіреній вибірці немає достатньо відповідних фото. Слабкі збіги не зберігались.":
        "Too few of the reviewed photos matched the requested pose.",
    "Серед перевірених зображень немає достатніх збігів.": "None of the reviewed images matched closely enough.",
    "Близьких збігів не знайдено. Збережено лише часткові альтернативи з указаними відсутніми ознаками.":
        "Partial matches were saved with details of which criteria they missed.",
    "Збережено часткові альтернативи; близьких збігів не знайдено.": "Partial matches were saved.",
}
