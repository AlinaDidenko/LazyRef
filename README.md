# LazyRef Hybrid

**Windows x64 · 0.17.1 · English and Ukrainian**

**[Download the Windows x64 installer (.exe)](https://github.com/AlinaDidenko/LazyRef/releases/download/v0.17.1/LazyRefHybrid-0.17.1-Windows-x64-Setup.exe)** · [Release notes](https://github.com/AlinaDidenko/LazyRef/releases/tag/v0.17.1) · [SHA-256](https://github.com/AlinaDidenko/LazyRef/releases/download/v0.17.1/SHA256SUMS.txt)

[Українська інструкція](START_HERE.md) · [Optional sources and keys](API_KEYS.md#english) · [Troubleshooting](#troubleshooting)

LazyRef helps artists find photo references by description, by an image or by a generated pose guide. Compare poses, keep useful partial matches and return to previous selections in Galleries. The app saves photos alongside their source links.

**Before you start** — web search and model review use an internet connection and your own Codex CLI sign-in. No photo service key or separate OpenAI API key is required for a normal search. Local pose comparison uses the [bundled models](lazyref/pose_data/README.md).

## Start on Windows

### Install with the Windows setup file

1. Run **LazyRefHybrid-0.17.1-Windows-x64-Setup.exe** on Windows 10 version 22H2 or Windows 11 (x64). The installer includes Python, the application libraries and the local pose models.
2. Install [Codex CLI](https://developers.openai.com/codex/cli/) if needed. Open a new PowerShell window, run `codex --version`, then `codex login` and sign in with your own ChatGPT account.
3. Open **LazyRef Hybrid** from the Start menu, choose **English** and click **Got it**. [Try your first search](#find-your-first-references).

**Coming from LazyRef 0.13.1?** This version installs alongside it. Your previous galleries and settings stay in their original location. They aren't imported automatically.

### Run from the source ZIP instead

1. **Extract the whole ZIP** into a writable folder, for example `Documents\LazyRefHybrid`. Open the folder containing `setup.bat`, `run.bat` and `lazyref`. Keep the files together.
2. Install [64-bit Python for Windows](https://www.python.org/downloads/windows/). Python 3.13 or 3.14 is recommended. Make sure `python` or the `py` launcher is available in a new PowerShell window.
3. Double-click **setup.bat**. It creates a local `.venv`, downloads the packages and checks them. Wait for **LazyRef is ready**. You only need this step for a fresh copy or when the dependencies change.
4. Follow the [Codex CLI installation instructions](https://developers.openai.com/codex/cli/) for Windows. Open a new PowerShell window and run these two commands, one at a time.

   ```powershell
   codex --version
   codex login
   ```

   [Sign in with your own ChatGPT account](https://developers.openai.com/codex/auth/). Availability of image search and image generation depends on the tools available to that account.

5. Double-click **run.bat**. On the first screen, select **English** at the top and click **Got it**. **Start LazyRef.vbs** is an optional shortcut for systems with Windows Script Host.

To run the same steps from PowerShell, open the extracted folder in File Explorer, type `powershell` in the address bar and press Enter. After installing Python and Codex CLI, run `.\setup.bat` once and `.\run.bat` whenever you want to open LazyRef.

You can always change the language in **Settings → General → Interface language → Save**. In Ukrainian, select **Налаштування → Основне → Мова інтерфейсу → English → Зберегти**. Open the guide again with **Settings → Open quick start guide**.

## Find your first references

1. Select **By description**. Try “A person squatting, full body, side view.”
2. Set **Photo count** to **6**. Keep **More options** and **Source verification** on. Leave **Codex · API off** selected.
3. Click **Find references** or press **Ctrl+Enter**. **Show search activity** displays progress and any limitations. Early matches may move or be replaced while more photos are reviewed.
4. Open a photo to inspect it. Use **Open folder** for the files and **Galleries** to revisit saved work. On narrow windows **Open folder** is shortened to **Folder**.

The target is 6 close matches. **More options** can include up to 18 useful photos for that target, including partial matches. **Exact pose** shows up to 6 close matches. Either view can show fewer photos if only a few qualify.

| To search using | What to do |
| --- | --- |
| A description | Include the posture, camera angle and details that matter. Try one clear request at a time. |
| Your own image or crop | Choose **By image** and **From computer** or **From library**, or drop a photo into the window. An optional description can focus on a detail such as hand placement. |
| An AI guide | Choose **By AI reference**, describe the pose and click **Generate AI variants**. Under a useful sample, click **Find photos with this pose**. **Open AI guides** reopens saved samples. |

## Choose what matters

- Under **What must match**, **All details** treats the entire description as required. **Pose and angle** allows clothing and surroundings to vary. **Custom priorities** lets you edit up to ten criteria and mark each as required, preferred or ignored. Confirm at least one required criterion.
- **More options** shows up to three times the target, normally capped at 20. A target above 20 is preserved. If the view switch appears above finished results, changing views uses the reviewed photos locally. Extra selected images may be saved in a subfolder.
- **Source verification** checks source evidence and the image. A model can be wrong. Check the original page and license before using a photo. When verification is off, results may include illustrations or generated images. Optional museum artworks are labeled separately.
- The **model button** above the gallery controls the search model and reasoning effort. The AI guide model has its own setting. **Compare → Show pose** displays available local pose estimates. Cropping and occlusion can make the estimate incomplete.
- **Settings → General → High resolution** requires at least 1,200 pixels on the long side and 800 on the short side. **Enhanced duplicate filtering** in **Advanced settings** also checks similar images locally. Both filters can reduce the result count.
- **Settings → General → Advanced settings → Search timing** offers **Search while screening**, **Sequential** and **Classic selection**. The first is the default. Sequential runs one Codex call at a time. The candidate, review and round limits are upper bounds. A search can finish early.

## Continue or recover work

| Action | What happens |
| --- | --- |
| **New photos only** | On by default. Remembers previously delivered photos for the same description and guide in the selected results folder, even after restarting. Turn it off to allow repeats. The cache and this history are independent. |
| **Find more** | Creates another selection, excluding photos from the current series. The series ends when you start a different search or restart the app. |
| **Repeat search** | Runs the previous description, reference and confirmed priorities again using the current model, selection mode and filters. It can use more of your allowance. |
| **More reviewed** | When available, opens additional eligible photos from the existing review. Save individual alternatives without a new search. |
| **Stop search** | Requests a stop. Wait for the app to finish saving what it can before closing it. |
| **Pending reviews** | Reopens unfinished work in the selected save folder. In a narrow window the button is **Unfinished**. **Resume review** can call the model again. **Retry save** uses completed assessments locally. |

## Files and privacy

For a source installation the data folder is the extracted program folder. For the installed edition it is `%LOCALAPPDATA%\LazyRefHybrid`. **Settings → General → Save folder** changes where new search results go.

| Location | Contents |
| --- | --- |
| `references\LazyRef_…` or your selected folder | Photos, a `partial` subfolder when needed, `sources.csv` with credits and links, `manifest.json` with the request and assessment, and sometimes `usage.json` or `access_links.csv` |
| `generated_references` | Generated guides and generation details |
| `.lazyref` | Settings, known folders, favorites, collections, local diagnostics and preferences |
| `_sessions` and `_photo_history` inside the results folder | Review copies for recovery and fingerprints of previously delivered photos |

**Galleries** lets you filter, favorite, collect, crop and reopen images. An import copies the original bytes, which can include metadata. Use a single-frame JPEG, PNG or WebP of up to 20 MB and 40 megapixels, at least 32 pixels on each side.

**Sharing a request.** Your description, chosen guide and candidate images may be sent to a model for search or review. Web providers can receive search terms. The app also downloads public images and can use Microsoft Edge for a fallback screenshot. Use only material you can share with these services.

**Optional services.** Photo catalogs, museum search and direct OpenAI API access start off. Configure only the sources you want in **Settings → Sources**. See [Sources and API keys](API_KEYS.md#english) for setup, what gets sent and how credentials are stored.

**Sharing a copy.** Keep `.env.local`, `.lazyref`, `.venv`, imported and generated images, search folders, logs and backups private. The manifest can include your prompt, local paths and source URLs. Share a clean source archive made before first use. Check what is in any screenshot before posting it.

**Clear search history** in **Settings → General** applies to the displayed results folder. It can remove completed internal reviews, related logs and cached text. The dialog offers a separate choice to forget previously shown photos. Exported files, favorites and unfinished work remain. This action does not erase every local copy of your data.

## Troubleshooting

| Symptom | First thing to try |
| --- | --- |
| Setup cannot find Python or a compatible package | Open a new PowerShell window and check `python --version` or `py -3 --version`. Use 64-bit CPython 3.13 or 3.14. Run `setup.bat` again once the network is available. |
| The app closes on startup | Run `.\run.bat` in PowerShell. Check `.lazyref\startup.log` if present. If the folder was moved, extract a fresh copy and run setup again. Keep your old data safe. |
| Codex is missing or asks for sign-in | Check `codex --version` and `codex login`, then restart LazyRef. In **Settings → General → Advanced settings** you can select the installed `codex.exe`. |
| Image search or generation is unavailable | Check that the selected model and sign-in have access to the requested tool. To skip generation, choose **By description** or **By image**. |
| Too few results | Check **New photos only**, **Exact pose**, high resolution and required criteria. Try **More options** or relax one detail. |
| HTTP 429 or an interrupted review | Give the service time to recover. Open **Pending reviews** before starting over. Some sources may be unavailable even if other results are ready. |

## Development

From a clean source checkout, run setup first. The offline suite uses synthetic data and blocks external calls.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -B tools\run_offline_tests.py
```

Run the optional Windows suites separately. Browser checks require Microsoft Edge.

```powershell
.\.venv\Scripts\python.exe -B tools\run_download_process_tests.py
.\.venv\Scripts\python.exe -B tools\run_native_browser_tests.py
.\.venv\Scripts\python.exe -B -m pytest -q tests\test_capture.py
```

For the optional installer, see [Building for Windows](installer/BUILD.md). Model licenses and checksums are in [pose_data](lazyref/pose_data/README.md). See the [third-party notices](installer/THIRD_PARTY_NOTICES.txt).
