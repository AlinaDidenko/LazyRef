"""Обмежений локальний кеш. Ключі API та облікові дані сюди не потрапляють."""

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

from . import api_access, cache_maintenance
from .i18n import current_language
from .models import Asset

TTL = 7 * 24 * 3600
SOURCE_TTL = 24 * 3600

# Previous releases included the entire storage module in rating keys. Keep
# those rule identifiers (LF and CRLF checkouts) across storage-only changes.
# Change the identifiers if the rules for reusing an assessment change.
CACHE_RULES_LF = "27929043efbc62a22652e80eebab23aab748a4b3c8c7e6644a538b43f52df02d"
CACHE_RULES_CRLF = "ab5f35268faea1bdd81024e9af514395a43485da2f435b4f9443a2b4675bfcf7"


def key_for(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# These Hybrid revisions retain the CLI prompts, rubric and photo inputs across
# changes to local pose ranking, transport and UI. Preserve cached CLI ratings.
_EQUIVALENT_RATINGS = {
    "photo_filters.py": {
        # Collection mode and history only. Same assessment prompt, inputs and rubric.
        "3e566767e14e2bc2afdd2be84f9cbc650920fe74f693f2e9d0570b88a0437600":
            "d76c0963a7c758fd866fb198d113aa36cc035ba7967dc06ed1ed9b5cfefdb8f6",
        "26879e631d591108aa1aac878cd18a1f8066a4238d4bbf24933d09ea4d4cd653":
            "3204b02d7c68a7ae6e4684febf7a464532ca1d89f0f07436fe136c12f2136877",
    },
    "search_schedule.py": {
        # Scheduling and web cooldown only. Same photo inputs and rubric.
        "1bd0bdf55d760e12289592ab166ba16f0a990892c4f03f0225b120fa005109fe":
            "6787fae5e9d4635111c6b368fc9186a3468790b36ff0012e3e454d384bcf96cb",
        "f53ecbded6d32cac028245b7628fb00b3ab1ff6b52468578e8562bbf484fc26f":
            "f7d373e823d514db56023835b28dffa3fc241c8c9448f85683103bf2c4a1aee8",
    },
    "wide_search.py": {
        # 0.17.1 keeps Ukrainian prompts intact. English uses a separate task key.
        "f263281d4145c53bb4832310cee72b479859fa9a19e2fedc335b0aa40da0e949":
            "2337c320b2ac4de966b8326aac1d63528a63b10017026ea5ef8d021ef7f07927",
        "af2dd56627914f4de07c3e903ecf3d6526dc0f659bcab5e3e1b5aa9ee269f7f4":
            "ab02af8be4028037b87edaab1aeef9dc53a847b9fd66c6a8a4d96b13d3f08074",
        # Collection mode and history only. Same assessment prompt, inputs and rubric.
        "60be8a20587e438dd34b0fd9d612124b9697ce6c76e734bce74ccef7f9b2d426":
            "2337c320b2ac4de966b8326aac1d63528a63b10017026ea5ef8d021ef7f07927",
        "54fef811a27484257764d3ab9c8a2ac89d410b7e89ed436203532a07d7657428":
            "ab02af8be4028037b87edaab1aeef9dc53a847b9fd66c6a8a4d96b13d3f08074",
        # Scheduling and web cooldown only. Same photo inputs and rubric.
        "e21949fca02eabbdb4e4557d5e8f88d7aa0b6e35c9342b921acffe473cfae18e":
            "2337c320b2ac4de966b8326aac1d63528a63b10017026ea5ef8d021ef7f07927",
        "724102306065c88a6290fe35d912612895aabe85638ea84b60d0f64ab59f30e2":
            "ab02af8be4028037b87edaab1aeef9dc53a847b9fd66c6a8a4d96b13d3f08074",
        # Display-only progress counters and a reference overlay.
        "4598d846026d8e2042f3184685519d558864cd957372b972f55c6881debb5f2c":
            "2337c320b2ac4de966b8326aac1d63528a63b10017026ea5ef8d021ef7f07927",
        "8017d3da3974b7425e06a5736a364c8d659aafcc66ed2a231a08900f76386b9e":
            "ab02af8be4028037b87edaab1aeef9dc53a847b9fd66c6a8a4d96b13d3f08074",
        "90f1eddcbd09965b9a33589a89a1110d91265c311dc7abe8cbc9efa7aa05b2d5":
            "2337c320b2ac4de966b8326aac1d63528a63b10017026ea5ef8d021ef7f07927",
        "dca6a19c231b4552ed5dec48e597955e1e8cba835a87ffe97cadf345ce33f21a":
            "ab02af8be4028037b87edaab1aeef9dc53a847b9fd66c6a8a4d96b13d3f08074",
        "740bb1ecbef0ada4b73d71209de0143e50e8b6d41b608b0838c7dc4f63dd13f9":
            "2337c320b2ac4de966b8326aac1d63528a63b10017026ea5ef8d021ef7f07927",
        "b0a15af602e33bf5521940be4bbe556bc8c68aeb7784ca1650e4e3c7d10337fa":
            "ab02af8be4028037b87edaab1aeef9dc53a847b9fd66c6a8a4d96b13d3f08074",
    },
    "models.py": {
        # Collection mode and history only. Same assessment prompt, inputs and rubric.
        "506730341fcb68c364a9b5ac4f1c2246aefee2de905139fd42e9e1a5ab653761":
            "6abb5f65869e9807a83186122cd75b87e9cc04cff44d1e0dc9b0bad6ed27dbfd",
        "91b430772e88789673752bea3a09341d0135513596b6cf2da109708677166644":
            "c554b52f3d5b4632299ee14f4cc5fa8cba25737a5760eb00a4f33933dc140519",
        "8c92bfa4641539b4ce85b764442d524e41d4366d731a969d9b2010bdd8b450ee":
            "6abb5f65869e9807a83186122cd75b87e9cc04cff44d1e0dc9b0bad6ed27dbfd",
        "27297a396b43a0812dfd6775459db30030dbe5310f5800d240addc6634f51f98":
            "c554b52f3d5b4632299ee14f4cc5fa8cba25737a5760eb00a4f33933dc140519",
        "d8637bee13a08e13197038ae52f13464cf10d30b20692d49418a5889a5a59b2e":
            "6abb5f65869e9807a83186122cd75b87e9cc04cff44d1e0dc9b0bad6ed27dbfd",
        "c048e3724da27e473106d09ee40bf664b7efa2b0245f504d8f04e2359e98e173":
            "c554b52f3d5b4632299ee14f4cc5fa8cba25737a5760eb00a4f33933dc140519",
    },
    "codex.py": {
        # 0.17.1 keeps Ukrainian prompts intact. English uses a separate task key.
        "5dfd2381bd3379da993dfa6b93c6633a7b0ef9a6341d85f795b631e10035741b":
            "a355fc8b329d2440f1d64d541b879c395149b7428a1995a30f0d6a14de2e2278",
        "0915693bc4ebfbc974d124518eeed564397b0aaa7e26e3d7d634964618937a8c":
            "ac8a15f6754cc0a45bc9929c25808d4e9af90e16a249f0607ed9827bd75bd53a",
        "cb798a0dc3b83e13ec4ed48ed1519e795191f2a030dc9b2bcb6fc4689a7aecfd":
            "a355fc8b329d2440f1d64d541b879c395149b7428a1995a30f0d6a14de2e2278",
        "99c95096da5630373c884710e5f2f1f991e8f6382c04a632933172e77042bf6b":
            "ac8a15f6754cc0a45bc9929c25808d4e9af90e16a249f0607ed9827bd75bd53a",
    },
    "custom_priorities.py": {
        # 0.17.1 keeps Ukrainian prompts intact. English uses a separate task key.
        "7532ad7833833ea515d97f1f5236ad384320c0f7a4916a59a21e13228bc01039":
            "19c71bb5624bec00e461325766485a5e8d5ca58fa9ea2fb8c4816359ea8fbedd",
        "1c3a2e5721aae21736642d3931b76486832afdd0fb0e40600d07e332891d2e43":
            "4f1f2e32baf84a69969699e3168fffdb862a03713a28e2810ce5c8f0fbb5efaf",
    },
    "priorities.py": {
        # 0.17.1 keeps Ukrainian prompts intact. English uses a separate task key.
        "adc4d9f19022b62ce001c6e03cc9cd2a14055dd2f6636de6935a3bc12177b875":
            "37e2cda4d119f9d29c82239a6a069b349a4d4e6f43cdd167a6d01b24a1019af4",
        "2c35f5eb90aadba31c02d1cf75c208e91dbf4bc5eac46b5f3216a5a5e7ac58db":
            "a9edbb93b859943d3c857691a2965ad6a9b66219bd3fe4b3d2a7d6abb4e80cf2",
    },
    "visual_reference.py": {
        # 0.17.1 keeps Ukrainian prompts intact. English uses a separate task key.
        "b1be8c0d5cc1bd110d4cd15a2b992a21c1ae964757aefc23ed4aa87a8e27404e":
            "d7f09b7f86f0b6d5e2c085201ac75ab33016742e4544364e6bee79c7089032bc",
        "51123e7d4da9d7ee2dec095d19c98252f59c048e7ee50d60649434d8395c3fdb":
            "3cb6aae8478a19feefc4672c3e71b36b7b0b497abf4cd31f6e244c3979dd06ff",
    },
    "wide_agent.py": {
        # 0.17.1 keeps Ukrainian prompts intact. English uses a separate task key.
        "429fbe251dd61027e19e6db7e8f090ca6504843a9928516be3b813c35c4153e7":
            "6796852afa0f39a58284e405d8ba1857a4581512597286576ee0f5cc75f58c8e",
        "02d14a91b4ba47f79211f1f8c67f62d3e2082afce4010edd5c807a3c2024be02":
            "8237f3aea3f536f28039a7b1c98f3837846ccb6b73be25f80367ea388bed2cd1",
    },
}


def task_key(request):
    # Зміна промптів/правил автоматично робить старі оцінки непридатними.
    root = Path(__file__).parent
    rules = {name: file_hash(root / name) for name in (
        "codex.py", "priorities.py", "models.py", "wide_search.py", "wide_agent.py", "screening.py",
        "search_schedule.py", "hybrid_policy.py", "images.py", "visual_reference.py", "custom_priorities.py", "photo_filters.py")}
    for name, equivalents in _EQUIVALENT_RATINGS.items():
        rules[name] = equivalents.get(rules[name], rules[name])
    # Preserve the original language's keys, isolate English plans and explanations.
    if current_language() == "en":
        rules["response_language"] = "en"
    if api_access.current() is not None:
        # Keep provider-specific discovery, plan and screening entries isolated.
        # An authorized action can finish over CLI after exhausting its grant.
        rules["api_responses.py"] = file_hash(root / "api_responses.py")
    if request.public_photo_search or request.pexafy_mode != "off" or request.museum_photos or request.museum_art:
        # Keep catalogue results out of searches where the user opted out.
        rules["public_photos.py"] = file_hash(root / "public_photos.py")
    if request.pexafy_mode != "off":
        rules["pexafy.py"] = file_hash(root / "pexafy.py")
    if request.museum_photos or request.museum_art:
        rules["museums.py"] = file_hash(root / "museums.py")
    with Path(__file__).open("rb") as module:
        rules["search_cache.py"] = CACHE_RULES_CRLF if module.readline().endswith(b"\r\n") else CACHE_RULES_LF
    # Автоматичний вибір моделі залежить також від конфігурації Codex.
    # Зберігаємо лише відбиток файлу, а не його вміст або секрети.
    config = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "config.toml"
    try:
        config_hash = file_hash(config) if not request.model and config.is_file() else None
    except OSError:
        config_hash = None
    return key_for({"description": request.search_description, "profile": request.search_profile,
        "verify_sources": request.verify_sources,
        "enhanced_dedup": request.enhanced_dedup, "high_quality_only": request.high_quality_only,
        "nudity": request.allows_artistic_nudity, "model": request.model,
        "reasoning_effort": request.reasoning_effort,
        "reference_mode": request.reference_mode,
        "public_photo_search": request.public_photo_search,
        "pexafy_mode": request.pexafy_mode,
        "museum_photos": request.museum_photos, "museum_art": request.museum_art,
        "custom_criteria": request.custom_criteria,
        "classic_search": request.search_schedule == "classic",
        "config": config_hash, "rules": rules,
        "guide": file_hash(request.reference_image) if request.reference_image else None})


def assessment_key(task, plan, asset):
    c = asset.candidate
    return key_for({"task": task, "criteria": plan.get("criteria", []), "image": file_hash(asset.preview),
        "source": [c.page_url, c.source_kind, c.source_checked, c.source_notes, c.is_museum_art]})


class SearchCache:
    def __init__(self, root, enabled=True):
        self.root, self.enabled, self.db = Path(root), enabled, None
        self._activity = None
        self.warning = ""
        if enabled:
            try:
                cache_maintenance.check_storage_paths(self.root)
                (self.root / "images").mkdir(parents=True, exist_ok=True)
                self._activity = cache_maintenance.acquire_activity(self.root)
                self.db = sqlite3.connect(self.root / "cache.sqlite3", timeout=5)
                self.db.execute("CREATE TABLE IF NOT EXISTS entries (kind TEXT, key TEXT, value TEXT, updated REAL, PRIMARY KEY(kind,key))")
                self.db.commit()
            except (OSError, sqlite3.Error):
                if self.db is not None:
                    self.db.close()
                    self.db = None
                if self._activity is not None:
                    self._activity.close()
                    self._activity = None
                self._failed()

    def _failed(self):
        self.warning = "Локальний кеш недоступний; пошук продовжується без повторного використання."

    def get(self, kind, key, ttl=None):
        if not self.db:
            return None
        if ttl is None:
            ttl = SOURCE_TTL if kind in ("source", "pexafy") else TTL
        try:
            row = self.db.execute("SELECT value,updated FROM entries WHERE kind=? AND key=?", (kind, key)).fetchone()
            if row and time.time() - row[1] < ttl:
                return json.loads(row[0])
        except (sqlite3.Error, ValueError, TypeError):
            self._failed()
        return None

    def put(self, kind, key, value):
        self.put_many(kind, [(key, value)])

    def put_many(self, kind, entries):
        """Commit a completed batch together, without holding a lock during model calls."""
        if not self.db:
            return
        try:
            updated = time.time()
            rows = [(kind, key, json.dumps(value, ensure_ascii=False), updated) for key, value in entries]
            if rows:
                with self.db:
                    self.db.executemany("INSERT OR REPLACE INTO entries VALUES (?,?,?,?)", rows)
        except (sqlite3.Error, TypeError, ValueError):
            self._failed()

    def _store_file(self, path):
        data = Path(path).read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        target = self.root / "images" / (checksum + ".jpg")
        if not target.exists() or file_hash(target) != checksum:
            temporary = target.with_suffix("." + uuid4().hex + ".tmp")
            try:
                temporary.write_bytes(data)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        return checksum

    def _file(self, checksum):
        if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum):
            raise ValueError("Invalid cache checksum")
        path = self.root / "images" / (checksum + ".jpg")
        if (not path.resolve().is_relative_to(self.root.resolve()) or path.stat().st_size > 20_000_000
                or file_hash(path) != checksum):
            raise ValueError("Changed cache image")
        return path

    def store_asset(self, kind, asset):
        """Return the preview digest for immediate reuse when available."""
        if not self.db:
            return
        try:
            checksum = self._store_file(asset.path)
            preview = checksum if asset.path == asset.preview else self._store_file(asset.preview)
            payload = {"file": checksum, "preview": preview,
                       "width": asset.width, "height": asset.height, "method": asset.method}
            if (asset.original_size and len(asset.original_size) == 2
                    and all(type(v) is int and v > 0 for v in asset.original_size)):
                payload["original_size"] = list(asset.original_size)
            if asset.method == "screenshot":
                payload["page_key"] = key_for(asset.candidate.page_url)
            self.put(kind, key_for([asset.candidate.image_url, asset.candidate.thumbnail_url]), payload)
            return preview
        except (OSError, ValueError):
            self._failed()

    def asset(self, kind, candidate):
        data = self.get(kind, key_for([candidate.image_url, candidate.thumbnail_url]),
                        SOURCE_TTL if candidate.provider == "pexafy" else TTL)
        if not isinstance(data, dict):
            return None
        try:
            if data["method"] == "screenshot" and data.get("page_key") != key_for(candidate.page_url):
                return None
            path = self._file(data["file"])
            preview = path if data["file"] == data["preview"] else self._file(data["preview"])
            raw_original = data.get("original_size")
            original_size = (tuple(raw_original)
                             if (isinstance(raw_original, list) and len(raw_original) == 2
                                 and all(type(v) is int and v > 0 for v in raw_original))
                             else None)
            return Asset(candidate, path, preview, data["width"], data["height"], data["method"],
                         original_size=original_size)
        except (KeyError, OSError, ValueError, TypeError):
            return None

    def close(self):
        if self.db is None:
            return
        try:
            cache_maintenance.clean_if_idle(self.root, self.db, self._activity, TTL, SOURCE_TTL)
        except (OSError, sqlite3.Error):
            # Maintenance is optional. A later idle close will retry it.
            self.warning = "Не вдалося завершити очищення кешу."
        finally:
            self._activity.close()
            self.db.close()
            self._activity = self.db = None


def cached_rating(data, criteria, profile, verify_sources=True):
    """Пошкоджений або неповний запис не може стати прийнятим фото."""
    from .validation import validated_assessment
    try:
        return validated_assessment(data, criteria, profile, verify_sources)
    except ValueError:
        return None
