# LazyRef Hybrid · Sources and API keys / Джерела й ключі

[English](#english) · [Українська](#українська) · [First launch](README.md) · [Перший запуск](START_HERE.md)

## English

**You can run your first search without photo catalog keys.** Complete [Codex CLI setup](README.md#start-on-windows) and leave **Codex · API off** selected. Each person uses their own account. This source package contains no sign-in details, keys or credit balance.

### Choose optional photo sources

In **Settings → Sources**, enable the sources you want and select **Save**.

| Setting | What LazyRef sends | Access |
| --- | --- | --- |
| **Open photo catalogs** | Short search terms to Wikimedia Commons and Openverse | No key required. Openverse can use a registered client for a higher limit. |
| **Museum collections** | Short queries for **Archival photographs** or **Artworks** to the Art Institute of Chicago and The Met | No key required. Enable either category or both. |
| **Search Pexafy** | Text by default. For a search with a guide, the image modes send a smaller copy with its metadata removed. | Requires your Pexafy key. Choose whether to send the photo for each search. |

These choices control the extra catalogs. Regular model review can still receive your description, reference and candidate photos. Additional sources may have their own limits or charges. LazyRef is independent of the catalog providers.

### Where to run the commands

1. Open **Settings → Open quick start guide → Sources and API keys → Open program folder**.
2. Type `powershell` in the File Explorer address bar and press Enter. For a GitHub download, run `setup.bat` first.
3. Pick the column for the copy you opened. Run one command at a time. If the service is already configured, use its check command.

| Action | GitHub source folder | Windows installer build |
| --- | --- | --- |
| Register Openverse | `.\.venv\Scripts\python.exe tools\setup_openverse.py --register` | `.\runtime\python.exe tools\setup_openverse.py --register` |
| Check Openverse | `.\.venv\Scripts\python.exe tools\setup_openverse.py` | `.\runtime\python.exe tools\setup_openverse.py` |
| Save Pexafy key | `.\.venv\Scripts\python.exe tools\setup_pexafy.py --save` | `.\runtime\python.exe tools\setup_pexafy.py --save` |
| Check Pexafy | `.\.venv\Scripts\python.exe tools\setup_pexafy.py` | `.\runtime\python.exe tools\setup_pexafy.py` |

**Openverse.** Run the registration command once. Enter your own email at the prompt and follow the verification link in the message from Openverse. Run the check command and look for `Openverse email verified: True`. Reopen Settings and enable **Open photo catalogs**.

**Pexafy.** Run the save command. When you see `Pexafy API key`, create or copy a key from [your Pexafy account](https://pexafy.com/dashboard/api-keys/create/). Paste it only at the hidden prompt and press Enter. Run the check command, then reopen Settings and enable **Search Pexafy**.

Both helpers store credentials in **Windows Credential Manager** for the current Windows user. Another copy under the same Windows account may see a saved credential. Copying the source files to a different computer does not transfer it. Disabling a source stops its use in new searches. Removing a stored credential and revoking a key with its provider are separate actions.

### Optional direct OpenAI API access

**Keep Codex · API off if you are unsure about costs.** LazyRef cannot check the account balance or enforce a free-credit spending limit. Read the dialog carefully and confirm only if its conditions match your organization. The ordinary Codex route uses your signed-in account and its own usage limits.

- For direct access, the application reads a single `OPENAI_API_KEY` entry in a private `.env.local` text file in the data folder. The source copy uses its program folder. The installed edition uses `%LOCALAPPDATA%\LazyRefHybrid`. This file is plain text. Keep it out of archives, version control and shared folders.
- Adding a key alone leaves direct API access off. **Allow for one run** applies to the next eligible action started within 15 minutes. A single action may include several model requests.
- **Remember after restart → Save mode** is optional and tied to the current key. Select **API → Codex** to turn the saved preference off. Recheck the button after restarting.
- Compatible requests can use the API first and fall back to Codex for supported failures. Keep your Codex sign-in available. A model or tool may be unavailable on either route.

Never paste a key into the search description, a command line, an issue or a screenshot. If a key has been shared, revoke it with the provider and replace it before using the service again. See [OpenAI’s API key safety guidance](https://help.openai.com/en/articles/5112595-best-practices-for-api-key-safety).

## Українська

**Для першого пошуку ключі фотокаталогів не потрібні.** [Налаштуй Codex CLI](START_HERE.md#встановлення-з-github) і залиш **Codex · API вимкнено**. Кожна людина входить у власний обліковий запис. У чистій копії немає збережених входів, ключів або кредитів.

### Додаткові джерела фото

Відкрий **Налаштування → Джерела**, увімкни потрібні джерела й натисни **Зберегти**.

| Налаштування | Що передає LazyRef | Що потрібно |
| --- | --- | --- |
| **Відкриті фотокаталоги** | Короткі текстові запити до Wikimedia Commons та Openverse | Працюють без ключів. Реєстрація Openverse доступна для підвищення ліміту. |
| **Музейні колекції** | Текстові запити до Art Institute of Chicago і The Met | Ключі не потрібні. Обери **Архівні фотографії**, **Твори мистецтва** або обидві категорії. |
| **Пошук у Pexafy** | За замовчуванням лише опис. Якщо вибрати режим із фото, сервіс отримає зменшену копію зразка без метаданих. | Потрібен власний ключ Pexafy. Передачу фото обирають окремо для кожного пошуку. |

Ці перемикачі керують додатковими каталогами. Під час звичайного аналізу модель може отримувати опис, зразок і фото для оцінювання. Сервіси мають власні умови та ліміти. LazyRef працює незалежно від постачальників каталогів.

### Де виконувати команди

1. Обери **Налаштування → Відкрити інструкцію → Джерела й ключі API → Відкрити папку програми**.
2. Уведи `powershell` в адресному рядку Провідника й натисни Enter. Для копії з GitHub спочатку запусти `setup.bat`.
3. Вибери стовпчик для своєї версії. Виконуй по одній команді. Якщо ключ уже збережено, достатньо команди перевірки.

| Дія | Вихідний код із GitHub | Версія з інсталятора Windows |
| --- | --- | --- |
| Зареєструвати Openverse | `.\.venv\Scripts\python.exe tools\setup_openverse.py --register` | `.\runtime\python.exe tools\setup_openverse.py --register` |
| Перевірити Openverse | `.\.venv\Scripts\python.exe tools\setup_openverse.py` | `.\runtime\python.exe tools\setup_openverse.py` |
| Зберегти ключ Pexafy | `.\.venv\Scripts\python.exe tools\setup_pexafy.py --save` | `.\runtime\python.exe tools\setup_pexafy.py --save` |
| Перевірити Pexafy | `.\.venv\Scripts\python.exe tools\setup_pexafy.py` | `.\runtime\python.exe tools\setup_pexafy.py` |

**Openverse.** Один раз виконай команду реєстрації. Введи власну електронну адресу й перейди за посиланням у листі Openverse. Запусти перевірку й переконайся, що бачиш `Openverse email verified: True`. Знову відкрий налаштування й увімкни **Відкриті фотокаталоги**.

**Pexafy.** Запусти команду збереження. Коли побачиш `Pexafy API key`, створи або скопіюй ключ [у своєму кабінеті Pexafy](https://pexafy.com/dashboard/api-keys/create/). Встав його лише у приховане поле запиту та натисни Enter. Виконай перевірку й увімкни **Пошук у Pexafy** у налаштуваннях.

Обидва помічники зберігають дані в **Диспетчері облікових даних Windows** для поточного користувача. Інша копія програми під тим самим користувачем Windows може побачити вже збережений ключ. Під час перенесення вихідного коду на інший комп’ютер ключ не переноситься. Вимкнення джерела, видалення локального запису й відкликання ключа на сайті сервісу — окремі дії.

### Додатковий доступ до OpenAI API

**Якщо є сумніви щодо оплати, залиш «Codex · API вимкнено».** LazyRef не перевіряє баланс організації й не може обмежити витрати лише пільговими кредитами. Підтверджуй умови у вікні доступу, лише якщо вони відповідають твоїй організації. Звичайний режим Codex використовує ліміти облікового запису, у який виконано вхід.

- Для прямого доступу програма читає один запис `OPENAI_API_KEY` із приватного текстового файла `.env.local`. У копії з GitHub він міститься в папці програми, у встановленій версії — в `%LOCALAPPDATA%\LazyRefHybrid`. Ключ у файлі зберігається відкритим текстом. Тримай цей файл поза архівами, репозиторіями та спільними папками.
- Наявність ключа сама по собі не вмикає API. Кнопка **Дозволити на один запуск** діє для наступної дії, яку почнеш протягом 15 хвилин. Одна дія може включати кілька запитів до моделі.
- **Запам’ятати вибір після перезапуску → Зберегти режим** прив’язує дозвіл до поточного ключа. Щоб вимкнути збережений режим, натисни **API → Codex**. Перевір стан кнопки після перезапуску.
- Для сумісних запитів програма може спочатку використати API й у певних випадках продовжити через Codex. Зберігай доступ до Codex CLI. Набір доступних моделей та інструментів може відрізнятися.

Не вставляй ключ у пошуковий запит, командний рядок, публічне повідомлення чи знімок екрана. Якщо ключ уже було оприлюднено, відклич його у відповідному сервісі й створи новий. Див. також [рекомендації OpenAI щодо захисту ключів](https://help.openai.com/en/articles/5112595-best-practices-for-api-key-safety).
